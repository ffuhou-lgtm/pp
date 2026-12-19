# -*- coding: utf-8 -*-
"""
Карта сайта для поисковиков: страницы, коллекции и опубликованные товары.

Черновики и страницы кабинета сюда не попадают: в карте сайта место только
тому, что можно показать любому посетителю.
"""

from django.conf import settings
from django.contrib.sitemaps import Sitemap
from django.urls import reverse

from .models import Collection, Product


class _Базовая(Sitemap):
    # На своей машине сайт открыт по http, на сервере — по https
    protocol = "http" if settings.DEBUG else "https"


class СтраницыSitemap(_Базовая):
    changefreq = "weekly"

    def items(self):
        return ["home", "catalog", "about", "office", "contacts", "delivery",
                "payment", "offer", "privacy", "terms"]

    def location(self, item):
        return reverse("shop:%s" % item)

    def priority(self, item):
        return 1.0 if item == "home" else 0.5


class КоллекцииSitemap(_Базовая):
    changefreq = "weekly"
    priority = 0.7

    def items(self):
        return Collection.objects.filter(products__is_published=True).distinct()

    def location(self, obj):
        return obj.get_absolute_url()


class ТоварыSitemap(_Базовая):
    changefreq = "weekly"
    priority = 0.8

    def items(self):
        return Product.objects.filter(is_published=True)

    def lastmod(self, obj):
        return obj.updated_at

    def location(self, obj):
        return obj.get_absolute_url()


SITEMAPS = {
    "pages": СтраницыSitemap,
    "collections": КоллекцииSitemap,
    "products": ТоварыSitemap,
}
