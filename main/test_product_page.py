# -*- coding: utf-8 -*-
"""
Карточка товара и витрина: распроданные размеры и товары, фото на весь
экран, панель покупки на телефоне, баннер на широком мониторе, вышивка
рядом с формой «Напишите нам». В конце — удаление товаров из панели.

Поведение в браузере (листание, увеличение, всплывающий выбор размера)
проверяется вручную; здесь — что разметка для него на месте и что без
скрипта всё по-прежнему работает обычной формой.
"""

import os
import re

from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Category, Order, OrderItem, Product, ProductPhoto, ProductSize
from .tests import НАСТРОЙКИ, в_админку, картинка, менеджер_каталога


@override_settings(**НАСТРОЙКИ)
class КарточкаТовараТест(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.платье = Product.objects.create(
            name="Платье изо льна", category=Category.objects.get(slug="dress"),
            price=5400, is_published=True,
        )
        for n, (label, stock) in enumerate([("S", 0), ("M", 2), ("L", 0)]):
            ProductSize.objects.create(product=cls.платье, label=label, stock=stock, position=n)
        for n in range(3):
            ProductPhoto.objects.create(product=cls.платье, image=картинка(), position=n)

        cls.костюм = Product.objects.create(
            name="Костюм из футера", category=Category.objects.get(slug="suit"),
            price=8200, is_published=True,
        )
        ProductSize.objects.create(product=cls.костюм, label="M", stock=0)
        ProductPhoto.objects.create(product=cls.костюм, image=картинка())

    def страница(self, товар):
        return self.client.get(товар.get_absolute_url()).content.decode()

    def test_распроданный_размер_нельзя_выбрать_и_он_серый(self):
        html = self.страница(self.платье)
        размеры = re.findall(r'<label class="product__size([^"]*)"[^>]*>\s*<input[^>]*value="(\w+)"([^>]*)>', html)
        self.assertEqual([(label, "product__size--out" in cls, "disabled" in rest)
                          for cls, label, rest in размеры],
                         [("S", True, True), ("M", False, False), ("L", True, True)])
        # Класс, под который нет стилей, больше не ставится
        self.assertNotIn(" is-out", html)

    def test_товар_в_наличии_без_надписи(self):
        html = self.страница(self.платье)
        self.assertNotIn("Временно нет в наличии", html)
        self.assertIn("Добавить в корзину", html)

    def test_распроданный_товар_подписан(self):
        html = self.страница(self.костюм)
        self.assertIn('<p class="product__stock">Временно нет в наличии</p>', html)
        self.assertRegex(html, r'<button class="btn btn--block" type="submit"\s+disabled>\s*Нет в наличии')
        # Внизу экрана телефона — та же надпись вместо кнопки, выбирать нечего
        self.assertIn('<p class="buybar__out">Временно нет в наличии</p>', html)
        self.assertNotIn("data-sheet", html)
        self.assertNotIn("Выберите размер, чтобы", html)

    def test_ярлык_в_каталоге_только_у_распроданного(self):
        html = self.client.get(reverse("shop:catalog")).content.decode()
        карточки = re.split(r'<article class="look"', html)[1:]
        ярлыки = {re.search(r'class="look__name">([^<]+)<', к).group(1): "look__badge" in к
                  for к in карточки}
        self.assertEqual(ярлыки, {"Платье изо льна": False, "Костюм из футера": True})
        self.assertIn('<p class="look__badge">Нет в наличии</p>', html)

    def test_фото_можно_открыть_на_весь_экран(self):
        html = self.страница(self.платье)
        # Все три фото помечены для просмотра, галерея обёрнута для счётчика
        self.assertEqual(html.count("data-photo"), 3)
        self.assertIn('<div class="product__media" data-gallery>', html)

    def test_панель_покупки_работает_с_той_же_формой(self):
        html = self.страница(self.платье)
        self.assertIn('id="buy"', html)
        # Без скрипта панели не видно — остаётся кнопка в форме
        self.assertIn('<div class="buybar" data-buybar hidden>', html)
        self.assertRegex(html, r'<button class="btn buybar__add" type="submit" form="buy"[^>]*>В корзину · 5400 ₽')
        # В списке размеров распроданные отключены, остальные — нет
        кнопки = re.findall(r'data-sheet-size="(\w+)" aria-pressed="false"([^>]*)>', html)
        self.assertEqual([(label, "disabled" in rest) for label, rest in кнопки],
                         [("S", True), ("M", False), ("L", True)])

    def test_в_корзину_по_форме_без_скрипта(self):
        ответ = self.client.post(reverse("shop:cart_add"), {"slug": self.платье.slug, "size": "M"})
        self.assertRedirects(ответ, reverse("shop:cart"), fetch_redirect_response=False)
        # Распроданный размер в корзину не попадает, даже если его прислать
        ответ = self.client.post(reverse("shop:cart_add"), {"slug": self.платье.slug, "size": "S"})
        self.assertRedirects(ответ, self.платье.get_absolute_url(), fetch_redirect_response=False)
        self.assertEqual(len(self.client.session["cart"]), 1)


@override_settings(**НАСТРОЙКИ)
class ВитринаТест(TestCase):

    def test_баннер_с_рамкой_для_широкого_монитора(self):
        for адрес in (reverse("shop:catalog"), reverse("shop:collection", args=["new"]),
                      reverse("shop:wishlist")):
            html = self.client.get(адрес).content.decode()
            self.assertIn('class="band-hero__ambient"', html, адрес)
            self.assertIn('<div class="band-hero__frame">', html, адрес)

    def test_вышивка_рядом_с_формой(self):
        html = self.client.get(reverse("shop:contacts")).content.decode()
        self.assertIn('<figure class="write__mark">', html)
        self.assertIn("brand-embroidery", html)
        # Форма по-прежнему внутри блока «Напишите нам»
        self.assertLess(html.index('<div class="write">'), html.index('action="/contacts/#write"'))


@override_settings(**НАСТРОЙКИ)
class УдалениеТоваровТест(TestCase):
    """«Удалить выбранные товары» в списке товаров панели."""

    def setUp(self):
        в_админку(self.client, менеджер_каталога())
        категория = Category.objects.get(slug="dress")
        self.черновик = Product.objects.create(name="Черновик", category=категория, price=100)
        self.на_сайте = Product.objects.create(name="На сайте", category=категория, price=200,
                                               is_published=True)
        ProductSize.objects.create(product=self.на_сайте, label="M", stock=3)
        self.фото = ProductPhoto.objects.create(product=self.на_сайте, image=картинка())
        self.проданный = Product.objects.create(name="Проданный", category=категория, price=300,
                                                is_published=True)
        order = Order.objects.create(first_name="Анна", phone="+7 926 712 12 76",
                                     delivery_name="Курьер", total=300)
        OrderItem.objects.create(order=order, product=self.проданный, product_name="Проданный",
                                 size="M", price=300, quantity=1)
        self.список = reverse("admin:main_product_changelist")

    def выбрать(self, *товары, **extra):
        data = {"action": "delete_selected", "_selected_action": [т.pk for т in товары]}
        data.update(extra)
        return self.client.post(self.список, data, follow=True)

    def test_пункт_в_списке_действий(self):
        self.assertContains(self.client.get(self.список), "Удалить выбранные товары")

    def test_сначала_подтверждение_потом_удаление(self):
        ответ = self.выбрать(self.черновик, self.на_сайте)
        # Страница «Вы уверены?» — пока ничего не удалено
        self.assertContains(ответ, 'name="post" value="yes"')
        self.assertEqual(Product.objects.filter(pk__in=[self.черновик.pk, self.на_сайте.pk]).count(), 2)
        фото = self.фото.image.path
        with self.captureOnCommitCallbacks(execute=True):
            self.выбрать(self.черновик, self.на_сайте, post="yes")
        self.assertFalse(Product.objects.filter(pk__in=[self.черновик.pk, self.на_сайте.pk]).exists())
        # Вместе с товаром ушли его размеры и файлы фото
        self.assertFalse(ProductSize.objects.filter(product_id=self.на_сайте.pk).exists())
        self.assertFalse(os.path.exists(фото))

    def test_проданный_не_удаляется(self):
        ответ = self.выбрать(self.проданный, self.черновик)
        self.assertContains(ответ, "по ним есть заказы")
        self.assertContains(ответ, "Проданный")
        # На подтверждение уходит только черновик
        html = ответ.content.decode()
        выбранные = re.findall(r'name="_selected_action" value="(\d+)"', html)
        self.assertEqual(выбранные, [str(self.черновик.pk)])
        self.выбрать(self.черновик, post="yes")
        self.assertTrue(Product.objects.filter(pk=self.проданный.pk).exists())
        self.assertFalse(Product.objects.filter(pk=self.черновик.pk).exists())

    def test_только_проданные_ничего_не_удаляет(self):
        ответ = self.выбрать(self.проданный, post="yes")
        self.assertContains(ответ, "по ним есть заказы")
        self.assertTrue(Product.objects.filter(pk=self.проданный.pk).exists())

    def test_кнопка_удалить_в_карточке(self):
        удалить = lambda товар: reverse("admin:main_product_delete", args=[товар.pk])
        self.assertEqual(self.client.get(удалить(self.на_сайте)).status_code, 200)
        self.assertEqual(self.client.get(удалить(self.проданный)).status_code, 403)
