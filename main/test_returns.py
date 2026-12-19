# -*- coding: utf-8 -*-
"""
Возвраты: заявка из заказа, сроки, чужие заказы и разбор в админке.

    python manage.py test main
"""

from datetime import timedelta

from django.contrib.auth.models import Group, User
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import Order, OrderItem, ReturnRequest, ShopSettings
from .tests import НАСТРОЙКИ, в_админку

РЕКВИЗИТЫ = "СБП: +7 926 712 12 76, Т-Банк"

ПАРОЛЬ = "Ласточка-на-проводе-2026"


def заказ(user, status=Order.Status.DONE, quantity=2):
    order = Order.objects.create(user=user, first_name="Анна", phone="+7 926 712 12 76",
                                 email="anna@example.ru", delivery_name="Курьер по Москве",
                                 status=status, total=2000)
    OrderItem.objects.create(order=order, product_name="Платье изо льна", size="M",
                             price=1000, quantity=quantity)
    return order


@override_settings(**НАСТРОЙКИ)
class ВозвратыТест(TestCase):

    def setUp(self):
        cache.clear()
        настройки = ShopSettings.get()
        настройки.orders_email = "shop@example.ru"
        настройки.save()
        self.анна = User.objects.create_user("anna@example.ru", email="anna@example.ru",
                                             password=ПАРОЛЬ)
        self.client.force_login(self.анна)
        self.заказ = заказ(self.анна)
        self.позиция = self.заказ.items.get()

    def подать(self, quantity=1, reason="Не подошёл размер"):
        return self.client.post(reverse("shop:account_return_new", args=[self.заказ.pk]),
                                {"item-%d" % self.позиция.pk: quantity, "reason": reason,
                                 "refund_details": РЕКВИЗИТЫ})

    def test_заявка_создаётся_и_уходит_письмом(self):
        self.assertContains(self.client.get(reverse("shop:account_returns")), self.заказ.number)
        with self.captureOnCommitCallbacks(execute=True):
            ответ = self.подать()
        self.assertRedirects(ответ, reverse("shop:account_returns"))
        заявка = ReturnRequest.objects.get()
        self.assertEqual((заявка.user, заявка.order, заявка.status),
                         (self.анна, self.заказ, ReturnRequest.Status.NEW))
        self.assertEqual(заявка.items.get().quantity, 1)
        self.assertEqual(заявка.amount, 1000)
        self.assertEqual(mail.outbox[0].to, ["shop@example.ru"])
        self.assertIn("Платье изо льна", mail.outbox[0].body)

    def test_больше_купленного_не_вернуть(self):
        self.подать(quantity=5)
        self.assertEqual(ReturnRequest.objects.get().items.get().quantity, 2)
        # Всё вернули — заказ больше не предлагается
        self.assertNotContains(self.client.get(reverse("shop:account_returns")),
                               reverse("shop:account_return_new", args=[self.заказ.pk]))

    def test_без_отметок_заявки_нет(self):
        self.подать(quantity=0)
        self.assertFalse(ReturnRequest.objects.exists())

    def test_срок_считается_с_получения(self):
        # Заказ оформлен давно, но получен вчера — вернуть ещё можно
        Order.objects.filter(pk=self.заказ.pk).update(
            created_at=timezone.now() - timedelta(days=30),
            done_at=timezone.now() - timedelta(days=1))
        self.подать()
        self.assertTrue(ReturnRequest.objects.exists())

    def test_срок_возврата_вышел(self):
        Order.objects.filter(pk=self.заказ.pk).update(
            done_at=timezone.now() - timedelta(days=30))
        ответ = self.подать()
        self.assertRedirects(ответ, reverse("shop:account_returns"))
        self.assertFalse(ReturnRequest.objects.exists())

    def test_неотправленный_заказ_вернуть_нельзя(self):
        Order.objects.filter(pk=self.заказ.pk).update(status=Order.Status.NEW)
        self.подать()
        self.assertFalse(ReturnRequest.objects.exists())

    def test_чужой_заказ_не_найдётся(self):
        чужой = заказ(User.objects.create_user("boris@example.ru", password=ПАРОЛЬ))
        ответ = self.client.get(reverse("shop:account_return_new", args=[чужой.pk]))
        self.assertEqual(ответ.status_code, 404)

    def test_заказчик_разбирает_заявку_в_админке(self):
        self.подать()
        заявка = ReturnRequest.objects.get()
        менеджер = User.objects.create_user("manager", password=ПАРОЛЬ, is_staff=True)
        менеджер.groups.add(Group.objects.get(name="Менеджер каталога"))
        в_админку(self.client, менеджер)
        self.assertEqual(self.client.get(reverse("admin:main_returnrequest_changelist")).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:main_returnrequest_change", args=[заявка.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:main_returnrequest_add")).status_code, 403)
