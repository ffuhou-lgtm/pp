# -*- coding: utf-8 -*-
"""
Сброс входа по коду для сотрудника, потерявшего телефон.

    sudo -u gd venv/bin/python manage.py reset_2fa ЛОГИН

Нужен, когда в панель не может войти никто из суперпользователей: обычно
ключ сбрасывают в самой панели («Вход по коду» → удалить). При следующем
входе сотрудник отсканирует новый QR-код; о сбросе ему уходит письмо.
"""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from main.models import TwoFactor
from main.two_factor import notify_reset


class Command(BaseCommand):
    help = "Сбрасывает вход по коду для сотрудника: при следующем входе он подключит его заново"

    def add_arguments(self, parser):
        parser.add_argument("username", help="логин сотрудника")

    def handle(self, *args, username, **options):
        user = get_user_model().objects.filter(username=username).first()
        if user is None:
            raise CommandError("Сотрудника с логином «%s» нет" % username)
        deleted, _ = TwoFactor.objects.filter(user=user).delete()
        if not deleted:
            self.stdout.write("У «%s» вход по коду и так не подключён." % username)
            return
        notify_reset(user)
        self.stdout.write(self.style.SUCCESS(
            "Вход по коду для «%s» сброшен. При следующем входе — новый QR-код." % username))
