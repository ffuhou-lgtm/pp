# -*- coding: utf-8 -*-
"""
Оплата картой и через СБП. Настоящего банка в тестах нет: вместо сети —
заглушка БанкЗаглушка, которая отвечает так, как описано в документе банка
(API iacq v5 4.3) и как отвечает его библиотека.
"""

import io
import json
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import Permission, User
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import avangard, payments, tasks
from .models import (DeliveryMethod, Order, OrderItem, PaymentAttempt, ProductSize, Refund,
                     ReturnItem, ReturnRequest, ShopSettings)
from .test_orders import товар
from .tests import НАСТРОЙКИ, ПАРОЛЬ, в_админку

БАНК = dict(НАСТРОЙКИ, AVANGARD_SHOP_ID="1113", AVANGARD_PASSWORD="секрет-магазина",
            AVANGARD_AV_SIGN="подпись-банка", AVANGARD_URL="https://bank.test/v5_iacq",
            ONLINE_PAYMENT=True, ORDERS_EMAIL="")


class БанкЗаглушка:
    """Подменяет avangard._transport: разбирает XML и отвечает как банк."""

    def __init__(self):
        self.запросы = []
        self.статусы = {}        # ticket → status_code
        self.возвраты = {}       # ticket → refund_amount, копеек
        self.суммы = {}
        self.счётчик = 0
        self.сбой = None         # ошибка сети при следующих запросах
        self.отказ = {}          # сервис → (код, текст)
        self.rev = {}

    def __call__(self, url, body):
        if self.сбой:
            raise self.сбой
        сервис = url.rsplit("/", 1)[1]
        xml = urllib.parse.parse_qs(body.decode())["xml"][0]
        поля = {e.tag.lower(): e.text for e in ET.fromstring(xml)}
        self.запросы.append((сервис, поля))
        assert поля["shop_id"] == "1113" and поля["shop_passwd"] == "секрет-магазина"
        if сервис in self.отказ:
            код, текст = self.отказ[сервис]
            return self.ответ("r", response_code=код, response_message=текст)
        return getattr(self, сервис)(поля)

    def ответ(self, корень, **поля):
        тело = "".join("<%s>%s</%s>" % (k, v, k) for k, v in поля.items())
        return ('<?xml version="1.0" encoding="UTF-8"?><%s>%s</%s>' % (корень, тело, корень)).encode()

    def reg(self, поля):
        self.счётчик += 1
        ticket = "TICKET%d" % self.счётчик
        self.статусы[ticket] = 1
        self.суммы[ticket] = int(поля["amount"])
        return self.ответ("order_response", id=self.счётчик, ticket=ticket, ok_code="OK777",
                          failure_code="FAIL13", response_code=0, response_message="Успех")

    def get_order_info(self, поля):
        t = поля["ticket"]
        return self.ответ("order_info", id=1, method_name="D3S", auth_code="ABC123",
                          status_code=self.статусы[t], status_desc="Статус",
                          status_date="2026-10-30T12:00:00+03:00", amount=self.суммы[t],
                          refund_amount=self.возвраты.get(t, 0), rrn="123456789012",
                          response_code=0, response_message="Успех")

    def reverse_order(self, поля):
        t = поля["ticket"]
        self.возвраты[t] = self.возвраты.get(t, 0) + int(поля["amount"])
        self.статусы[t] = 6 if self.возвраты[t] >= self.суммы[t] else 5
        лишнее = {"rev_id": self.rev[t]} if t in self.rev else {}
        return self.ответ("reverse_order_response", id=99, ticket=t, response_code=0,
                          response_message="Успех", **лишнее)

    def reverse_status(self, поля):
        return self.ответ("reverse_status_response", status_id=self.rev_status,
                          status_desc="Ошибка - сумма")

    def cancel_order(self, поля):
        self.статусы[поля["ticket"]] = 2
        return self.ответ("cancel_order_response", response_code=0, response_message="Успех")

    def get_opers_by_date(self, поля):
        строки = "".join(
            "<oper_info><ticket>%s</ticket><order_number>1</order_number>"
            "<status_code>%s</status_code><amount>%s.0</amount></oper_info>" % (t, с, self.суммы[t])
            for t, с in self.статусы.items())
        return ('<?xml version="1.0"?><opers_list>%s<response_code>0</response_code>'
                '<response_message>ok</response_message></opers_list>' % строки).encode()


def заказ_онлайн(total=5400, shipping=0, email="anna@example.ru", **поля):
    order = Order.objects.create(first_name="Анна", last_name="Иванова", phone="+7 926 712 12 76",
                                 email=email, delivery_name="Курьер по Москве", total=total,
                                 shipping=shipping, payment=Order.Payment.ONLINE, **поля)
    OrderItem.objects.create(order=order, product_name="Платье изо льна", size="M",
                             price=total - shipping, quantity=1)
    return order


class ОсноваОплаты(TestCase):

    def setUp(self):
        cache.clear()
        настройки = ShopSettings.get()
        настройки.orders_email = "shop@example.ru"
        настройки.save()
        self.банк = БанкЗаглушка()
        заплатка = mock.patch("main.avangard._transport", self.банк)
        заплатка.start()
        self.addCleanup(заплатка.stop)

    def начать(self, order, способ="card"):
        return self.client.post(reverse("shop:pay", args=[order.public_id]),
                                {"method": способ, "offer": "on"})

    def уведомить(self, order, ticket, **правки):
        данные = {"id": "1", "ticket": ticket, "method_name": "D3S", "auth_code": "",
                  "status_code": "3", "status_desc": "Исполнен", "shop_id": "1113",
                  "order_number": order.bank_number, "amount": str(self.банк.суммы[ticket]),
                  "refund_amount": "0"}
        данные["signature"] = avangard.signature(данные["order_number"], данные["amount"])
        данные.update(правки)
        return self.client.post(reverse("shop:pay_notify"), данные)


@override_settings(**БАНК)
class ПодписьИЧекТест(TestCase):

    def test_подпись_как_в_библиотеке_банка(self):
        # strtoupper(md5(strtoupper(md5($sign).md5($shop.$number.$amount)))) — посчитано отдельно
        import hashlib

        def md5(t):
            return hashlib.md5(t.encode()).hexdigest()

        ожидание = md5((md5("подпись-банка") + md5("1113261030001540000")).upper()).upper()
        self.assertEqual(avangard.signature("261030001", 540000), ожидание)
        self.assertTrue(avangard.valid_signature(ожидание.lower(), "261030001", "540000"))
        self.assertFalse(avangard.valid_signature(ожидание, "261030001", "1"))
        self.assertFalse(avangard.valid_signature("", "261030001", "540000"))

    @override_settings(AVANGARD_FISCAL=True)
    def test_чек_сумма_сходится_а_доставка_услуга(self):
        order = заказ_онлайн(total=Decimal("5890.50"), shipping=490)
        строки = json.loads(avangard.receipt_items(order))
        self.assertEqual(sum(s["fullPrice"] for s in строки), 5890.5)
        self.assertEqual(строки[-1]["isService"], 1)
        self.assertEqual(строки[0]["name"], "Платье изо льна, M")

    @override_settings(AVANGARD_FISCAL=True)
    def test_длинная_корзина_помещается_в_500_знаков(self):
        order = заказ_онлайн(total=9000)
        order.items.all().delete()
        for n in range(12):
            OrderItem.objects.create(order=order, product_name="Очень длинное название платья %d" % n,
                                     price=750, quantity=1)
        текст = avangard.receipt_items(order)
        self.assertLessEqual(len(текст), avangard.ITEMS_LIMIT)
        self.assertEqual(sum(s["fullPrice"] for s in json.loads(текст)), 9000)

    def test_без_фискализации_строк_чека_нет(self):
        self.assertEqual(avangard.receipt_items(заказ_онлайн()), "")

    def test_xml_с_doctype_не_разбираем(self):
        with self.assertRaises(avangard.BankError):
            avangard._parse(b'<!DOCTYPE x [<!ENTITY a "b">]><x>&a;</x>')

    def test_особые_знаки_экранируются(self):
        запросы = []

        def транспорт(url, body):
            запросы.append(urllib.parse.parse_qs(body.decode())["xml"][0])
            return (b'<order_response><ticket>T</ticket><response_code>0</response_code>'
                    b'</order_response>')

        with mock.patch("main.avangard._transport", транспорт):
            avangard.register(amount=1000, order_number="1", description="A & B <c>",
                              back_url="https://x/?a=1&b=2")
        дерево = ET.fromstring(запросы[0])
        self.assertEqual(дерево.find("order_description").text, "A & B <c>")
        self.assertEqual(дерево.find("back_url").text, "https://x/?a=1&b=2")


@override_settings(**БАНК)
class ОплатаТест(ОсноваОплаты):

    def test_кнопка_ведёт_на_страницу_банка(self):
        order = заказ_онлайн()
        страница = self.client.get(reverse("shop:pay", args=[order.public_id]))
        for нужно in ("Оплата банковской картой", "Оплата через СБП", 'alt="Mastercard"',
                      "Я прочитал(-а)", "data-needs-offer", "ПАО АКБ «Авангард»"):
            self.assertContains(страница, нужно)
        ответ = self.начать(order)
        self.assertRedirects(ответ, "https://bank.test/v5_iacq/pay?ticket=TICKET1",
                             fetch_redirect_response=False)
        запрос = self.банк.запросы[0][1]
        self.assertEqual(запрос["amount"], "540000")
        self.assertEqual(запрос["order_number"], order.bank_number)
        self.assertEqual(запрос["order_description"],
                         "Оплата за товары по заказу №%s, Заказчик Анна Иванова" % order.number)
        self.assertEqual(запрос["language"], "RU")
        self.assertTrue(запрос["back_url"].endswith("/pay/%s/return/" % order.public_id))
        self.assertNotIn("is_qr", запрос)
        попытка = PaymentAttempt.objects.get()
        self.assertEqual((попытка.amount, попытка.status), (540000, "pending"))

    def test_сбп_с_is_qr_и_сроком_кода(self):
        order = заказ_онлайн()
        self.начать(order, "sbp")
        запрос = self.банк.запросы[0][1]
        self.assertEqual(запрос["is_qr"], "1")
        self.assertLessEqual(int(запрос["qr_ttl"]), 60)
        self.assertEqual(PaymentAttempt.objects.get().method, "sbp")

    @override_settings(ONLINE_PAYMENT_SBP=False)
    def test_кнопку_сбп_можно_выключить(self):
        order = заказ_онлайн()
        self.assertNotContains(self.client.get(reverse("shop:pay", args=[order.public_id])),
                               "Оплата через СБП")
        self.начать(order, "sbp")
        self.assertFalse(PaymentAttempt.objects.exists())

    def test_без_галочки_оплата_не_начинается(self):
        order = заказ_онлайн()
        self.client.post(reverse("shop:pay", args=[order.public_id]), {"method": "card"})
        self.assertFalse(PaymentAttempt.objects.exists())

    def test_минимальная_сумма(self):
        order = заказ_онлайн(total=5)
        self.начать(order)
        self.assertFalse(PaymentAttempt.objects.exists())

    @override_settings(AVANGARD_MAX_RUB=5000)
    def test_предел_суммы(self):
        order = заказ_онлайн()
        ответ = self.начать(order)
        self.assertContains(self.client.get(ответ["Location"]), "предела онлайн-оплаты")
        self.assertFalse(PaymentAttempt.objects.exists())

    def test_банк_молчит_покупатель_видит_понятное(self):
        import urllib.error

        order = заказ_онлайн()
        self.банк.сбой = urllib.error.URLError("timed out")
        ответ = self.начать(order)
        self.assertRedirects(ответ, reverse("shop:pay", args=[order.public_id]),
                             fetch_redirect_response=False)
        self.assertContains(self.client.get(ответ["Location"]), "Банк сейчас не отвечает")

    def test_ссылка_возврата_сама_ничего_не_засчитывает(self):
        order = заказ_онлайн()
        self.начать(order)
        адрес = reverse("shop:pay_return", args=[order.public_id])
        # Покупатель подделал адрес: банк говорит «обрабатывается»
        ответ = self.client.get(адрес, {"result_code": "OK777"})
        self.assertContains(ответ, "Проверяем оплату")
        order.refresh_from_db()
        self.assertEqual(order.payment_status, Order.PaymentStatus.PENDING)

    def test_успех_с_текстом_банка_и_одним_письмом(self):
        order = заказ_онлайн()
        self.начать(order)
        self.банк.статусы["TICKET1"] = 3
        адрес = reverse("shop:pay_return", args=[order.public_id])
        with self.captureOnCommitCallbacks(execute=True):
            ответ = self.client.get(адрес, {"result_code": "OK777"})
            self.client.get(адрес)
            self.assertEqual(self.уведомить(order, "TICKET1").status_code, 202)
        self.assertContains(ответ, "Оплата прошла успешно.")
        order.refresh_from_db()
        self.assertEqual((order.payment_status, order.payment_reference),
                         (Order.PaymentStatus.PAID, "TICKET1"))
        темы = [письмо.subject for письмо in mail.outbox]
        self.assertEqual(len([т for т in темы if "оплачен" in т]), 2)    # покупателю и магазину
        попытка = PaymentAttempt.objects.get()
        self.assertEqual((попытка.auth_code, попытка.rrn), ("ABC123", "123456789012"))

    def test_отказ_с_текстом_банка_и_новая_попытка(self):
        order = заказ_онлайн()
        self.начать(order)
        self.банк.статусы["TICKET1"] = 2
        ответ = self.client.get(reverse("shop:pay_return", args=[order.public_id]),
                                {"result_code": "FAIL13"})
        self.assertContains(ответ, "Оплата не проведена: Отказ банка – эмитента карты. Ошибка в "
                                   "процессе оплаты, указаны неверные данные карты.")
        self.assertContains(ответ, "Оплата банковской картой")     # можно повторить
        order.refresh_from_db()
        self.assertEqual(order.payment_status, Order.PaymentStatus.FAILED)
        self.начать(order)
        self.assertEqual(PaymentAttempt.objects.count(), 2)

    def test_повторная_кнопка_закрывает_прежний_ticket(self):
        order = заказ_онлайн()
        self.начать(order)
        self.начать(order)
        self.assertIn("cancel_order", [с for с, _ in self.банк.запросы])
        self.assertEqual(PaymentAttempt.objects.get(ticket="TICKET1").status, "cancelled")
        self.assertEqual(PaymentAttempt.objects.get(ticket="TICKET2").status, "pending")

    def test_уже_заплатил_в_другой_вкладке_второй_оплаты_нет(self):
        order = заказ_онлайн()
        self.начать(order)
        self.банк.статусы["TICKET1"] = 3
        ответ = self.начать(order)
        self.assertRedirects(ответ, reverse("shop:pay_return", args=[order.public_id]),
                             fetch_redirect_response=False)
        self.assertEqual(PaymentAttempt.objects.count(), 1)

    def test_статус_5_без_возврата_тоже_успех(self):
        # В примерах PDF успех выглядит как 5 «Авторизация успешно завершена»
        order = заказ_онлайн()
        self.начать(order)
        self.банк.статусы["TICKET1"] = 5
        payments.check(PaymentAttempt.objects.get())
        order.refresh_from_db()
        self.assertEqual(order.payment_status, Order.PaymentStatus.PAID)
        self.assertFalse(Refund.objects.exists())

    def test_другая_сумма_в_банке_не_засчитывается(self):
        order = заказ_онлайн()
        self.начать(order)
        self.банк.статусы["TICKET1"] = 3
        self.банк.суммы["TICKET1"] = 100
        with self.assertLogs("main.payments", level="ERROR"):
            payments.check(PaymentAttempt.objects.get())
        order.refresh_from_db()
        self.assertEqual(order.payment_status, Order.PaymentStatus.PENDING)


@override_settings(**БАНК)
class УведомлениеТест(ОсноваОплаты):

    def setUp(self):
        super().setUp()
        self.order = заказ_онлайн()
        self.начать(self.order)

    def test_верное_уведомление_но_решает_запрос_к_банку(self):
        # Подпись верна, а банк говорит «обрабатывается»: не засчитываем
        self.assertEqual(self.уведомить(self.order, "TICKET1").status_code, 202)
        self.order.refresh_from_db()
        self.assertEqual(self.order.payment_status, Order.PaymentStatus.PENDING)
        попытка = PaymentAttempt.objects.get()
        self.assertIsNotNone(попытка.notified_at)
        self.assertTrue(попытка.notify_ip)

    def test_поддельная_подпись_отклоняется(self):
        self.банк.статусы["TICKET1"] = 3
        with self.assertLogs("main.views_pay", level="WARNING"):
            ответ = self.уведомить(self.order, "TICKET1", signature="A" * 32)
        self.assertEqual(ответ.status_code, 403)
        self.order.refresh_from_db()
        self.assertEqual(self.order.payment_status, Order.PaymentStatus.PENDING)

    def test_чужой_магазин_отклоняется(self):
        with self.assertLogs("main.views_pay", level="WARNING"):
            self.assertEqual(self.уведомить(self.order, "TICKET1", shop_id="2").status_code, 403)

    def test_xml_уведомление(self):
        self.банк.статусы["TICKET1"] = 3
        подпись = avangard.signature(self.order.bank_number, 540000)
        xml = ("<order_info><ticket>TICKET1</ticket><shop_id>1113</shop_id>"
               "<order_number>%s</order_number><amount>540000</amount>"
               "<signature>%s</signature></order_info>" % (self.order.bank_number, подпись))
        ответ = self.client.post(reverse("shop:pay_notify"), {"xml": xml})
        self.assertEqual(ответ.status_code, 202)
        self.order.refresh_from_db()
        self.assertEqual(self.order.payment_status, Order.PaymentStatus.PAID)

    def test_банк_недоступен_просим_повторить(self):
        import urllib.error

        self.банк.статусы["TICKET1"] = 3
        подпись = self.уведомить
        self.банк.сбой = urllib.error.URLError("сеть")
        with self.assertLogs("main.views_pay", level="WARNING"):
            данные = {"ticket": "TICKET1", "shop_id": "1113", "amount": "540000",
                      "order_number": self.order.bank_number,
                      "signature": avangard.signature(self.order.bank_number, "540000")}
            ответ = self.client.post(reverse("shop:pay_notify"), данные)
        self.assertEqual(ответ.status_code, 503)
        self.assertTrue(подпись)

    @override_settings(AVANGARD_NOTIFY_IPS=["10.1.2.0/24"])
    def test_адреса_банка(self):
        with self.assertLogs("main.views_pay", level="WARNING"):
            self.assertEqual(self.уведомить(self.order, "TICKET1").status_code, 403)
        данные = {"ticket": "TICKET1", "shop_id": "1113", "amount": "540000",
                  "order_number": self.order.bank_number,
                  "signature": avangard.signature(self.order.bank_number, "540000")}
        ответ = self.client.post(reverse("shop:pay_notify"), данные, REMOTE_ADDR="10.1.2.3")
        self.assertEqual(ответ.status_code, 202)

    def test_уведомление_без_csrf_принимается(self):
        клиент = Client(enforce_csrf_checks=True)
        данные = {"ticket": "TICKET1", "shop_id": "1113", "amount": "540000",
                  "order_number": self.order.bank_number,
                  "signature": avangard.signature(self.order.bank_number, "540000")}
        self.assertEqual(клиент.post(reverse("shop:pay_notify"), данные).status_code, 202)


@override_settings(**БАНК)
class ОформлениеТест(ОсноваОплаты):

    def анкета(self, **правки):
        страница = self.client.get(reverse("shop:checkout"))
        data = {"checkout_token": страница.context["checkout_token"], "first_name": "Анна",
                "phone": "+7 926 712 12 76", "email": "anna@example.ru",
                "delivery": DeliveryMethod.objects.get(name="Курьер по Москве").pk,
                "address": "Москва, Тверская, 1", "payment": "online", "offer": "on"}
        data.update(правки)
        return data

    def setUp(self):
        super().setUp()
        self.платье = товар(price=5400, stock=3)
        self.client.post(reverse("shop:cart_add"), {"slug": self.платье.slug, "size": "M"})

    def test_онлайн_заказ_ведёт_на_страницу_оплаты(self):
        ответ = self.client.post(reverse("shop:checkout"), self.анкета())
        order = Order.objects.get()
        self.assertRedirects(ответ, reverse("shop:pay", args=[order.public_id]),
                             fetch_redirect_response=False)
        self.assertEqual(order.payment, Order.Payment.ONLINE)
        self.assertEqual(ProductSize.objects.get(product=self.платье, label="M").stock, 2)

    def test_почта_обязательна_для_онлайн_оплаты(self):
        ответ = self.client.post(reverse("shop:checkout"), self.анкета(email=""))
        self.assertContains(ответ, "на неё придёт чек")
        self.assertFalse(Order.objects.exists())

    def test_письмо_со_ссылкой_на_оплату(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("shop:checkout"), self.анкета())
        order = Order.objects.get()
        self.assertIn("/pay/%s/" % order.public_id, mail.outbox[0].body)

    @override_settings(ONLINE_PAYMENT=False)
    def test_выключено_варианта_нет_и_подделка_не_пройдёт(self):
        self.assertNotContains(self.client.get(reverse("shop:checkout")), 'value="online"')
        self.client.post(reverse("shop:checkout"), self.анкета())
        self.assertFalse(Order.objects.exists())

    @override_settings(ONLINE_PAYMENT=False)
    def test_сотрудник_проверяет_путь_покупки_а_покупатель_оплату_не_видит(self):
        сотрудник = User.objects.create_user("staff@example.ru", password=ПАРОЛЬ, is_staff=True)
        self.client.force_login(сотрудник)
        self.client.post(reverse("shop:cart_add"), {"slug": self.платье.slug, "size": "M"})
        self.assertContains(self.client.get(reverse("shop:checkout")), 'value="online"')
        self.client.post(reverse("shop:checkout"), self.анкета())
        self.assertEqual(Order.objects.get().payment, Order.Payment.ONLINE)

        покупатель = Client()
        покупатель.force_login(User.objects.create_user("buyer@example.ru", password=ПАРОЛЬ))
        покупатель.post(reverse("shop:cart_add"), {"slug": self.платье.slug, "size": "M"})
        страница = покупатель.get(reverse("shop:checkout"))
        self.assertNotContains(страница, 'value="online"')
        self.assertContains(страница, "Оплата картой на сайте появится")

    def test_предоплата_только_самовывоз_при_получении(self):
        настройки = ShopSettings.get()
        настройки.on_delivery_mode = ShopSettings.OnDeliveryMode.PICKUP
        настройки.save()
        ответ = self.client.post(reverse("shop:checkout"), self.анкета(payment="on_delivery"))
        self.assertContains(ответ, "При доставке нужна предоплата")
        самовывоз = DeliveryMethod.objects.filter(kind=DeliveryMethod.Kind.PICKUP).first()
        self.client.post(reverse("shop:checkout"), self.анкета(
            payment="on_delivery", delivery=самовывоз.pk, address=""))
        self.assertEqual(Order.objects.get().payment, Order.Payment.ON_DELIVERY)

    def test_оплата_при_получении_выключена(self):
        настройки = ShopSettings.get()
        настройки.on_delivery_mode = ShopSettings.OnDeliveryMode.OFF
        настройки.invoice_enabled = False
        настройки.save()
        страница = self.client.get(reverse("shop:checkout"))
        self.assertNotContains(страница, 'value="on_delivery"')
        self.assertNotContains(страница, 'value="invoice"')
        self.assertContains(страница, 'value="online"')


@override_settings(**БАНК)
class ЗаказВКабинетеТест(ОсноваОплаты):
    """Заказ сохраняется в профиле покупателя, и статус оплаты там всегда правдивый."""

    def setUp(self):
        super().setUp()
        self.анна = User.objects.create_user("anna@example.ru", email="anna@example.ru",
                                             password=ПАРОЛЬ)
        self.client.force_login(self.анна)
        платье = товар(price=5400, stock=3)
        self.client.post(reverse("shop:cart_add"), {"slug": платье.slug, "size": "M"})
        страница = self.client.get(reverse("shop:checkout"))
        self.client.post(reverse("shop:checkout"), {
            "checkout_token": страница.context["checkout_token"], "first_name": "Анна",
            "phone": "+7 926 712 12 76", "email": "anna@example.ru",
            "delivery": DeliveryMethod.objects.get(name="Курьер по Москве").pk,
            "address": "Москва, Тверская, 1", "payment": "online", "offer": "on"})
        self.order = Order.objects.get()

    def кабинет(self):
        return " ".join(self.client.get(reverse("shop:account_orders")).content.decode().split())

    def test_заказ_сохраняется_в_профиле_сразу_и_ждёт_оплаты(self):
        self.assertEqual(self.order.user, self.анна)
        html = self.кабинет()
        self.assertIn(self.order.number, html)
        self.assertIn("Картой или через СБП на сайте — ожидает оплаты", html)
        self.assertIn("/pay/%s/" % self.order.public_id, html)          # ссылка «Оплатить»

    def test_после_оплаты_написано_оплачен_и_ссылки_нет(self):
        self.начать(self.order)
        self.банк.статусы["TICKET1"] = 3
        self.client.get(reverse("shop:pay_return", args=[self.order.public_id]))
        html = self.кабинет()
        self.assertIn("Картой или через СБП на сайте — оплачен", html)
        self.assertNotIn('/pay/%s/"' % self.order.public_id, html)     # ссылки «Оплатить» нет

    def test_оплата_по_уведомлению_видна_без_возврата_покупателя(self):
        # Покупатель закрыл вкладку на странице банка — кабинет всё равно верный
        self.начать(self.order)
        self.банк.статусы["TICKET1"] = 3
        self.assertEqual(self.уведомить(self.order, "TICKET1").status_code, 202)
        self.assertIn("— оплачен", self.кабинет())

    def test_оплата_по_фоновой_задаче_если_уведомление_не_дошло(self):
        self.начать(self.order)
        self.банк.статусы["TICKET1"] = 3
        call_command("run_tasks", "often", stdout=io.StringIO())
        self.assertIn("— оплачен", self.кабинет())

    def test_отказ_банка_и_повторная_оплата(self):
        self.начать(self.order)
        self.банк.статусы["TICKET1"] = 2
        self.client.get(reverse("shop:pay_return", args=[self.order.public_id]))
        html = self.кабинет()
        self.assertIn("— оплата не прошла", html)
        self.assertIn("/pay/%s/" % self.order.public_id, html)          # можно попробовать снова
        self.начать(self.order)
        self.банк.статусы["TICKET2"] = 3
        self.client.get(reverse("shop:pay_return", args=[self.order.public_id]))
        self.assertIn("— оплачен", self.кабинет())

    def test_срок_вышел_заказ_отменён_долга_нет(self):
        Order.objects.filter(pk=self.order.pk).update(
            created_at=timezone.now() - timedelta(minutes=90))
        payments.expire_unpaid()
        html = self.кабинет()
        self.assertIn("Отменён", html)
        self.assertNotIn("ожидает оплаты", html)
        self.assertNotIn('/pay/%s/"' % self.order.public_id, html)

    def test_после_возврата_денег(self):
        self.начать(self.order)
        self.банк.статусы["TICKET1"] = 3
        payments.check(PaymentAttempt.objects.get())
        хозяйка = User.objects.create_superuser("owner", "o@example.ru", ПАРОЛЬ)
        self.order.refresh_from_db()
        payments.refund(self.order, Decimal("1000"), user=хозяйка)
        self.assertIn("— деньги возвращены частично", self.кабинет())
        self.order.refresh_from_db()
        payments.refund(self.order, self.order.total - Decimal("1000"), user=хозяйка)
        self.assertIn("— деньги возвращены", self.кабинет())

    def test_квитанция_в_кабинете_и_на_сайте(self):
        адрес = reverse("shop:pay_receipt", args=[self.order.public_id])
        self.assertEqual(self.client.get(адрес).status_code, 404)      # пока не оплачено
        self.assertNotIn(адрес, self.кабинет())
        self.начать(self.order)
        self.банк.статусы["TICKET1"] = 3
        ответ = self.client.get(reverse("shop:pay_return", args=[self.order.public_id]))
        self.assertContains(ответ, адрес)
        self.assertIn(адрес, self.кабинет())
        квитанция = self.client.get(адрес)
        for нужно in (self.order.number, "ABC123", "123456789012", "5400 ₽"):
            self.assertContains(квитанция, нужно)
        # Сама квитанция, без шапки и подвала: в них подсказки форм входа
        html = квитанция.content.decode()
        html = html[html.index('class="receipt'):html.index('class="colophon')]
        for личное in ("926 712", "Тверская", "anna@example.ru"):
            self.assertNotIn(личное, html)

    def test_письмо_с_квитанцией(self):
        self.начать(self.order)
        self.банк.статусы["TICKET1"] = 3
        with self.captureOnCommitCallbacks(execute=True):
            payments.check(PaymentAttempt.objects.get())
        письмо = next(m for m in mail.outbox if m.to == ["anna@example.ru"])
        for нужно in ("/pay/%s/receipt/" % self.order.public_id, "ABC123", "123456789012"):
            self.assertIn(нужно, письмо.body)
        self.assertNotIn("Кассовый чек", письмо.body)      # касса не подключена — не обещаем

    @override_settings(AVANGARD_FISCAL=True)
    def test_с_кассой_обещаем_чек_и_передаём_почту_и_строки(self):
        self.начать(self.order)
        запрос = self.банк.запросы[0][1]
        self.assertEqual(запрос["client_email"], "anna@example.ru")
        self.assertEqual(json.loads(запрос["order_items"])[0]["fullPrice"], 5400)
        self.банк.статусы["TICKET1"] = 3
        with self.captureOnCommitCallbacks(execute=True):
            payments.check(PaymentAttempt.objects.get())
        письмо = next(m for m in mail.outbox if m.to == ["anna@example.ru"]
                      and "оплачен" in m.subject)
        self.assertIn("Кассовый чек придёт", письмо.body)
        self.assertContains(self.client.get(reverse("shop:pay_receipt",
                                                    args=[self.order.public_id])), "Кассовый чек")

    def test_чужой_заказ_в_кабинете_не_виден(self):
        другой = Client()
        другой.force_login(User.objects.create_user("b@example.ru", password=ПАРОЛЬ))
        self.assertNotContains(другой.get(reverse("shop:account_orders")), self.order.number)


@override_settings(**БАНК)
class БроньТест(ОсноваОплаты):

    def состарить(self, order, минут=90):
        момент = timezone.now() - timedelta(minutes=минут)
        Order.objects.filter(pk=order.pk).update(created_at=момент)
        order.attempts.update(created_at=момент)

    def test_неоплаченный_заказ_отменяется_вещи_на_склад_ticket_закрыт(self):
        платье = товар(price=5400, stock=1)
        order = заказ_онлайн()
        OrderItem.objects.filter(order=order).update(product=платье)
        ProductSize.objects.filter(product=платье).update(stock=0)
        self.начать(order)
        self.состарить(order)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(payments.expire_unpaid(), 1)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CANCELLED)
        self.assertEqual(ProductSize.objects.get(product=платье, label="M").stock, 1)
        self.assertEqual(PaymentAttempt.objects.get().status, "cancelled")
        self.assertIn("оплата не поступила", mail.outbox[-1].subject)

    def test_свежий_заказ_не_трогаем(self):
        order = заказ_онлайн()
        self.assertEqual(payments.expire_unpaid(), 0)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.NEW)

    def test_покупатель_вводит_карту_ждём(self):
        order = заказ_онлайн()
        self.начать(order)
        Order.objects.filter(pk=order.pk).update(created_at=timezone.now() - timedelta(minutes=90))
        self.assertEqual(payments.expire_unpaid(), 0)

    def test_успел_заплатить_не_отменяем(self):
        order = заказ_онлайн()
        self.начать(order)
        self.состарить(order)
        self.банк.статусы["TICKET1"] = 3
        self.assertEqual(payments.expire_unpaid(), 0)
        order.refresh_from_db()
        self.assertEqual((order.status, order.payment_status), ("new", "paid"))

    def test_банк_молчит_заказ_не_отменяем(self):
        import urllib.error

        order = заказ_онлайн()
        self.начать(order)
        self.состарить(order)
        self.банк.сбой = urllib.error.URLError("сеть")
        with self.assertLogs("main.payments", level="WARNING"):
            self.assertEqual(payments.expire_unpaid(), 0)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.NEW)

    def test_задача_каждые_пять_минут(self):
        order = заказ_онлайн()
        self.начать(order)
        self.банк.статусы["TICKET1"] = 3
        вывод = io.StringIO()
        call_command("run_tasks", "often", stdout=вывод)
        order.refresh_from_db()
        self.assertEqual(order.payment_status, Order.PaymentStatus.PAID)

    @override_settings(ONLINE_PAYMENT=False)
    def test_на_проверке_банка_заказы_не_отменяются(self):
        order = заказ_онлайн()
        self.начать(order)
        self.состарить(order)
        call_command("run_tasks", "often", stdout=io.StringIO())
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.NEW)


@override_settings(**БАНК)
class ЛишниеОплатыТест(ОсноваОплаты):

    def test_деньги_по_отменённому_заказу_возвращаются_сами(self):
        order = заказ_онлайн()
        self.начать(order)
        Order.objects.filter(pk=order.pk).update(status=Order.Status.CANCELLED)
        self.банк.статусы["TICKET1"] = 3
        with self.captureOnCommitCallbacks(execute=True), \
                self.assertLogs("main.payments", level="WARNING"):
            payments.check(PaymentAttempt.objects.get())
        self.assertIn("reverse_order", [с for с, _ in self.банк.запросы])
        попытка = PaymentAttempt.objects.get()
        self.assertTrue(попытка.extra_refunded)
        self.assertEqual(попытка.status, "cancelled")
        адресаты = [письмо.to[0] for письмо in mail.outbox]
        self.assertIn("anna@example.ru", адресаты)
        self.assertIn("shop@example.ru", адресаты)
        # Повторная сверка второй возврат не делает
        запросов = len([с for с, _ in self.банк.запросы if с == "reverse_order"])
        payments.check(попытка)
        self.assertEqual(запросов, len([с for с, _ in self.банк.запросы if с == "reverse_order"]))

    def test_две_оплаты_одного_заказа_вторая_возвращается(self):
        order = заказ_онлайн()
        self.начать(order)
        первая = PaymentAttempt.objects.get()
        self.банк.отказ["cancel_order"] = (701, "Невозможно запретить оплату заказа")
        with self.assertLogs("main.payments", level="WARNING"):
            self.начать(order)        # банк не закрыл первую — вторая всё равно начата
        вторая = PaymentAttempt.objects.get(ticket="TICKET2")
        self.банк.статусы["TICKET1"] = 3
        self.банк.статусы["TICKET2"] = 3
        payments.check(первая)
        with self.assertLogs("main.payments", level="WARNING"):
            payments.check(вторая)
        order.refresh_from_db()
        self.assertEqual(order.payment_status, Order.PaymentStatus.PAID)
        self.assertFalse(Refund.objects.exists())       # журнал заказа не трогаем
        вторая.refresh_from_db()
        self.assertTrue(вторая.extra_refunded)

    def test_вернуть_не_вышло_магазин_узнаёт(self):
        order = заказ_онлайн()
        self.начать(order)
        Order.objects.filter(pk=order.pk).update(status=Order.Status.CANCELLED)
        self.банк.статусы["TICKET1"] = 3
        self.банк.отказ["reverse_order"] = (303, "Отмена заказа невозможна")
        with self.captureOnCommitCallbacks(execute=True), \
                self.assertLogs("main.payments", level="ERROR"):
            payments.check(PaymentAttempt.objects.get())
        self.assertTrue(any("Верните" in письмо.body for письмо in mail.outbox))


@override_settings(**БАНК)
class ВозвратЧерезБанкТест(ОсноваОплаты):

    def setUp(self):
        super().setUp()
        self.хозяйка = User.objects.create_superuser("owner", "o@example.ru", ПАРОЛЬ)
        self.панель = Client()
        в_админку(self.панель, self.хозяйка)
        self.order = заказ_онлайн()
        self.начать(self.order)
        self.банк.статусы["TICKET1"] = 3
        payments.check(PaymentAttempt.objects.get())
        self.url = reverse("admin:main_order_bank_refund", args=[self.order.pk])

    def вернуть(self, сумма, **поля):
        страница = self.панель.get(self.url)
        return self.панель.post(self.url, {"amount": сумма, "seen": страница.context["seen"],
                                           **поля})

    def test_частичный_и_полный(self):
        self.assertEqual(self.вернуть("1000", note="за вычетом пересылки").status_code, 302)
        self.order.refresh_from_db()
        self.assertEqual(self.order.payment_status, Order.PaymentStatus.PARTIAL)
        запись = Refund.objects.get()
        self.assertEqual((запись.method, запись.state, запись.created_by_name, запись.amount),
                         ("card", "done", "owner", Decimal("1000")))
        запрос = [п for с, п in self.банк.запросы if с == "reverse_order"][0]
        self.assertEqual(запрос["amount"], "100000")
        self.assertContains(self.вернуть("5000"), "Нельзя вернуть больше")
        self.assertEqual(self.вернуть("4400").status_code, 302)
        self.order.refresh_from_db()
        self.assertEqual(self.order.payment_status, Order.PaymentStatus.REFUNDED)

    def test_двойной_щелчок_не_возвращает_дважды(self):
        страница = self.панель.get(self.url)
        данные = {"amount": "1000", "seen": страница.context["seen"]}
        self.панель.post(self.url, данные)
        self.панель.post(self.url, данные)
        self.assertEqual(Refund.objects.count(), 1)

    def test_банк_отказал_записи_нет(self):
        self.банк.отказ["reverse_order"] = (304, "Недопустимая сумма возврата")
        with self.assertLogs("main.payments", level="WARNING"):
            ответ = self.вернуть("1000")
        self.assertContains(ответ, "Банк не провёл возврат")
        self.assertFalse(Refund.objects.exists())

    def test_мусор_вместо_суммы(self):
        for мусор in ("abc", "NaN", "1.234"):
            self.assertContains(self.вернуть(мусор), "Сумма — число")
        self.assertFalse(Refund.objects.exists())

    def test_без_права_нельзя(self):
        сотрудник = User.objects.create_user("worker", password=ПАРОЛЬ, is_staff=True)
        сотрудник.user_permissions.add(*Permission.objects.filter(codename="view_order"))
        клиент = Client()
        в_админку(клиент, сотрудник)
        self.assertEqual(клиент.get(self.url).status_code, 403)

    def test_возврат_по_сбп_ждём_результат(self):
        PaymentAttempt.objects.update(method="sbp")
        self.банк.rev["TICKET1"] = "74207525"
        self.вернуть("1000")
        запись = Refund.objects.get()
        self.assertEqual((запись.state, запись.bank_reference), ("pending", "74207525"))
        self.банк.rev_status = 1
        payments.check_refunds()
        запись.refresh_from_db()
        self.assertEqual(запись.state, "done")

    def test_возврат_по_сбп_банк_не_провёл(self):
        PaymentAttempt.objects.update(method="sbp")
        self.банк.rev["TICKET1"] = "74207525"
        self.вернуть("5400")
        self.банк.rev_status = 2
        with self.assertLogs("main.payments", level="ERROR"):
            payments.check_refunds()
        self.order.refresh_from_db()
        self.assertEqual(self.order.payment_status, Order.PaymentStatus.PAID)

    def test_возврат_в_кабинете_банка_попадает_в_журнал(self):
        self.банк.возвраты["TICKET1"] = 150000
        self.банк.статусы["TICKET1"] = 5
        payments.check(PaymentAttempt.objects.get())
        запись = Refund.objects.get()
        self.assertEqual((запись.amount, запись.created_by_name), (Decimal("1500"), "банк"))
        self.order.refresh_from_db()
        self.assertEqual(self.order.payment_status, Order.PaymentStatus.PARTIAL)

    def test_журнал_в_карточке_не_принимает_ручную_запись(self):
        страница = self.панель.get(reverse("admin:main_order_change", args=[self.order.pk]))
        self.assertContains(страница, "Вернуть деньги через банк")
        self.assertNotContains(страница, "Добавить ещё один Возврат денег")

    def test_из_заявки_и_статус_деньги_возвращены(self):
        покупатель = User.objects.create_user("anna@example.ru", password=ПАРОЛЬ)
        заявка = ReturnRequest.objects.create(order=self.order, user=покупатель, reason="Брак",
                                              status=ReturnRequest.Status.RECEIVED)
        ReturnItem.objects.create(request=заявка, order_item=self.order.items.get())
        адрес = self.url + "?return_request=%d" % заявка.pk
        страница = self.панель.get(адрес)
        self.assertContains(страница, 'value="5400')
        ответ = self.панель.post(адрес, {"amount": "5400", "seen": страница.context["seen"],
                                         "return_request": заявка.pk})
        self.assertRedirects(ответ, reverse("admin:main_returnrequest_change", args=[заявка.pk]),
                             fetch_redirect_response=False)
        self.assertEqual(Refund.objects.get().return_request, заявка)

    def test_отмена_заказа_закрывает_попытку(self):
        order = заказ_онлайн()
        self.начать(order)
        url = reverse("admin:main_order_change", args=[order.pk])
        from .test_admin_sync import данные_формы

        with self.captureOnCommitCallbacks(execute=True):
            self.панель.post(url, данные_формы(self.панель.get(url), status="cancelled"))
        self.assertEqual(order.attempts.get().status, "cancelled")


@override_settings(**БАНК)
class СверкаТест(ОсноваОплаты):

    def test_банк_оплатил_а_сайт_не_знал(self):
        order = заказ_онлайн()
        self.начать(order)
        self.банк.статусы["TICKET1"] = 3
        self.assertEqual(payments.reconcile(timezone.localdate()), 0)
        order.refresh_from_db()
        self.assertEqual(order.payment_status, Order.PaymentStatus.PAID)

    def test_операция_которой_нет_на_сайте_приходит_ошибкой(self):
        self.банк.статусы["ЧУЖОЙ"] = 3
        self.банк.суммы["ЧУЖОЙ"] = 1000
        with self.assertLogs("main.payments", level="ERROR"):
            self.assertEqual(payments.reconcile(timezone.localdate()), 1)


@override_settings(**БАНК)
class ПроверочныйЗаказТест(ОсноваОплаты):

    @override_settings(ONLINE_PAYMENT=False)
    def test_ссылка_для_банка_работает_при_выключенной_оплате(self):
        вывод = io.StringIO()
        call_command("payment_test_order", stdout=вывод)
        order = Order.objects.get()
        self.assertEqual(order.total, 10)
        self.assertIn("/pay/%s/" % order.public_id, вывод.getvalue())
        self.assertContains(self.client.get(reverse("shop:pay", args=[order.public_id])),
                            "Оплата банковской картой")

    def test_самотест_регистрирует_в_банке(self):
        вывод = io.StringIO()
        call_command("payment_test_order", "--go", stdout=вывод)
        self.assertIn("https://bank.test/v5_iacq/pay?ticket=TICKET1", вывод.getvalue())

    @override_settings(AVANGARD_SHOP_ID="")
    def test_без_доступов_объясняет(self):
        with self.assertRaises(CommandError):
            call_command("payment_test_order")

    @override_settings(AVANGARD_SHOP_ID="")
    def test_без_доступов_страницы_оплаты_нет(self):
        order = заказ_онлайн()
        self.assertEqual(self.client.get(reverse("shop:pay", args=[order.public_id])).status_code,
                         404)
