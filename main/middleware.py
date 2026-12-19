# -*- coding: utf-8 -*-
"""
Страницы с личными данными браузер хранить не должен.

Без запрета браузер кладёт страницу в кеш и в «мгновенный возврат назад»:
вышел из кабинета на чужом или общем компьютере, следующий человек нажал
«Назад» — и видит заказы, адреса и телефон. Заголовок Cache-Control: no-store
это закрывает.

Запрет стоит только там, где есть личное: кабинет со входом и
восстановлением пароля, оформление заказа и «Напишите нам» у вошедшего
покупателя (в форму подставлены его данные и заказы). Витрину не трогаем —
ей быстрый возврат назад нужен.

Админка здесь не упомянута: Django закрывает её страницы от кеша сам.
"""

from django.utils.cache import add_never_cache_headers

# Начала адресов из main/urls.py
ЛИЧНЫЕ = ("account/", "checkout/", "pay/")


class PrivatePagesMiddleware:

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        match = getattr(request, "resolver_match", None)
        if match is None or match.namespace != "shop" or response.has_header("Cache-Control"):
            return response
        личная = match.route.startswith(ЛИЧНЫЕ) or (
            match.url_name == "contacts" and request.user.is_authenticated)
        if личная:
            add_never_cache_headers(response)
        return response
