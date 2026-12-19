# -*- coding: utf-8 -*-
"""Разметка товара для поисковиков (main/seo.py): то, о чём писал Google
Search Console, — фото, доставка, возврат — и что разметка безопасна."""

import json
import re

from django.test import TestCase, override_settings

from .models import Category, DeliveryMethod, Product, ProductPhoto, ProductSize, ShopSettings
from .seo import _days
from .tests import НАСТРОЙКИ, картинка

SCHEMA = "https://schema.org/"


@override_settings(**НАСТРОЙКИ)
class РазметкаТовараТест(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.платье = Product.objects.create(
            name="Платье изо льна", category=Category.objects.get(slug="dress"),
            price=5400, is_published=True, description="Лён из Италии.",
        )
        ProductSize.objects.create(product=cls.платье, label="M", stock=2)
        for n in range(2):
            ProductPhoto.objects.create(product=cls.платье, image=картинка(), position=n)

    def разметка(self, товар=None):
        html = self.client.get((товар or self.платье).get_absolute_url()).content.decode()
        found = re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
        self.assertEqual(len(found), 1, "разметка товара должна быть одна")
        return json.loads(found[0]), html

    def test_товар_с_фото_ценой_и_наличием(self):
        данные, html = self.разметка()
        self.assertEqual(данные["@type"], "Product")
        self.assertEqual(данные["name"], "Платье изо льна")
        self.assertEqual(данные["description"], "Лён из Италии.")
        self.assertEqual(данные["brand"]["name"], "GOLDENTOMORROW")
        # Критическое замечание Google — нет «image»: теперь все фото, полными адресами
        self.assertEqual(len(данные["image"]), 2)
        self.assertTrue(all(адрес.startswith("http") for адрес in данные["image"]))
        offer = данные["offers"]
        self.assertEqual((offer["price"], offer["priceCurrency"]), ("5400.00", "RUB"))
        self.assertEqual(offer["availability"], SCHEMA + "InStock")
        self.assertEqual(offer["itemCondition"], SCHEMA + "NewCondition")
        # Старая microdata убрана: иначе товар на странице был бы описан дважды
        self.assertNotIn("itemprop", html)
        # Отзывов на сайте нет — и в разметке их нет
        self.assertNotIn("aggregateRating", данные)
        self.assertNotIn("review", данные)

    def test_распроданный(self):
        ProductSize.objects.filter(product=self.платье).update(stock=0)
        данные, _ = self.разметка()
        self.assertEqual(данные["offers"]["availability"], SCHEMA + "OutOfStock")

    def test_доставка_по_россии(self):
        DeliveryMethod.objects.filter(name="Доставка по России").update(
            price=200, note="2–7 дней, отправим трек-номер")
        доставка = self.разметка()[0]["offers"]["shippingDetails"]
        self.assertEqual(доставка["shippingRate"], {"@type": "MonetaryAmount", "value": 200.0,
                                                    "currency": "RUB"})
        self.assertEqual(доставка["shippingDestination"]["addressCountry"], "RU")
        срок = доставка["deliveryTime"]["transitTime"]
        self.assertEqual((срок["minValue"], срок["maxValue"], срок["unitCode"]), (2, 7, "DAY"))

    def test_бесплатная_доставка_от_суммы(self):
        DeliveryMethod.objects.filter(name="Доставка по России").update(price=200, free_from=5000)
        доставка = self.разметка()[0]["offers"]["shippingDetails"]
        self.assertEqual(доставка["shippingRate"]["value"], 0.0)

    def test_без_доставки_по_россии_нет_и_разметки_доставки(self):
        # Курьер по Москве в разметку не идёт: Google понял бы его как доставку по стране
        DeliveryMethod.objects.filter(name__icontains="росси").update(is_active=False)
        self.assertNotIn("shippingDetails", self.разметка()[0]["offers"])

    def test_возврат_из_настроек_магазина(self):
        настройки = ShopSettings.get()
        настройки.return_days = 21
        настройки.save()
        возврат = self.разметка()[0]["offers"]["hasMerchantReturnPolicy"]
        self.assertEqual(возврат["merchantReturnDays"], 21)
        self.assertEqual(возврат["applicableCountry"], "RU")
        self.assertEqual(возврат["returnPolicyCategory"], SCHEMA + "MerchantReturnFiniteReturnWindow")
        self.assertEqual(возврат["returnFees"], SCHEMA + "ReturnFeesCustomerResponsibility")
        self.assertEqual(set(возврат["returnMethod"]), {SCHEMA + "ReturnByMail", SCHEMA + "ReturnInStore"})

    def test_название_не_ломает_страницу(self):
        опасное = 'Платье </script><script>alert(1)</script> & «кавычки»'
        Product.objects.filter(pk=self.платье.pk).update(name=опасное)
        данные, html = self.разметка()
        self.assertNotIn("<script>alert(1)", html)
        # Из разметки название читается как было
        self.assertEqual(данные["name"], опасное)


class СрокДоставкиТест(TestCase):

    def test_срок_из_пояснения(self):
        self.assertEqual(_days("2–7 дней, отправим трек-номер"), (2, 7))
        self.assertEqual(_days("3-5 дней"), (3, 5))
        self.assertEqual(_days("Завтра, интервал выберете в СМС"), (1, 1))
        self.assertEqual(_days("около 4 дней"), (4, 4))
        self.assertIsNone(_days("Отправим как сможем"))
        self.assertIsNone(_days(""))
