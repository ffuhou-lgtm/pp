# -*- coding: utf-8 -*-
"""
Дыры, найденные проверкой безопасности, и их заплаты.

    python manage.py test main
"""

from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from .admin_site import LOGIN_LIMIT_IP, client_ip
from .models import (DeliveryMethod, Order, ProductSize, ReturnItem, ReturnRequest,
                     ShopSettings)
from .test_orders import товар
from .tests import НАСТРОЙКИ, ввести_код

ПАРОЛЬ = "Ласточка-на-проводе-2026"


@override_settings(**НАСТРОЙКИ)
class ВходВАдминкуТест(TestCase):

    def test_сессия_покупателя_не_снимает_блокировку(self):
        cache.clear()
        User.objects.create_user("razrab", password=ПАРОЛЬ, is_staff=True, is_superuser=True)
        self.client.force_login(User.objects.create_user("buyer@example.ru", password=ПАРОЛЬ))
        вход = reverse("admin:login")
        for _ in range(LOGIN_LIMIT_IP):
            self.client.post(вход, {"username": "razrab", "password": "неверный"})
        ответ = self.client.post(вход, {"username": "razrab", "password": ПАРОЛЬ})
        self.assertEqual(ответ.status_code, 429)

    def test_ipv6_считается_по_сети(self):
        запрос = RequestFactory()
        первый = запрос.get("/", REMOTE_ADDR="2001:db8:1:2::1")
        второй = запрос.get("/", REMOTE_ADDR="2001:db8:1:2:ffff::9")
        self.assertEqual(client_ip(первый), client_ip(второй))
        self.assertEqual(client_ip(запрос.get("/", REMOTE_ADDR="10.0.0.7")), "10.0.0.7")


@override_settings(**НАСТРОЙКИ)
class ЗаказыТест(TestCase):

    def setUp(self):
        cache.clear()
        настройки = ShopSettings.get()
        настройки.orders_email = "shop@example.ru"
        настройки.save()
        self.анна = User.objects.create_user("anna@example.ru", email="anna@example.ru",
                                             password=ПАРОЛЬ)
        self.платье = товар(price=1000, stock=5)
        self.курьер = DeliveryMethod.objects.get(name="Курьер по Москве")
        self.client.force_login(self.анна)

    def оформить(self, quantity=1, **kwargs):
        self.client.post(reverse("shop:cart_add"),
                         {"slug": self.платье.slug, "size": "M", "quantity": quantity})
        токен = self.client.get(reverse("shop:checkout")).context["checkout_token"]
        data = {"checkout_token": токен, "first_name": "Анна", "last_name": "",
                "phone": "+7 926 712 12 76", "email": "anna@example.ru",
                "delivery": self.курьер.pk, "address": "Москва, Тверская, 1",
                "comment": "", "payment": "on_delivery", "offer": "on"}
        data.update(kwargs)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("shop:checkout"), data)
        return Order.objects.latest("id")

    def остаток(self):
        return ProductSize.objects.get(product=self.платье, label="M").stock

    def test_подделанное_поле_баллов_скидки_не_даёт(self):
        # Балльной системы нет: поле из старой формы сервер не читает вовсе
        order = self.оформить(quantity=2, bonus=1500)
        self.assertEqual(order.total, 2000 + 350)

    def test_в_корзину_не_больше_десяти(self):
        ProductSize.objects.filter(product=self.платье).update(stock=50)
        self.client.post(reverse("shop:cart_add"),
                         {"slug": self.платье.slug, "size": "M", "quantity": 50})
        self.assertEqual(self.client.get(reverse("shop:cart")).context["rows"][0]["quantity"], 10)

    def test_отмена_возвращает_вещи_один_раз_и_окончательна(self):
        order = self.оформить(quantity=2)
        self.assertEqual(self.остаток(), 3)
        order.status = Order.Status.CANCELLED
        order.save()
        order.save()
        self.assertEqual(self.остаток(), 5)
        order.status = Order.Status.NEW
        with self.assertRaises(ValueError):
            order.save()

    def test_письмо_покупателю_без_текста_из_формы(self):
        self.оформить(first_name="Перейдите на evil.example", address="evil.example/pay")
        письмо = next(m for m in mail.outbox if m.to == ["anna@example.ru"])
        self.assertNotIn("evil.example", письмо.body)
        self.assertNotIn("evil.example", письмо.subject)

    def test_сумма_возврата_равна_цене_возвращаемых_вещей(self):
        order = self.оформить(quantity=2)                     # вещей на 2000 ₽
        order.status = Order.Status.DONE
        order.save()
        заявка = ReturnRequest.objects.create(order=order, user=self.анна, reason="Мало")
        ReturnItem.objects.create(request=заявка, order_item=order.items.get(), quantity=1)
        self.assertEqual(заявка.amount, 1000)
        заявка.status = ReturnRequest.Status.REFUNDED
        заявка.save()
        заявка.save()
        self.assertEqual(self.остаток(), 4)                   # вещь вернулась на склад один раз
        # «Деньги возвращены» — последний статус
        заявка.status = ReturnRequest.Status.DECLINED
        with self.assertRaises(ValueError):
            заявка.save()


@override_settings(**НАСТРОЙКИ)
class ПанельУправленияТест(TestCase):

    def setUp(self):
        cache.clear()
        self.сотрудник = User.objects.create_user("owner@example.ru", email="owner@example.ru",
                                                  password=ПАРОЛЬ, is_staff=True,
                                                  is_superuser=True)
        self.вход = reverse("shop:admin_enter")

    def test_покупатель_не_видит_кнопку_и_страницу(self):
        self.client.force_login(User.objects.create_user("buyer@example.ru", password=ПАРОЛЬ))
        self.assertNotContains(self.client.get(reverse("shop:account_profile")), self.вход)
        self.assertEqual(self.client.get(self.вход).status_code, 404)
        self.assertEqual(self.client.post(self.вход, {"password": ПАРОЛЬ}).status_code, 404)

    def test_без_пароля_админка_закрыта_даже_сотруднику(self):
        self.client.force_login(self.сотрудник)
        self.assertContains(self.client.get(reverse("shop:account_profile")), self.вход)
        ответ = self.client.get(reverse("admin:main_order_changelist"))
        self.assertEqual(ответ.status_code, 302)
        # Форма входа админки отправляет сотрудника на страницу с паролем
        ответ = self.client.get(ответ["Location"])
        self.assertTrue(ответ["Location"].startswith(self.вход))

    def test_неверный_пароль_не_пускает_верный_пускает(self):
        self.client.force_login(self.сотрудник)
        ответ = self.client.post(self.вход, {"password": "неверный-пароль"})
        self.assertContains(ответ, "Неверный пароль")
        self.assertEqual(self.client.get(reverse("admin:index")).status_code, 302)
        ответ = self.client.post(self.вход, {"password": ПАРОЛЬ})
        # Верный пароль ведёт ко второму шагу — коду из приложения
        self.assertTrue(ответ["Location"].startswith(reverse("shop:admin_code")))
        self.assertEqual(self.client.get(reverse("admin:index")).status_code, 302)
        ответ = ввести_код(self.client, self.сотрудник)
        self.assertRedirects(ответ, reverse("admin:index"), fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse("admin:main_order_changelist")).status_code, 200)

    def test_переход_после_пароля_только_внутри_админки(self):
        self.client.force_login(self.сотрудник)
        ответ = self.client.post(self.вход + "?next=https://evil.example/", {"password": ПАРОЛЬ})
        self.assertNotIn("evil.example", ответ["Location"])
        ответ = ввести_код(self.client, self.сотрудник, ответ["Location"])
        self.assertRedirects(ответ, reverse("admin:index"), fetch_redirect_response=False)

    def test_перебор_пароля_блокируется(self):
        self.client.force_login(self.сотрудник)
        for _ in range(LOGIN_LIMIT_IP):
            self.client.post(self.вход, {"password": "неверный-пароль"})
        self.assertEqual(self.client.post(self.вход, {"password": ПАРОЛЬ}).status_code, 429)

    def test_после_получаса_без_действий_пароль_снова(self):
        from .admin_site import ADMIN_CONFIRMED, ADMIN_IDLE

        self.client.force_login(self.сотрудник)
        self.client.post(self.вход, {"password": ПАРОЛЬ})
        ввести_код(self.client, self.сотрудник)
        session = self.client.session
        session[ADMIN_CONFIRMED] -= ADMIN_IDLE + 1
        session.save()
        self.assertEqual(self.client.get(reverse("admin:index")).status_code, 302)


@override_settings(**НАСТРОЙКИ)
class ЛичныеСтраницыНеХранятсяТест(TestCase):
    """Кабинет, вход и оформление заказа браузер не кладёт в кеш: после
    выхода кнопка «Назад» не покажет чужие заказы и адреса."""

    def setUp(self):
        cache.clear()
        self.анна = User.objects.create_user("anna@example.ru", email="anna@example.ru",
                                             password="Ласточка-на-проводе-2026")

    def запрет(self, client, name, *args):
        return client.get(reverse(name, args=args)).get("Cache-Control", "")

    def test_вход_регистрация_и_оформление_у_гостя(self):
        for name in ("shop:login", "shop:register", "shop:password_reset", "shop:checkout"):
            with self.subTest(страница=name):
                self.assertIn("no-store", self.запрет(self.client, name))

    def test_кабинет_и_форма_связи_у_покупателя(self):
        self.client.force_login(self.анна)
        for name in ("shop:account", "shop:account_orders", "shop:account_addresses",
                     "shop:account_returns", "shop:account_profile", "shop:contacts"):
            with self.subTest(страница=name):
                self.assertIn("no-store", self.запрет(self.client, name))

    def test_витрина_остаётся_с_быстрым_возвратом_назад(self):
        # Запрет на всё подряд отключил бы мгновенный «Назад» на витрине
        for client in (self.client, self.вошедший()):
            for name in ("shop:home", "shop:catalog", "shop:delivery", "shop:cart"):
                with self.subTest(страница=name):
                    self.assertNotIn("no-store", self.запрет(client, name))
        # «Напишите нам» у гостя — обычная страница без личных данных
        self.assertNotIn("no-store", self.запрет(self.client, "shop:contacts"))

    def вошедший(self):
        client = self.client_class()
        client.force_login(self.анна)
        return client
