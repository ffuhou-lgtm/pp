# -*- coding: utf-8 -*-
"""
Оформление сайта под требования банка-эквайера «Авангард» («Требуемый
текст на сайте»): страница «Оплата», значки платёжных систем на главной и
на странице оплаты, галочка согласия с офертой при оформлении заказа.
"""

import re

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import DeliveryMethod, Order, ShopSettings
from .test_orders import товар
from .tests import НАСТРОЙКИ

ТЕКСТ_БАНКА = ("При оплате заказа банковской картой ввод реквизитов карты происходит в системе")
ЗНАЧКИ = ('alt="Visa"', 'alt="Mastercard"', 'alt="Мир"')
СБП = 'alt="СБП — система быстрых платежей"'


@override_settings(**НАСТРОЙКИ)
class СтраницаОплатыТест(TestCase):

    def test_страница_оплаты_по_требованиям_банка(self):
        ответ = self.client.get(reverse("shop:payment"))
        self.assertContains(ответ, "<h1 class=\"display pagehead__title\">Оплата</h1>", html=False)
        html = " ".join(ответ.content.decode().split())
        self.assertIn(ТЕКСТ_БАНКА, html)
        self.assertIn("никто, включая наш интернет-магазин, не может их получить", html)
        self.assertIn("указаны в рублях", html)
        self.assertIn("в течение 10 рабочих дней", html)      # как в п. 7.11 оферты
        for значок in ЗНАЧКИ:
            # Значки и на самой странице, и в подвале
            self.assertGreaterEqual(html.count(значок), 2, значок)

    def test_пока_оплата_выключена_страница_честно_говорит_скоро(self):
        html = self.client.get(reverse("shop:payment")).content.decode()
        self.assertIn("Скоро: подключаем оплату на сайте", html)
        self.assertNotIn("По QR-коду через СБП", html)
        # Значок СБП не обещает того, чего на оформлении нет
        self.assertNotIn(СБП, html)

    @override_settings(ONLINE_PAYMENT=True)
    def test_с_включённой_оплатой_карта_и_сбп(self):
        html = self.client.get(reverse("shop:payment")).content.decode()
        self.assertIn("Банковской картой на сайте", html)
        self.assertIn("По QR-коду через СБП", html)
        self.assertNotIn("Скоро: подключаем", html)
        self.assertIn(СБП, html)

    def test_значки_и_ссылка_на_главной(self):
        html = self.client.get(reverse("shop:home")).content.decode()
        for значок in ЗНАЧКИ:
            self.assertIn(значок, html)
        self.assertIn('href="%s"' % reverse("shop:payment"), html)

    def test_страница_в_карте_сайта(self):
        self.assertContains(self.client.get("/sitemap.xml"), "/payment/")


@override_settings(**НАСТРОЙКИ)
class СогласиеСОфертойТест(TestCase):

    def setUp(self):
        cache.clear()
        self.платье = товар()
        self.client.post(reverse("shop:cart_add"), {"slug": self.платье.slug, "size": "M"})

    def анкета(self, **kwargs):
        страница = self.client.get(reverse("shop:checkout"))
        data = {"checkout_token": страница.context["checkout_token"],
                "first_name": "Анна", "phone": "+7 926 712 12 76", "email": "anna@example.ru",
                "delivery": DeliveryMethod.objects.get(name="Курьер по Москве").pk,
                "address": "Москва, Тверская, 1", "payment": "on_delivery"}
        data.update(kwargs)
        return data

    def test_галочка_на_странице_оформления(self):
        html = self.client.get(reverse("shop:checkout")).content.decode()
        self.assertIn('name="offer" required data-offer', html)
        # Кнопку включает скрипт, когда галочка стоит
        self.assertIn("data-needs-offer", html)
        # Подпись — слово в слово из п. 1.2 оферты
        подпись = re.sub(r"<[^>]+>", "", re.search(r'class="check summary__offer">(.*?)</label>',
                                                   html, re.S).group(1))
        self.assertEqual(" ".join(подпись.split()),
                         "Я прочитал(-а) Условия Договора и согласен(-на) с условиями")
        self.assertIn("«Я прочитал(-а) Условия Договора и согласен(-на) с условиями»",
                      текст_оферты(self.client))

    def test_без_согласия_заказ_не_оформляется(self):
        ответ = self.client.post(reverse("shop:checkout"), self.анкета())
        self.assertEqual(ответ.status_code, 200)
        self.assertContains(ответ, "Подтвердите, что принимаете условия договора-оферты")
        self.assertFalse(Order.objects.exists())

    def test_с_согласием_заказ_оформляется(self):
        self.client.post(reverse("shop:checkout"), self.анкета(offer="on"))
        self.assertEqual(Order.objects.count(), 1)


def текст_оферты(client):
    """Сам договор, без шапки и подвала (в подвале — название из «Текстов сайта»)."""
    html = client.get(reverse("shop:offer")).content.decode()
    договор = html[html.index('class="shell legal"'):html.index('class="colophon')]
    return " ".join(договор.split())


@override_settings(**НАСТРОЙКИ)
class ОфертаБанкаТест(TestCase):
    """Оферта — редакция, согласованная с банком: панель её не меняет."""

    def test_исполнитель_и_реквизиты_из_договора(self):
        договор = текст_оферты(self.client)
        # В демо-копии реквизиты заказчика заменены на учебные
        self.assertIn("заключается между ООО «Смарт Цифровые Решения» "
                      "(далее Исполнитель)", договор)
        self.assertIn("ИНН: 7701234567", договор)
        self.assertIn('href="mailto:info@goto.com"', договор)
        self.assertNotIn("ИП ", договор)

    def test_срок_возврата_не_зависит_от_настроек(self):
        настройки = ShopSettings.get()
        настройки.return_days = 21
        настройки.save()
        договор = текст_оферты(self.client)
        self.assertIn("в течение 7 (семи) календарных дней с момента получения Товара", договор)
        self.assertNotIn("21 д", договор)

    def test_ссылка_на_условия_возврата(self):
        self.assertIn('href="%s#buyers"' % reverse("shop:delivery"), текст_оферты(self.client))
