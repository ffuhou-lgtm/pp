# -*- coding: utf-8 -*-
"""
Поисковики: robots.txt, карта сайта и значок.

    python manage.py test main
"""

from django.conf import settings
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Collection, Product
from .test_orders import товар
from .tests import НАСТРОЙКИ


@override_settings(**НАСТРОЙКИ)
class ПоисковикиТест(TestCase):

    def test_robots_закрывает_личное_и_не_выдаёт_админку(self):
        ответ = self.client.get("/robots.txt")
        self.assertEqual(ответ.status_code, 200)
        self.assertTrue(ответ.headers["Content-Type"].startswith("text/plain"))
        текст = ответ.content.decode()
        for закрыто in ("/cart/", "/checkout/", "/account/", "/search/", "/wishlist/"):
            self.assertIn("Disallow: %s" % закрыто, текст)
        self.assertIn("Sitemap: http://testserver/sitemap.xml", текст)
        self.assertNotIn(settings.ADMIN_URL.strip("/"), текст)
        # Устаревшие указания, на которые ругаются проверки robots.txt
        self.assertNotIn("Host:", текст)
        self.assertNotIn("Crawl-delay", текст)

    def test_карта_сайта_без_черновиков(self):
        платье = товар()
        платье.collections.add(Collection.objects.get(slug="women"))
        черновик = Product.objects.create(name="Черновик", category=платье.category, price=100)
        ответ = self.client.get("/sitemap.xml")
        self.assertEqual(ответ.status_code, 200)
        карта = ответ.content.decode()
        self.assertIn(платье.get_absolute_url(), карта)
        self.assertIn(reverse("shop:collection", args=["women"]), карта)
        self.assertIn(reverse("shop:catalog"), карта)
        self.assertNotIn(черновик.get_absolute_url(), карта)
        self.assertNotIn(reverse("shop:cart"), карта)

    def test_значок_сайта(self):
        ответ = self.client.get("/favicon.ico")
        self.assertEqual(ответ.status_code, 301)
        self.assertTrue(ответ["Location"].endswith("/static/favicon.ico"))
