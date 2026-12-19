# -*- coding: utf-8 -*-
"""
Письмо разработчику об ошибке на сайте (main/error_mail.py): приходит сразу,
не содержит данных покупателя и не засыпает ящик одной и той же ошибкой.
"""

import logging

from django.core import mail
from django.core.cache import cache
from django.test import RequestFactory, TestCase, override_settings

from . import error_mail
from .tests import НАСТРОЙКИ


def сломать(где="первое"):
    try:
        if где == "первое":
            raise ValueError("остаток не может быть меньше нуля")
        raise KeyError("нет такого размера")
    except Exception:
        logging.getLogger("main.orders").exception("заказ не записан")


@override_settings(**НАСТРОЙКИ, ERROR_REPORT_TO=["dev@example.ru"])
class ПисьмоОбОшибкеТест(TestCase):

    def setUp(self):
        cache.clear()
        error_mail._sent_here.clear()
        error_mail._hour_here[:] = [0.0, 0]

    def test_ошибка_приходит_письмом_с_местом_и_типом(self):
        сломать()
        self.assertEqual(len(mail.outbox), 1)
        письмо = mail.outbox[0]
        self.assertEqual(письмо.to, ["dev@example.ru"])
        self.assertIn("ValueError", письмо.subject)
        self.assertIn("остаток не может быть меньше нуля", письмо.body)
        self.assertIn("main/test_error_mail.py", письмо.body)       # где сломалось
        self.assertIn("заказ не записан", письмо.body)

    def test_в_письме_нет_данных_покупателя(self):
        запрос = RequestFactory().post("/checkout/", {
            "first_name": "Анна", "phone": "+7 926 712 12 76", "address": "Тверская, 1"})
        try:
            raise RuntimeError("сбой при оформлении")
        except RuntimeError:
            logging.getLogger("django.request").error(
                "Internal Server Error: %s", запрос.path, exc_info=True,
                extra={"status_code": 500, "request": запрос})
        self.assertEqual(len(mail.outbox), 1)
        тело = mail.outbox[0].body
        self.assertIn("Страница: POST /checkout/", тело)
        for личное in ("Анна", "712 12 76", "Тверская", "csrftoken", "sessionid"):
            self.assertNotIn(личное, тело)

    def test_одна_ошибка_одно_письмо_в_полчаса(self):
        for _ in range(5):
            сломать()
        self.assertEqual(len(mail.outbox), 1)
        сломать("второе")                     # другая ошибка — своё письмо
        self.assertEqual(len(mail.outbox), 2)

    def test_не_больше_20_писем_в_час(self):
        # Тридцать разных ошибок подряд — как бывает, когда упала база
        логгер = logging.getLogger("main.tasks")
        for n in range(error_mail.PER_HOUR + 10):
            логгер.error("задача номер %d упала" % n)
        self.assertEqual(len(mail.outbox), error_mail.PER_HOUR)

    def test_предупреждения_и_404_писем_не_вызывают(self):
        logging.getLogger("django.request").warning("Not Found: /нет/")
        logging.getLogger("main.orders").info("заказ записан")
        self.assertEqual(mail.outbox, [])

    @override_settings(ERROR_REPORT_TO=[])
    def test_без_адреса_только_журнал(self):
        сломать()
        self.assertEqual(mail.outbox, [])
