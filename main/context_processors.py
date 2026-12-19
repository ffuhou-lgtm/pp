# -*- coding: utf-8 -*-
"""
То, что нужно каждой странице витрины: счётчики коллекций в меню, подборка
для панели поиска, настройки магазина и число вещей в корзине.

Всё ленивое: страница, которая этого не выводит (например, админка), в базу
за этим не ходит. Сессию здесь не трогаем: иначе каждому посетителю, даже
поисковому роботу, заводилась бы запись в базе.
"""

import os

from django.conf import settings
from django.db.models import Count, Q
from django.utils.functional import SimpleLazyObject

from . import texts
from .cart import Cart
from .models import Collection, Product, ShopSettings, Store


def _menu_collections():
    """Коллекции для меню и подвала — как их настроили в админке.

    Только с галочкой «показывать в меню», в порядке поля «порядок», с числом
    опубликованных товаров (total). Раньше пять пунктов были вписаны прямо в
    шаблон: галочка, порядок и название на сайт не влияли, а новая коллекция
    в меню не появлялась.
    """
    # Порядок задаём явно: в запросе со счётчиком (GROUP BY) Django не
    # применяет порядок из Meta, и меню выстроилось бы как попало
    return list(Collection.objects.filter(show_in_menu=True).annotate(
        total=Count("products", filter=Q(products__is_published=True))
    ).order_by("position", "name"))


def _assets_version():
    """Время последней правки стилей, скрипта и роликов главной.

    Идёт в адрес файлов как ?v=…: на своей машине имена не меняются, и
    браузер держал бы в кэше старый скрипт. На сервере имена и так с хешем
    (collectstatic), лишний параметр им не мешает.
    """
    версия = 0
    for name in ("css/site.css", "js/site.js", "video/intro.mp4", "video/intro-tall.mp4",
                 "video/intro-poster.jpg", "video/intro-tall-poster.jpg",
                 "img/hero/hero-home.jpg", "img/hero/hero-home-tall.jpg"):
        try:
            версия = max(версия, int(os.path.getmtime(settings.BASE_DIR / "static" / name)))
        except OSError:
            pass
    return версия


def shop(request):
    return {
        "assets_version": SimpleLazyObject(_assets_version),
        # Только то, что ещё продаётся: снятое с публикации в счётчик не идёт
        "cart_count": SimpleLazyObject(lambda: Cart(request).count),
        "menu_collections": SimpleLazyObject(_menu_collections),
        # Срок возврата и прочие условия: шаблоны обещают то, что задано в админке
        "shop_settings": SimpleLazyObject(ShopSettings.get),
        # Включена ли оплата картой и через СБП на сайте (ONLINE_PAYMENT в .env)
        "online_payment": settings.ONLINE_PAYMENT,
        "online_sbp": settings.ONLINE_PAYMENT and settings.ONLINE_PAYMENT_SBP,
        # Демо-режим (DEBUG=1): на странице подтверждения почты показываем,
        # где искать код из письма, раз почтового сервера нет
        "demo_mode": settings.DEBUG,
        # Тексты страниц из админки («Тексты сайта»): {{ txt.footer_pitch }}
        "txt": texts.for_request(request),
        # Офис — адрес и часы для «Контактов»; первый по порядку, если их несколько
        "office": SimpleLazyObject(Store.objects.first),
        "popular_products": (
            Product.objects.filter(is_published=True)
            .select_related("category")
            .prefetch_related("sizes", "photos")[:4]
        ),
    }
