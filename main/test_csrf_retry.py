# -*- coding: utf-8 -*-
"""
«Форма устарела» на входе и регистрации (жалоба заказчицы, 21.10).

Страница с формой из памяти браузера несла старый токен защиты, и вход
или регистрация упирались в тупиковую страницу. Теперь:
- такие формы при отказе открываются заново со свежим токеном и просьбой
  повторить (main.views.csrf_failure), а сама отправка не выполняется;
- скрипт может взять свежий токен у сайта (/csrf-token/).
"""

import re

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .tests import НАСТРОЙКИ


@override_settings(**НАСТРОЙКИ)
class УстаревшаяФормаТест(TestCase):

    def setUp(self):
        # Обычный тестовый клиент CSRF не проверяет — здесь нужна настоящая проверка
        self.client = Client(enforce_csrf_checks=True)
        self.client.get(reverse("shop:home"))          # браузер получил куку с токеном

    def test_вход_со_старым_токеном_открывает_форму_заново(self):
        адрес = reverse("shop:login") + "?next=/"
        ответ = self.client.post(адрес, {
            "csrfmiddlewaretoken": "x" * 64, "email": "anna@example.ru", "password": "что-то",
        })
        # Не тупик 403, а та же форма (с тем же next), и никто не вошёл
        self.assertRedirects(ответ, адрес, fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)
        страница = self.client.get(адрес)
        self.assertContains(страница, "Страница успела устареть")
        self.assertContains(страница, 'name="csrfmiddlewaretoken"')

    def test_регистрация_без_токена_не_создаёт_покупателя(self):
        адрес = reverse("shop:register")
        ответ = self.client.post(адрес, {
            "first_name": "Анна", "email": "anna@example.ru",
            "password": "gt7Rq2xx", "password2": "gt7Rq2xx",
        })
        self.assertRedirects(ответ, адрес, fetch_redirect_response=False)
        self.assertFalse(get_user_model().objects.filter(email="anna@example.ru").exists())

    def test_напишите_нам_тоже_повторяется(self):
        ответ = self.client.post(reverse("shop:contacts"), {"message": "Привет"})
        self.assertRedirects(ответ, reverse("shop:contacts"), fetch_redirect_response=False)

    def test_прочие_формы_по_прежнему_получают_отказ(self):
        # Добавить в корзину по GET нельзя — для неё остаётся страница «Форма устарела»
        ответ = self.client.post(reverse("shop:cart_add"), {"slug": "что-то"})
        self.assertEqual(ответ.status_code, 403)
        self.assertContains(ответ, "Форма устарела", status_code=403)

    def test_свежий_токен_проходит_проверку(self):
        ответ = self.client.get(reverse("shop:csrf_token"))
        self.assertEqual(ответ.status_code, 200)
        self.assertIn("no-store", ответ["Cache-Control"])
        токен = ответ.json()["token"]
        self.assertTrue(re.fullmatch(r"[A-Za-z0-9]{64}", токен))
        # С этим токеном вход проходит защиту: неверный пароль — обычная форма с ошибкой
        ответ = self.client.post(reverse("shop:login"), {
            "csrfmiddlewaretoken": токен, "email": "nobody@example.ru", "password": "что-то",
        })
        self.assertEqual(ответ.status_code, 200)
        self.assertNotContains(ответ, "Страница успела устареть")

    def test_токен_только_по_get(self):
        # POST без токена отсекает защита (403), с токеном — require_GET (405)
        self.assertIn(self.client.post(reverse("shop:csrf_token")).status_code, (403, 405))
