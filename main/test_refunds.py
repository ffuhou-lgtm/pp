# -*- coding: utf-8 -*-
"""
Возвраты денег и документы (волна 2 перед эквайрингом): журнал возвратов
с отдельным правом, реквизиты в заявке без номера карты, сроки из оферты в
рабочих днях и письмо о просрочке, закрытое хранение документа о вручении,
условия возврата на странице «Доставка».
"""

import os
from datetime import datetime, timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import Permission, User
from django.core import mail
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db.models import fields as model_fields
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import tasks, workdays
from .models import Order, OrderItem, Refund, ReturnItem, ReturnRequest, ShopSettings
from .orders import похоже_на_карту
from .test_admin_sync import данные_формы
from .tests import НАСТРОЙКИ, ПАРОЛЬ, в_админку, картинка


def заказ(user=None, total=5400, **поля):
    order = Order.objects.create(first_name="Анна", phone="+7 926 712 12 76",
                                 delivery_name="Курьер по Москве", total=total, user=user,
                                 **поля)
    OrderItem.objects.create(order=order, product_name="Платье изо льна", size="M",
                             price=total, quantity=1)
    return order


def момент(год, месяц, день, час):
    return timezone.make_aware(datetime(год, месяц, день, час, 0))


class РабочиеДниТест(TestCase):

    def test_сроки_оферты(self):
        for получено, на_ответ, на_деньги in (
                (момент(2026, 10, 26, 10), "2026-11-02", "2026-11-10"),   # понедельник утром
                (момент(2026, 10, 30, 19), "2026-11-10", "2026-11-17"),   # пятница после 18:00
                (момент(2026, 11, 3, 10), "2026-11-11", "2026-11-18"),    # 4 ноября — праздник
                (момент(2026, 12, 30, 12), "2027-01-14", "2027-01-21")):  # новогодние каникулы
            with self.subTest(получено=получено):
                self.assertEqual(str(workdays.срок(получено, 5)), на_ответ)
                self.assertEqual(str(workdays.срок(получено, 10)), на_деньги)

    def test_в_выходной_заявление_принимается_в_понедельник(self):
        self.assertEqual(str(workdays.день_получения(момент(2026, 10, 31, 11))), "2026-11-02")


class НомерКартыТест(TestCase):

    def test_карту_узнаём_а_счёт_и_телефон_нет(self):
        for текст in ("4111 1111 1111 1111", "карта 5555-5555-5555-4444", "2200000000000004"):
            self.assertTrue(похоже_на_карту(текст), текст)
        for текст in ("40817810099910004312, БИК 044525201", "СБП +7 926 712 12 76, Т-Банк",
                      "4111 1111 1111 1112", ""):
            self.assertFalse(похоже_на_карту(текст), текст)


@override_settings(**НАСТРОЙКИ)
class ЖурналВозвратовТест(TestCase):

    def setUp(self):
        cache.clear()
        self.хозяйка = User.objects.create_superuser("owner", "owner@example.ru", ПАРОЛЬ)
        в_админку(self.client, self.хозяйка)
        self.заказ = заказ()
        self.url = reverse("admin:main_order_change", args=[self.заказ.pk])

    def вернуть(self, сумма, клиент=None, **правки):
        клиент = клиент or self.client
        data = данные_формы(клиент.get(self.url), **правки)
        n = int(data["refunds-TOTAL_FORMS"])
        data.update({"refunds-TOTAL_FORMS": str(n + 1), "refunds-%d-amount" % n: str(сумма),
                     "refunds-%d-method" % n: "transfer",
                     "refunds-%d-note" % n: "за вычетом пересылки"})
        return клиент.post(self.url, data)

    def test_по_неоплаченному_заказу_вернуть_нечего(self):
        ответ = self.вернуть(1000)
        self.assertContains(ответ, "не отмечен оплаченным")
        self.assertFalse(Refund.objects.exists())

    def test_частичный_и_полный_возврат_ставят_статус_сами(self):
        self.заказ.mark_paid()
        self.assertEqual(self.вернуть(1000).status_code, 302)
        self.заказ.refresh_from_db()
        self.assertEqual(self.заказ.payment_status, Order.PaymentStatus.PARTIAL)
        запись = Refund.objects.get()
        self.assertEqual((запись.amount, запись.created_by_name, запись.method),
                         (Decimal("1000"), "owner", Refund.Method.TRANSFER))
        страница = self.client.get(self.url)
        self.assertContains(страница, "1000 ₽ из 5400 ₽")

        # Больше, чем осталось, — нельзя
        ответ = self.вернуть(5000)
        self.assertContains(ответ, "Нельзя вернуть больше, чем заплатили")
        self.assertEqual(Refund.objects.count(), 1)

        self.assertEqual(self.вернуть(4400).status_code, 302)
        self.заказ.refresh_from_db()
        self.assertEqual(self.заказ.payment_status, Order.PaymentStatus.REFUNDED)
        # Повторная «оплата» не затирает возврат
        self.assertFalse(self.заказ.mark_paid())
        self.заказ.refresh_from_db()
        self.assertEqual(self.заказ.payment_status, Order.PaymentStatus.REFUNDED)
        # Покупатель видит это в кабинете
        self.assertEqual(self.заказ.customer_payment_state, "деньги возвращены")

    def test_статус_возврата_руками_не_ставится(self):
        self.заказ.mark_paid()
        ответ = self.client.post(self.url, данные_формы(self.client.get(self.url),
                                                        payment_status="partial"))
        self.assertContains(ответ, "ставится сам")
        self.вернуть(1000)
        # Возвраты записаны — «Оплачен» назад руками не поставить
        ответ = self.client.post(self.url, данные_формы(self.client.get(self.url),
                                                        payment_status="paid"))
        self.assertContains(ответ, "ставится сам")

    def test_без_права_возвращать_деньги_записи_не_добавить(self):
        self.заказ.mark_paid()
        сотрудник = User.objects.create_user("worker", password=ПАРОЛЬ, is_staff=True)
        сотрудник.user_permissions.add(*Permission.objects.filter(
            codename__in=("view_order", "change_order", "view_refund")))
        клиент = Client()
        в_админку(клиент, сотрудник)
        страница = клиент.get(self.url)
        self.assertEqual(страница.status_code, 200)
        self.assertNotContains(страница, "Добавить ещё один")
        # Подделанная строка в запросе тоже не пройдёт
        data = данные_формы(страница)
        data.update({"refunds-TOTAL_FORMS": "1", "refunds-0-amount": "1000",
                     "refunds-0-method": "cash"})
        клиент.post(self.url, data)
        self.assertFalse(Refund.objects.exists())

    def test_журнал_не_правят_удаляет_только_суперпользователь(self):
        self.заказ.mark_paid()
        self.вернуть(5400)
        запись = Refund.objects.get()
        карточка = reverse("admin:main_refund_change", args=[запись.pk])
        self.assertNotContains(self.client.get(карточка), 'name="amount"')
        self.assertEqual(self.client.get(reverse("admin:main_refund_add")).status_code, 403)
        # Суперпользователь удаляет ошибочную запись — статус оплаты по журналу
        self.client.post(reverse("admin:main_refund_delete", args=[запись.pk]), {"post": "yes"})
        self.assertFalse(Refund.objects.exists())
        self.заказ.refresh_from_db()
        self.assertEqual(self.заказ.payment_status, Order.PaymentStatus.PAID)

    def test_деньги_возвращены_только_с_записью_в_журнале(self):
        покупатель = User.objects.create_user("anna@example.ru", password=ПАРОЛЬ)
        Order.objects.filter(pk=self.заказ.pk).update(user=покупатель)
        заявка = ReturnRequest.objects.create(order=self.заказ, user=покупатель,
                                              reason="Не подошёл размер",
                                              status=ReturnRequest.Status.RECEIVED)
        ReturnItem.objects.create(request=заявка, order_item=self.заказ.items.get(), quantity=1)
        url = reverse("admin:main_returnrequest_change", args=[заявка.pk])
        ответ = self.client.post(url, данные_формы(self.client.get(url), status="refunded"))
        self.assertContains(ответ, "Сначала запишите")
        заявка.refresh_from_db()
        self.assertEqual(заявка.status, ReturnRequest.Status.RECEIVED)

        self.заказ.mark_paid()
        data = данные_формы(self.client.get(url), status="refunded")
        n = int(data["refunds-TOTAL_FORMS"])
        data.update({"refunds-TOTAL_FORMS": str(n + 1), "refunds-%d-amount" % n: "5400",
                     "refunds-%d-method" % n: "transfer"})
        self.assertEqual(self.client.post(url, data).status_code, 302)
        заявка.refresh_from_db()
        self.assertEqual(заявка.status, ReturnRequest.Status.REFUNDED)
        запись = Refund.objects.get()
        self.assertEqual((запись.order, запись.return_request), (self.заказ, заявка))
        self.заказ.refresh_from_db()
        self.assertEqual(self.заказ.payment_status, Order.PaymentStatus.REFUNDED)
        # Покупатель видит в кабинете, сколько вернули
        клиент = Client()
        клиент.force_login(покупатель)
        self.assertContains(клиент.get(reverse("shop:account_returns")), "Возвращено 5400 ₽")


@override_settings(**НАСТРОЙКИ)
class РеквизитыВЗаявкеТест(TestCase):

    def setUp(self):
        cache.clear()
        self.анна = User.objects.create_user("anna@example.ru", email="anna@example.ru",
                                             password=ПАРОЛЬ)
        self.client.force_login(self.анна)
        self.заказ = заказ(self.анна, status=Order.Status.DONE)
        Order.objects.filter(pk=self.заказ.pk).update(done_at=timezone.now())
        self.url = reverse("shop:account_return_new", args=[self.заказ.pk])
        self.позиция = self.заказ.items.get()

    def подать(self, реквизиты):
        return self.client.post(self.url, {"item-%d" % self.позиция.pk: 1,
                                           "reason": "Не подошёл размер",
                                           "refund_details": реквизиты})

    def test_поле_есть_и_обязательно_при_оплате_при_получении(self):
        страница = self.client.get(self.url)
        self.assertContains(страница, 'name="refund_details"')
        self.assertContains(страница, "Номер карты не пишите")
        self.assertContains(self.подать(""), "Укажите, куда вернуть деньги")
        self.assertFalse(ReturnRequest.objects.exists())

    def test_номер_карты_не_принимается(self):
        ответ = self.подать("Верните на карту 4111 1111 1111 1111")
        self.assertContains(ответ, "Номер карты не пишите")
        self.assertFalse(ReturnRequest.objects.exists())

    def test_реквизиты_счёта_сохраняются_и_видны_в_панели(self):
        реквизиты = "БИК 044525201, счёт 40817810099910004312, Иванова Анна"
        self.assertRedirects(self.подать(реквизиты), reverse("shop:account_returns"))
        заявка = ReturnRequest.objects.get()
        self.assertEqual(заявка.refund_details, реквизиты)
        панель = Client()
        в_админку(панель, User.objects.create_superuser("owner", "o@example.ru", ПАРОЛЬ))
        страница = панель.get(reverse("admin:main_returnrequest_change", args=[заявка.pk]))
        self.assertContains(страница, "40817810099910004312")
        self.assertContains(страница, "Ответить покупателю — до")


@override_settings(**НАСТРОЙКИ)
class ПросрочкаТест(TestCase):

    def setUp(self):
        cache.clear()
        настройки = ShopSettings.get()
        настройки.orders_email = "shop@example.ru"
        настройки.save()
        self.заказ = заказ()
        self.заявка = ReturnRequest.objects.create(order=self.заказ, reason="Брак")
        ReturnItem.objects.create(request=self.заявка, order_item=self.заказ.items.get())

    def состарить(self, дней):
        ReturnRequest.objects.filter(pk=self.заявка.pk).update(
            created_at=timezone.now() - timedelta(days=дней))
        self.заявка.refresh_from_db()

    def test_свежая_заявка_не_просрочена_и_письма_нет(self):
        self.assertEqual(self.заявка.overdue(), "")
        with self.captureOnCommitCallbacks(execute=True):
            tasks.remind_overdue_returns()
        self.assertEqual(mail.outbox, [])

    def test_просроченная_заявка_в_панели_и_письмом(self):
        self.состарить(30)
        self.assertEqual(self.заявка.overdue(), "деньги")
        панель = Client()
        в_админку(панель, User.objects.create_superuser("owner", "o@example.ru", ПАРОЛЬ))
        self.assertContains(панель.get(reverse("admin:index")), "просрочено по оферте")
        список = панель.get(reverse("admin:main_returnrequest_changelist") + "?overdue=yes")
        self.assertContains(список, 'class="is-overdue"')
        self.assertContains(список, self.заказ.number)

        with self.captureOnCommitCallbacks(execute=True):
            итог = tasks.remind_overdue_returns()
        self.assertIn("1", итог)
        self.assertEqual(mail.outbox[0].to, ["shop@example.ru"])
        self.assertIn(self.заказ.number, mail.outbox[0].body)
        self.assertIn(reverse("admin:main_returnrequest_change", args=[self.заявка.pk]),
                      mail.outbox[0].body)

    def test_покупатель_не_видит_прошедших_сроков(self):
        покупатель = User.objects.create_user("anna@example.ru", password=ПАРОЛЬ)
        ReturnRequest.objects.filter(pk=self.заявка.pk).update(user=покупатель)
        клиент = Client()
        клиент.force_login(покупатель)
        self.assertContains(клиент.get(reverse("shop:account_returns")), "Ответим до")
        self.состарить(30)
        self.assertNotContains(клиент.get(reverse("shop:account_returns")), "Ответим до")

    def test_закрытая_заявка_не_просрочена(self):
        self.состарить(30)
        ReturnRequest.objects.filter(pk=self.заявка.pk).update(
            status=ReturnRequest.Status.DECLINED)
        self.заявка.refresh_from_db()
        self.assertEqual(self.заявка.overdue(), "")

    def test_задача_в_ночном_расписании(self):
        self.assertIn(tasks.remind_overdue_returns, tasks.registered("daily"))


PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


@override_settings(**НАСТРОЙКИ)
class ДокументОВрученииТест(TestCase):

    def setUp(self):
        cache.clear()
        в_админку(self.client, User.objects.create_superuser("owner", "o@example.ru", ПАРОЛЬ))
        self.заказ = заказ()
        self.url = reverse("admin:main_order_change", args=[self.заказ.pk])

    def загрузить(self, файл):
        data = данные_формы(self.client.get(self.url))
        data["delivery_proof"] = файл
        with self.captureOnCommitCallbacks(execute=True):
            ответ = self.client.post(self.url, data)
        self.заказ.refresh_from_db()
        return ответ

    def test_фото_ложится_в_закрытую_папку_и_открывается_только_в_панели(self):
        self.assertEqual(self.загрузить(картинка("Иванова_лист_курьера.jpg")).status_code, 302)
        имя = self.заказ.delivery_proof.name
        self.assertTrue(имя.startswith("delivery/"))
        self.assertNotIn("Иванова", имя)                 # исходное имя файла не храним
        путь = os.path.join(settings.PRIVATE_ROOT, имя)
        self.assertTrue(os.path.exists(путь))
        self.assertFalse(os.path.exists(os.path.join(settings.MEDIA_ROOT, имя)))

        ссылка = reverse("admin:private_file", args=[имя])
        self.assertContains(self.client.get(self.url), ссылка)
        ответ = self.client.get(ссылка)
        self.assertEqual(ответ.status_code, 200)
        self.assertEqual(ответ["Content-Type"], "image/jpeg")
        self.assertIn("no-store", ответ["Cache-Control"])

        # Гостю, покупателю и сотруднику без права видеть заказы — нельзя
        self.assertEqual(Client().get(ссылка).status_code, 302)
        покупатель = Client()
        покупатель.force_login(User.objects.create_user("anna@example.ru", password=ПАРОЛЬ))
        self.assertEqual(покупатель.get(ссылка).status_code, 302)
        сотрудник = Client()
        в_админку(сотрудник, User.objects.create_user("worker", password=ПАРОЛЬ, is_staff=True))
        self.assertEqual(сотрудник.get(ссылка).status_code, 403)
        # Чужие пути не отдаём
        for путь_ in ("delivery/../../gd/settings.py", "../settings.py", "other/x.jpg"):
            self.assertEqual(self.client.get(reverse("admin:private_file", args=[путь_])).status_code,
                             404, путь_)
        # Колонка «вручение» в списке заказов
        self.assertContains(self.client.get(reverse("admin:main_order_changelist")),
                            'alt="True"')

    def test_замена_удаляет_прежний_файл(self):
        self.загрузить(картинка())
        прежний = os.path.join(settings.PRIVATE_ROOT, self.заказ.delivery_proof.name)
        self.загрузить(SimpleUploadedFile("накладная.pdf", PDF))
        self.assertTrue(self.заказ.delivery_proof.name.endswith(".pdf"))
        self.assertFalse(os.path.exists(прежний))
        ответ = self.client.get(reverse("admin:private_file", args=[self.заказ.delivery_proof.name]))
        self.assertIn("attachment", ответ["Content-Disposition"])

    def test_чужие_файлы_не_принимаются(self):
        for файл in (SimpleUploadedFile("лист.pdf", b"MZ\x90\x00 not a pdf"),
                     SimpleUploadedFile("лист.exe", b"MZ\x90\x00")):
            with self.subTest(файл=файл.name):
                ответ = self.загрузить(файл)
                self.assertEqual(ответ.status_code, 200)
                self.assertFalse(self.заказ.delivery_proof)


@override_settings(**НАСТРОЙКИ)
class УсловияВозвратаТест(TestCase):

    def test_раздел_на_странице_доставки(self):
        html = " ".join(self.client.get(reverse("shop:delivery")).content.decode().split())
        for фраза in ("до 5 рабочих дней", "в течение 10 рабочих дней", "за свой счёт",
                      "на реквизиты, которые вы укажете в заявке", "договора-оферты"):
            self.assertIn(фраза, html)
        self.assertNotIn("СБП", html)          # оплаты через СБП на сайте пока нет

    def test_главная_не_обещает_забрать_вещь(self):
        # Оферта, п. 7.9: вещь покупатель отправляет сам
        html = " ".join(self.client.get(reverse("shop:home")).content.decode().split())
        self.assertNotIn("Забираем сами", html)
        self.assertIn("Вещь отправляете сами, деньги вернём в течение 10 рабочих дней", html)

    def test_миграция_меняет_только_непоправленный_текст(self):
        from importlib import import_module

        from django.apps import apps as live_apps

        from .models import SiteText

        миграция = import_module("main.migrations.0027_return_fact_text")
        запись = SiteText.objects.get(key="home_fact2_text")
        запись.text = миграция.СТАРЫЙ
        запись.save()
        миграция.вперёд(live_apps, None)
        запись.refresh_from_db()
        self.assertEqual(запись.text, миграция.НОВЫЙ)
        запись.text = "Свой текст заказчицы"
        запись.save()
        миграция.вперёд(live_apps, None)
        запись.refresh_from_db()
        self.assertEqual(запись.text, "Свой текст заказчицы")

    @override_settings(ONLINE_PAYMENT=True)
    def test_с_оплатой_на_сайте_про_карту_и_сбп(self):
        html = " ".join(self.client.get(reverse("shop:delivery")).content.decode().split())
        self.assertIn("Оплатили картой на сайте — на ту же карту", html)
        self.assertIn("Через СБП", html)


class ПустойПунктСпискаТест(TestCase):

    def test_по_русски(self):
        self.assertEqual(model_fields.BLANK_CHOICE_LABEL, "— не выбрано —")
        поле = Refund._meta.get_field("method")
        self.assertEqual(поле.get_choices(include_blank=True)[0][1], "— не выбрано —")

    def test_ночные_задачи_с_напоминанием(self):
        вывод = __import__("io").StringIO()
        call_command("run_tasks", "daily", stdout=вывод)
        self.assertIn("remind_overdue_returns", вывод.getvalue())
