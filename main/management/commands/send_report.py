# -*- coding: utf-8 -*-
"""
manage.py send_report ФАЙЛ [--subject ТЕМА] — сводку из файла письмом.

Сводку о попытках взлома собирает deploy/security-report.sh: ему нужны
журналы SSH, nginx и fail2ban, а они открыты только root. Письмо же
уходит отсюда, через ту же почту, что и письма покупателям, — скрипту не
нужно знать пароль ящика.

Адреса — SECURITY_REPORT_TO в .env. Пусто — письмо не отправляется,
сводка остаётся в файле.
"""

from django.conf import settings
from django.core.mail import EmailMessage
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Отправляет сводку безопасности из файла на адреса SECURITY_REPORT_TO"

    def add_arguments(self, parser):
        parser.add_argument("path", help="файл со сводкой")
        parser.add_argument("--subject", default="", help="тема письма; пусто — первая строка файла")

    def handle(self, path, subject, **options):
        to = settings.SECURITY_REPORT_TO
        if not to:
            self.stdout.write("SECURITY_REPORT_TO в .env пуст — письмо не отправлено.")
            return
        try:
            with open(path, encoding="utf-8") as f:
                body = f.read()
        except OSError as error:
            raise CommandError("Не прочитать сводку %s: %s" % (path, error))
        if not body.strip():
            raise CommandError("Сводка %s пустая — письмо не отправлено." % path)

        subject = subject.strip() or body.strip().splitlines()[0]
        # Ошибка почты должна быть видна: таймер тогда числится сбойным
        EmailMessage(subject, body, to=to).send(fail_silently=False)
        self.stdout.write("Сводка отправлена: %s" % ", ".join(to))
