# -*- coding: utf-8 -*-
"""manage.py send_report — отправка еженедельной сводки безопасности.

Саму сводку собирает deploy/security-report.sh на сервере (журналы SSH,
nginx, fail2ban); здесь проверяется только письмо.
"""

import os
import tempfile

from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings

СВОДКА = ("Сводка безопасности GOLDENTOMORROW, 10.10 — 17.10.2026: тревожного нет\n\n"
          "1. ВХОД НА СЕРВЕР ПО SSH\n\nПопыток подобрать вход: 3579, с 41 адресов.\n")


class ОтправкаСводкиТест(SimpleTestCase):

    def setUp(self):
        fd, self.путь = tempfile.mkstemp(suffix=".txt")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(СВОДКА)
        self.addCleanup(os.remove, self.путь)

    @override_settings(SECURITY_REPORT_TO=["dev@example.ru"])
    def test_письмо_уходит_на_адрес_из_настроек(self):
        call_command("send_report", self.путь, stdout=open(os.devnull, "w"))
        self.assertEqual(len(mail.outbox), 1)
        письмо = mail.outbox[0]
        self.assertEqual(письмо.to, ["dev@example.ru"])
        # Тема — первая строка сводки, текст — сводка целиком
        self.assertEqual(письмо.subject, СВОДКА.splitlines()[0])
        self.assertEqual(письмо.body, СВОДКА)

    @override_settings(SECURITY_REPORT_TO=["dev@example.ru", "shop@example.ru"])
    def test_своя_тема_и_несколько_адресов(self):
        call_command("send_report", self.путь, subject="Тема", stdout=open(os.devnull, "w"))
        self.assertEqual(mail.outbox[0].subject, "Тема")
        self.assertEqual(mail.outbox[0].to, ["dev@example.ru", "shop@example.ru"])

    @override_settings(SECURITY_REPORT_TO=[])
    def test_без_адреса_не_отправляет(self):
        call_command("send_report", self.путь, stdout=open(os.devnull, "w"))
        self.assertEqual(mail.outbox, [])

    @override_settings(SECURITY_REPORT_TO=["dev@example.ru"])
    def test_нет_файла_или_пустой(self):
        with self.assertRaises(CommandError):
            call_command("send_report", self.путь + ".нет")
        with open(self.путь, "w", encoding="utf-8"):
            pass
        with self.assertRaises(CommandError):
            call_command("send_report", self.путь)
        self.assertEqual(mail.outbox, [])
