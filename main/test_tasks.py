# -*- coding: utf-8 -*-
"""
Фоновые задачи (main/tasks.py и manage.py run_tasks): задачи выполняются,
упавшая не мешает остальным и не проходит незаметно.
"""

import io
from datetime import timedelta
from unittest import mock

from django.contrib.sessions.backends.db import SessionStore
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.utils import timezone

from . import tasks


class ФоновыеЗадачиТест(TestCase):

    def test_ночью_удаляются_истёкшие_сессии(self):
        живая = SessionStore()
        живая["корзина"] = [1]
        живая.create()
        старая = SessionStore()
        старая.create()
        Session.objects.filter(session_key=старая.session_key).update(
            expire_date=timezone.now() - timedelta(days=1))

        вывод = io.StringIO()
        call_command("run_tasks", "daily", stdout=вывод)
        self.assertIn("Выполнено задач", вывод.getvalue())
        self.assertTrue(Session.objects.filter(session_key=живая.session_key).exists())
        self.assertFalse(Session.objects.filter(session_key=старая.session_key).exists())

    def test_упавшая_задача_не_мешает_остальным(self):
        выполнено = []

        def упасть():
            raise RuntimeError("банк не ответил")

        def поработать():
            выполнено.append(True)
            return "сделано"

        with mock.patch.dict(tasks._TASKS, {"often": [упасть, поработать]}):
            with self.assertLogs("main.tasks", level="ERROR") as журнал:
                with self.assertRaises(CommandError):
                    call_command("run_tasks", "often", stdout=io.StringIO())
        self.assertEqual(выполнено, [True])
        self.assertIn("упала", журнал.output[0])

    def test_пустое_расписание(self):
        with mock.patch.dict(tasks._TASKS, {"often": []}):
            вывод = io.StringIO()
            call_command("run_tasks", "often", stdout=вывод)
        self.assertIn("задач пока нет", вывод.getvalue())

    def test_неизвестное_расписание(self):
        with self.assertRaises(ValueError):
            tasks.task("hourly")
        with self.assertRaises(CommandError):
            call_command("run_tasks", "hourly")
