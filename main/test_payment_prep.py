# -*- coding: utf-8 -*-
"""
Подготовка к онлайн-оплате: отметка «оплачен» одним запросом и номер заказа
в том виде, в каком его ждёт банк.
"""

from django.test import TestCase

from .models import Order


def заказ():
    return Order.objects.create(first_name="Анна", phone="+7 926 712 12 76",
                                delivery_name="Курьер по Москве", total=5400)


class ОтметкаОплатыТест(TestCase):

    def test_два_одновременных_сигнала_отмечают_один_раз(self):
        # Уведомление банка и возврат покупателя на сайт прочитали заказ
        # одновременно, оба видят «ожидает оплаты»
        order = заказ()
        уведомление = Order.objects.get(pk=order.pk)
        возврат_на_сайт = Order.objects.get(pk=order.pk)

        self.assertTrue(уведомление.mark_paid("ticket-1"))
        self.assertFalse(возврат_на_сайт.mark_paid("ticket-2"))

        # Второй не затёр первого и видит то, что в базе
        self.assertEqual(возврат_на_сайт.payment_status, Order.PaymentStatus.PAID)
        self.assertEqual(возврат_на_сайт.payment_reference, "ticket-1")
        order.refresh_from_db()
        self.assertEqual((order.payment_status, order.payment_reference),
                         (Order.PaymentStatus.PAID, "ticket-1"))
        self.assertIsNotNone(order.paid_at)

    def test_отметка_меняет_объект_в_памяти(self):
        order = заказ()
        self.assertTrue(order.mark_paid())
        self.assertEqual(order.payment_status, Order.PaymentStatus.PAID)
        self.assertIsNotNone(order.paid_at)
        self.assertEqual(order.payment_reference, "")


class НомерДляБанкаТест(TestCase):

    def test_только_цифры(self):
        order = заказ()
        self.assertRegex(order.number, r"^\d{6}-\d{3}$")
        self.assertEqual(order.bank_number, order.number.replace("-", ""))
        self.assertTrue(order.bank_number.isdigit())
