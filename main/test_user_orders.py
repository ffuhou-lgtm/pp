# -*- coding: utf-8 -*-
"""
Заказы конкретного покупателя в панели: таблица в его карточке и счётчик в
списке пользователей со ссылкой на его заказы.
"""

from django.contrib.auth.models import Permission, User
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import Order
from .test_admin_sync import данные_формы
from .tests import НАСТРОЙКИ, ПАРОЛЬ, в_админку


def заказ(user, **поля):
    return Order.objects.create(user=user, first_name="Анна", phone="+7 926 712 12 76",
                                delivery_name="Курьер по Москве", total=5400, **поля)


@override_settings(**НАСТРОЙКИ)
class ЗаказыПокупателяТест(TestCase):

    def setUp(self):
        в_админку(self.client, User.objects.create_superuser("owner", "o@example.ru", ПАРОЛЬ))
        self.анна = User.objects.create_user("anna@example.ru", email="anna@example.ru",
                                             password=ПАРОЛЬ)
        self.чужой = User.objects.create_user("oleg@example.ru", password=ПАРОЛЬ)
        self.первый = заказ(self.анна, payment_status=Order.PaymentStatus.PAID)
        self.второй = заказ(self.анна, status=Order.Status.SHIPPED)
        self.заказ_олега = заказ(self.чужой)
        self.карточка = reverse("admin:auth_user_change", args=[self.анна.pk])

    def test_в_карточке_его_заказы_со_статусами(self):
        страница = self.client.get(self.карточка)
        self.assertContains(страница, "Заказы покупателя")
        self.assertContains(страница, self.первый.number)
        self.assertContains(страница, self.второй.number)
        self.assertNotContains(страница, self.заказ_олега.number)
        self.assertContains(страница, "Оплачен")
        self.assertContains(страница, "Отправлен")
        self.assertContains(страница, reverse("admin:main_order_change", args=[self.первый.pk]))

    def test_счётчик_и_ссылка_на_заказы_покупателя(self):
        список = self.client.get(reverse("admin:auth_user_changelist"))
        адрес = "%s?user__id__exact=%d" % (reverse("admin:main_order_changelist"), self.анна.pk)
        self.assertContains(список, адрес)
        заказы = self.client.get(адрес)
        self.assertContains(заказы, self.первый.number)
        self.assertNotContains(заказы, self.заказ_олега.number)

    def test_сохранение_карточки_не_меняет_заказы(self):
        данные = данные_формы(self.client.get(self.карточка), first_name="Анна")
        # Дата регистрации в форме — два поля: дата и время
        момент = timezone.localtime(self.анна.date_joined)
        данные.update(date_joined_0=момент.strftime("%d.%m.%Y"),
                      date_joined_1=момент.strftime("%H:%M:%S"))
        ответ = self.client.post(self.карточка, данные)
        self.assertEqual(ответ.status_code, 302)
        self.анна.refresh_from_db()
        self.assertEqual(self.анна.first_name, "Анна")
        self.первый.refresh_from_db()
        self.assertEqual(self.первый.status, Order.Status.NEW)
        self.assertEqual(self.анна.orders.count(), 2)

    def test_без_права_видеть_заказы_таблицы_нет(self):
        сотрудник = User.objects.create_user("worker", password=ПАРОЛЬ, is_staff=True)
        сотрудник.user_permissions.add(*Permission.objects.filter(
            codename__in=("view_user", "change_user")))
        клиент = Client()
        в_админку(клиент, сотрудник)
        страница = клиент.get(self.карточка)
        self.assertEqual(страница.status_code, 200)
        self.assertNotContains(страница, self.первый.number)
