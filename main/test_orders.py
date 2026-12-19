# -*- coding: utf-8 -*-
"""
Корзина, оформление заказа, заказы и адреса.

    python manage.py test main

Проверяется то, на чём магазин теряет деньги или доверие: остатки, цена
доставки, двойные заказы, чужие заказы и адреса.
"""

from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.core.cache import cache
from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import Address, Category, DeliveryMethod, Order, Product, ProductSize, Store
from .tests import НАСТРОЙКИ, в_админку

ПАРОЛЬ = "Ласточка-на-проводе-2026"


def товар(name="Платье изо льна", price=5400, stock=2):
    product = Product.objects.create(name=name, category=Category.objects.get(slug="dress"),
                                     price=price, is_published=True)
    ProductSize.objects.create(product=product, label="M", stock=stock)
    return product


@override_settings(**НАСТРОЙКИ)
class КорзинаИЗаказТест(TestCase):

    def setUp(self):
        cache.clear()
        self.платье = товар()
        self.курьер = DeliveryMethod.objects.get(name="Курьер по Москве")  # 350 ₽, нужен адрес
        self.самовывоз = DeliveryMethod.objects.get(name="Самовывоз")
        self.офис = Store.objects.get()   # заводит миграция 0019

    def положить(self, size="M", quantity=1):
        return self.client.post(reverse("shop:cart_add"),
                                {"slug": self.платье.slug, "size": size, "quantity": quantity})

    def анкета(self, **kwargs):
        страница = self.client.get(reverse("shop:checkout"))
        data = {"checkout_token": страница.context["checkout_token"],
                "first_name": "Анна", "last_name": "Петрова", "phone": "+7 926 712 12 76",
                "email": "anna@example.ru", "delivery": self.курьер.pk,
                "address": "Москва, Цветной бульвар, 15", "comment": "", "payment": "on_delivery", "offer": "on"}
        data.update(kwargs)
        return data

    def оформить(self, **kwargs):
        return self.client.post(reverse("shop:checkout"), self.анкета(**kwargs))

    def test_размер_обязателен_и_остаток_не_превысить(self):
        self.положить(size="")
        self.assertEqual(self.client.get(reverse("shop:cart")).context["rows"], [])
        self.положить(quantity=50)
        self.assertEqual(self.client.get(reverse("shop:cart")).context["rows"][0]["quantity"], 2)

    def test_снятый_с_продажи_уходит_из_корзины_и_счётчика(self):
        self.положить()
        self.платье.is_published = False
        self.платье.save()
        ответ = self.client.get(reverse("shop:cart"))
        self.assertEqual(ответ.context["rows"], [])
        self.assertEqual(ответ.context["cart_count"], 0)

    def test_заказ_списывает_остаток_и_считает_доставку(self):
        self.положить(quantity=2)
        ответ = self.оформить()
        order = Order.objects.get()
        self.assertRedirects(ответ, reverse("shop:checkout_done", args=[order.public_id]))
        self.assertEqual((order.shipping, order.total), (Decimal("350"), Decimal("11150")))
        self.assertEqual(order.items.get().quantity, 2)
        self.assertEqual(ProductSize.objects.get(product=self.платье).stock, 0)
        self.assertEqual(self.client.get(reverse("shop:cart")).context["rows"], [])

    def test_бесплатная_доставка_от_суммы(self):
        DeliveryMethod.objects.filter(pk=self.курьер.pk).update(free_from=5000)
        self.положить()
        self.оформить()
        self.assertEqual(Order.objects.get().shipping, 0)

    def test_самовывоз_из_единственного_офиса_без_выбора(self):
        self.положить()
        страница = self.client.get(reverse("shop:checkout"))
        self.assertContains(страница, "Самовывоз — из офиса")
        self.assertContains(страница, self.офис.address)
        self.assertNotContains(страница, "Магазин")
        # Офис один: покупатель его не выбирает, сервер подставляет сам
        self.оформить(delivery=self.самовывоз.pk, address="")
        order = Order.objects.get()
        self.assertEqual((order.store, order.address), (self.офис, ""))

    def test_самовывоз_при_нескольких_офисах_требует_выбора(self):
        второй = Store.objects.create(name="Второй офис", address="Москва, Тверская, 1",
                                      latitude="55.757000", longitude="37.615000")
        self.положить()
        self.assertContains(self.оформить(delivery=self.самовывоз.pk, address=""), "Выберите офис")
        self.assertFalse(Order.objects.exists())
        self.оформить(delivery=self.самовывоз.pk, store=второй.pk)
        self.assertEqual(Order.objects.get().store, второй)

    def test_доставка_курьером_офис_не_записывает(self):
        self.положить()
        self.оформить(store=self.офис.pk)   # курьер: офис из формы игнорируется
        order = Order.objects.get()
        self.assertIsNone(order.store)
        self.assertTrue(order.address)

    def test_длинное_имя_не_роняет_страницу_и_ввод_не_пропадает(self):
        self.положить()
        ответ = self.оформить(first_name="Я" * 500, phone="12")
        self.assertEqual(ответ.status_code, 200)
        self.assertContains(ответ, "проверьте номер")
        self.assertContains(ответ, 'value="Москва, Цветной бульвар, 15"')
        self.assertFalse(Order.objects.exists())

    def test_двойная_отправка_даёт_один_заказ(self):
        self.положить()
        data = self.анкета()
        self.client.post(reverse("shop:checkout"), data)
        self.client.post(reverse("shop:checkout"), data)
        self.assertEqual(Order.objects.count(), 1)

    def test_если_остаток_уменьшился_заказ_не_оформляется_молча(self):
        self.положить(quantity=2)
        data = self.анкета()
        ProductSize.objects.filter(product=self.платье).update(stock=1)  # пока заполняли форму
        ответ = self.client.post(reverse("shop:checkout"), data)
        self.assertRedirects(ответ, reverse("shop:cart"), fetch_redirect_response=False)
        self.assertFalse(Order.objects.exists())

    def test_номер_после_999_и_тот_же_ключ_формы(self):
        префикс = timezone.localdate().strftime("%y%m%d")
        общее = dict(first_name="Анна", phone="+7 926 712 12 76", delivery_name="Курьер")
        Order.objects.create(number="%s-999" % префикс, **общее)
        self.assertEqual(Order.objects.create(**общее).number, "%s-1000" % префикс)
        self.assertEqual(Order.objects.create(**общее).number, "%s-1001" % префикс)
        Order.objects.create(idempotency_key="ключ", **общее)
        with self.assertRaises(IntegrityError):
            Order.objects.create(idempotency_key="ключ", **общее)

    def test_страницу_заказа_видит_только_оформивший(self):
        self.положить()
        self.оформить()
        order = Order.objects.get()
        адрес = reverse("shop:checkout_done", args=[order.public_id])
        self.assertContains(self.client.get(адрес), order.number)
        self.assertEqual(self.client_class().get(адрес).status_code, 404)

    def test_частые_оформления_ограничены(self):
        self.положить()
        for _ in range(10):
            self.client.post(reverse("shop:checkout"), {"checkout_token": "нет"})
        self.assertEqual(self.client.post(reverse("shop:checkout"), {}).status_code, 429)

    def test_заказ_в_кабинете_только_у_владельца(self):
        анна = User.objects.create_user("anna@example.ru", email="anna@example.ru", password=ПАРОЛЬ)
        self.client.force_login(анна)
        self.положить()
        self.оформить()
        order = Order.objects.get()
        self.assertEqual(order.user, анна)
        self.assertContains(self.client.get(reverse("shop:account_orders")), order.number)
        self.client.force_login(User.objects.create_user("boris@example.ru", password=ПАРОЛЬ))
        self.assertNotContains(self.client.get(reverse("shop:account_orders")), order.number)
        self.assertEqual(self.client.get(reverse("shop:checkout_done", args=[order.public_id])).status_code, 404)


@override_settings(**НАСТРОЙКИ)
class АдресаТест(TestCase):

    def setUp(self):
        cache.clear()
        self.client.force_login(User.objects.create_user("anna@example.ru", password=ПАРОЛЬ))

    def адрес(self, **kwargs):
        data = {"city": "Москва", "street": "Цветной бульвар", "building": "15"}
        data.update(kwargs)
        return data

    def test_первый_адрес_основной_правка_и_выбор_основного(self):
        self.client.post(reverse("shop:account_addresses"), self.адрес())
        первый = Address.objects.get()
        self.assertTrue(первый.is_default)
        self.client.post(reverse("shop:account_addresses"), self.адрес(street="Тверская"))
        второй = Address.objects.exclude(pk=первый.pk).get()
        self.client.post(reverse("shop:account_addresses"), {"make_default": второй.pk})
        первый.refresh_from_db()
        второй.refresh_from_db()
        self.assertEqual((первый.is_default, второй.is_default), (False, True))
        self.client.post(reverse("shop:account_address_edit", args=[первый.pk]),
                         self.адрес(street="Арбат", flat="7"))
        первый.refresh_from_db()
        self.assertEqual(первый.street, "Арбат")

    def test_ошибки_видны_и_индекс_проверяется(self):
        ответ = self.client.post(reverse("shop:account_addresses"), self.адрес(city="", postcode="12ab"))
        self.assertContains(ответ, "Адрес не сохранён")
        self.assertContains(ответ, "Индекс — шесть цифр")
        self.assertFalse(Address.objects.exists())

    def test_чужой_адрес_не_изменить_и_не_удалить(self):
        чужой = Address.objects.create(user=User.objects.create_user("boris@example.ru"),
                                       city="Москва", street="Арбат", building="1")
        self.assertEqual(self.client.get(reverse("shop:account_address_edit", args=[чужой.pk])).status_code, 404)
        self.client.post(reverse("shop:account_addresses"), {"delete": чужой.pk})
        self.client.post(reverse("shop:account_addresses"), {"delete": "не-число"})
        self.assertTrue(Address.objects.filter(pk=чужой.pk).exists())


@override_settings(**НАСТРОЙКИ)
class ЗаказыВАдминкеТест(TestCase):

    def test_заказчик_видит_и_меняет_но_не_создаёт_и_не_удаляет(self):
        менеджер = User.objects.create_user("manager", password=ПАРОЛЬ, is_staff=True)
        менеджер.groups.add(Group.objects.get(name="Менеджер каталога"))
        order = Order.objects.create(first_name="Анна", phone="+7 926 712 12 76", delivery_name="Курьер")
        в_админку(self.client, менеджер)
        self.assertEqual(self.client.get(reverse("admin:main_order_changelist")).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:main_order_change", args=[order.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:main_order_add")).status_code, 403)
        ответ = self.client.post(reverse("admin:main_order_delete", args=[order.pk]), {"post": "yes"})
        self.assertEqual(ответ.status_code, 403)
        self.assertTrue(Order.objects.filter(pk=order.pk).exists())
