# -*- coding: utf-8 -*-
"""
Проверочный заказ для банка.

    sudo -u gd venv/bin/python manage.py payment_test_order
    sudo -u gd venv/bin/python manage.py payment_test_order --go

Заводит заказ на 10 ₽ без товаров со склада и печатает ссылку на страницу
оплаты: её отправляют банку, он проверяет по ней кнопки и тексты. Покупатели
онлайн-оплату в это время не видят — страница работает и при ONLINE_PAYMENT=0.

--go сразу регистрирует оплату картой в банке и печатает адрес его страницы:
это самотест из письма банка, успех — открылась форма ввода карты. Адрес с
ticket одноразовый: банк откроет его один раз. Банку поэтому отправляем ссылку
на страницу оплаты сайта: кнопка на ней каждый раз получает новый ticket.

Заказ потом можно удалить в панели.
"""

from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.urls import reverse

from main import mail, payments
from main.avangard import BankError
from main.models import Order, OrderItem, PaymentAttempt


class Command(BaseCommand):
    help = "Заводит проверочный заказ для банка и печатает ссылку на страницу оплаты"

    def add_arguments(self, parser):
        parser.add_argument("--amount", type=Decimal, default=Decimal("10"),
                            help="сумма в рублях, по умолчанию 10")
        parser.add_argument("--go", action="store_true",
                            help="сразу зарегистрировать оплату картой в банке")

    def handle(self, *args, amount, go, **options):
        if not payments.configured():
            raise CommandError("В .env нет доступов банка: bash deploy/set-payment.sh")
        order = Order.objects.create(first_name="Проверка банка", phone="+70000000000",
                                     delivery_name="Без доставки", total=amount,
                                     email="", payment=Order.Payment.ONLINE,
                                     comment="Проверочный заказ для банка")
        OrderItem.objects.create(order=order, product_name="Проверочная позиция",
                                 price=amount, quantity=1)
        сайт = mail.site_url()
        self.stdout.write("Заказ %s на %s ₽" % (order.number, amount))
        self.stdout.write("Страница оплаты: %s%s" % (сайт, reverse("shop:pay",
                                                                   args=[order.public_id])))
        if go:
            try:
                адрес = payments.start(order, PaymentAttempt.Method.CARD, back_url=сайт + reverse(
                    "shop:pay_return", args=[order.public_id]))
            except BankError as error:
                raise CommandError("Банк ответил ошибкой: %s" % error)
            self.stdout.write(self.style.SUCCESS("Банк принял заказ. Страница банка: %s" % адрес))
            self.stdout.write("Ссылка на банк одноразовая: откройте её один раз, скопировав "
                              "целиком. Повторное открытие даёт «Ошибка в процессе оплаты!».")
