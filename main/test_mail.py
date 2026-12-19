# -*- coding: utf-8 -*-
"""
Письма: заказ, сброс пароля, «Напишите нам».

    python manage.py test main

В тестах Django подменяет почтовый сервер ящиком в памяти (mail.outbox), а
письма после записи в базу отправляются сразу, без фонового потока.
"""

import re

from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import DeliveryMethod, Order, Profile, ShopSettings
from .test_orders import товар
from .tests import НАСТРОЙКИ

ПАРОЛЬ = "Ласточка-на-проводе-2026"


@override_settings(**НАСТРОЙКИ)
class ПисьмаТест(TestCase):

    def setUp(self):
        cache.clear()
        настройки = ShopSettings.get()
        настройки.orders_email = "shop@example.ru"
        настройки.save()

    def обращение(self, **kwargs):
        data = {"first_name": "Анна", "last_name": "Петрова", "email": "anna@example.ru",
                "phone": "", "subject": "Размер", "message": "Когда будет размер S?", "website": ""}
        data.update(kwargs)
        return data

    def test_заказ_письмо_покупателю_и_магазину(self):
        платье = товар()
        self.client.post(reverse("shop:cart_add"), {"slug": платье.slug, "size": "M"})
        токен = self.client.get(reverse("shop:checkout")).context["checkout_token"]
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("shop:checkout"), {
                "checkout_token": токен, "first_name": "Анна", "last_name": "", "phone": "+7 926 712 12 76",
                "email": "anna@example.ru", "delivery": DeliveryMethod.objects.get(name="Курьер по Москве").pk,
                "address": "Москва, Тверская, 1", "comment": "<b>домофон 32</b>", "payment": "on_delivery", "offer": "on"})
        self.assertEqual(sorted(письмо.to[0] for письмо in mail.outbox), ["anna@example.ru", "shop@example.ru"])
        магазину = next(письмо for письмо in mail.outbox if письмо.to == ["shop@example.ru"])
        self.assertIn("Платье изо льна", магазину.body)
        self.assertIn("<b>домофон 32</b>", магазину.body)  # текстовое письмо, без &lt;
        self.assertEqual(магазину.reply_to, ["anna@example.ru"])

    def test_сброс_пароля_по_ссылке_из_письма(self):
        user = User.objects.create_user("anna@example.ru", email="anna@example.ru", password=ПАРОЛЬ)
        ответ = self.client.post(reverse("shop:password_reset"), {"email": "ANNA@example.ru"})
        self.assertRedirects(ответ, reverse("shop:password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)
        ссылка = re.search(r"https?://\S+", mail.outbox[0].body).group(0)
        страница = self.client.get("/" + ссылка.split("://", 1)[1].split("/", 1)[1], follow=True)
        новый = "Новый-пароль-для-Анны-2026"
        self.client.post(страница.redirect_chain[-1][0], {"new_password1": новый, "new_password2": новый})
        user.refresh_from_db()
        self.assertTrue(user.check_password(новый))

    def test_незнакомая_почта_без_письма_и_без_подсказки(self):
        ответ = self.client.post(reverse("shop:password_reset"), {"email": "nobody@example.ru"})
        self.assertRedirects(ответ, reverse("shop:password_reset_done"))
        self.assertEqual(mail.outbox, [])

    def test_напишите_нам_уходит_магазину(self):
        with self.captureOnCommitCallbacks(execute=True):
            ответ = self.client.post(reverse("shop:contacts"),
                                     self.обращение(subject="Вопрос\nBcc: spam@example.ru"))
        self.assertEqual(ответ.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)
        письмо = mail.outbox[0]
        self.assertEqual((письмо.to, письмо.reply_to), (["shop@example.ru"], ["anna@example.ru"]))
        self.assertNotIn("\n", письмо.subject)

    def test_робот_в_ловушке_письма_не_шлёт(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("shop:contacts"), self.обращение(website="http://spam.example"))
        self.assertEqual(mail.outbox, [])


@override_settings(**НАСТРОЙКИ)
class ЗаказыВФормеСвязиТест(TestCase):
    """«Напишите нам»: вошедшему покупателю под темой предлагаются его заказы,
    а магазин получает в письме ссылку на названный заказ."""

    def setUp(self):
        cache.clear()
        настройки = ShopSettings.get()
        настройки.orders_email = "shop@example.ru"
        настройки.save()
        self.анна = User.objects.create_user("anna@example.ru", email="anna@example.ru", password=ПАРОЛЬ,
                                             first_name="Анна", last_name="Петрова")
        Profile.objects.create(user=self.анна, phone="+7 926 000 00 00")
        self.борис = User.objects.create_user("boris@example.ru", email="boris@example.ru", password=ПАРОЛЬ)
        self.заказ_анны = self.заказ(self.анна)
        self.заказ_бориса = self.заказ(self.борис)
        self.адрес = reverse("shop:contacts")

    def заказ(self, user, **kwargs):
        return Order.objects.create(user=user, first_name="Имя", phone="+7 926 712 12 76",
                                    delivery_name="Курьер", total=6900, **kwargs)

    def обращение(self, **kwargs):
        data = {"first_name": "Анна", "last_name": "Петрова", "email": "anna@example.ru",
                "phone": "", "subject": "Размер", "message": "Когда будет размер S?", "website": ""}
        data.update(kwargs)
        return data

    def отправить(self, **kwargs):
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.адрес, self.обращение(**kwargs))
        return mail.outbox[-1].body

    def test_гостю_заказы_не_предлагаются(self):
        страница = self.client.get(self.адрес)
        self.assertNotContains(страница, "data-order-picks")
        self.assertNotContains(страница, self.заказ_анны.number)

    def test_покупатель_видит_свои_заказы_и_не_видит_чужие(self):
        self.client.force_login(self.анна)
        страница = self.client.get(self.адрес)
        self.assertContains(страница, "data-order-picks")
        self.assertContains(страница, 'data-order-pick="Вопрос по заказу № %s"' % self.заказ_анны.number)
        self.assertNotContains(страница, self.заказ_бориса.number)

    def test_предлагаются_пять_последних(self):
        старые = [self.заказ(self.анна) for _ in range(6)]
        self.client.force_login(self.анна)
        html = self.client.get(self.адрес).content.decode()
        self.assertEqual(html.count("data-order-pick="), 5)
        self.assertIn(старые[-1].number, html)          # самый свежий есть
        self.assertNotIn('№ %s"' % self.заказ_анны.number, html)   # самый старый не поместился

    def test_ссылка_плашки_подставляет_тему_только_для_своего_заказа(self):
        # Без скриптов плашка — ссылка «?order=номер»
        self.client.force_login(self.анна)
        своя = self.client.get(self.адрес, {"order": self.заказ_анны.number})
        self.assertContains(своя, 'value="Вопрос по заказу № %s"' % self.заказ_анны.number)
        чужая = self.client.get(self.адрес, {"order": self.заказ_бориса.number})
        self.assertNotContains(чужая, self.заказ_бориса.number)
        выдумка = self.client.get(self.адрес, {"order": '"><script>alert(1)</script>'})
        self.assertNotContains(выдумка, "<script>alert(1)</script>")

    def test_данные_из_кабинета_подставлены_в_форму(self):
        self.client.force_login(self.анна)
        страница = self.client.get(self.адрес)
        for значение in ("Анна", "Петрова", "anna@example.ru", "+7 926 000 00 00"):
            self.assertContains(страница, 'value="%s"' % значение)
        # Гостю подставлять нечего
        self.client.logout()
        self.assertNotContains(self.client.get(self.адрес), 'value="Анна"')

    def test_в_письме_ссылка_на_свой_заказ(self):
        self.client.force_login(self.анна)
        письмо = self.отправить(subject="Вопрос по заказу № %s" % self.заказ_анны.number)
        self.assertIn("Заказ %s от" % self.заказ_анны.number, письмо)
        self.assertIn(reverse("admin:main_order_change", args=[self.заказ_анны.pk]), письмо)
        self.assertIn("Написано из аккаунта: anna@example.ru", письмо)

    def test_номер_вписанный_руками_тоже_даёт_ссылку(self):
        self.client.force_login(self.анна)
        письмо = self.отправить(subject="не пришёл %s, где он?" % self.заказ_анны.number)
        self.assertIn(reverse("admin:main_order_change", args=[self.заказ_анны.pk]), письмо)

    def test_чужой_заказ_в_теме_ссылки_не_даёт(self):
        self.client.force_login(self.анна)
        письмо = self.отправить(subject="Вопрос по заказу № %s" % self.заказ_бориса.number)
        self.assertNotIn(reverse("admin:main_order_change", args=[self.заказ_бориса.pk]), письмо)
        self.assertNotIn("Заказ %s от" % self.заказ_бориса.number, письмо)
        # Сама тема доходит как написана: магазин видит, о чём спросили
        self.assertIn(self.заказ_бориса.number, письмо)

    def test_гость_с_номером_заказа_ссылки_не_получает(self):
        письмо = self.отправить(subject="Вопрос по заказу № %s" % self.заказ_анны.number)
        self.assertNotIn("/main/order/", письмо)
        self.assertNotIn("Написано из аккаунта", письмо)
