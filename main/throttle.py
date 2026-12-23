# -*- coding: utf-8 -*-
"""
Предел частых отправок форм витрины: корзина, оформление, адреса.

Бережёт не пароль (это делают счётчики входа), а сам магазин: скрипт, который
сотни раз в минуту кладёт товар в корзину или оформляет заказы, забивает базу
и путает остатки. Адрес посетителя берётся так же, как у входа в админку, с
учётом своего nginx (main/admin_site.client_ip).

Окно фиксированное: первая отправка открывает его на window секунд. Счётчик
лежит в общем файловом кеше; две одновременные записи могут посчитаться за
одну — для такого предела это не страшно. Проверка идёт после CSRF, а отказ —
страница с кодом 429, без перенаправлений.
"""

import time
from functools import wraps

from django.core.cache import cache
from django.shortcuts import render

from .admin_site import client_ip
from .security_log import событие


def over_limit(key, limit, window):
    now = time.time()
    entry = cache.get(key)
    if not entry or entry["until"] <= now:
        entry = {"count": 0, "until": now + window}
    entry["count"] += 1
    cache.set(key, entry, int(entry["until"] - now) + 1)
    return entry["count"] > limit


def limit_posts(name, limit, window):
    """Не больше limit отправок формы за window секунд с одного адреса."""
    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if request.method == "POST" and over_limit(
                    "rate:%s:%s" % (name, client_ip(request)), limit, window):
                событие("RATE_LIMIT", форма=name, адрес=client_ip(request), путь=request.path)
                return render(request, "shop/too_many.html",
                              {"minutes": max(1, window // 60)}, status=429)
            return view(request, *args, **kwargs)
        return wrapped
    return decorator
