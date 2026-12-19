# -*- coding: utf-8 -*-
"""
Запуск фоновых задач по расписанию (main/tasks.py).

    sudo -u gd venv/bin/python manage.py run_tasks daily
    sudo -u gd venv/bin/python manage.py run_tasks often

На сервере запускает systemd: deploy/gd-tasks-daily.timer и
deploy/gd-tasks-often.timer. Руками — чтобы проверить задачу сразу.
"""

from django.core.management.base import BaseCommand, CommandError

from main import tasks


class Command(BaseCommand):
    help = "Выполняет фоновые задачи расписания: often (каждые 5 минут) или daily (ночью)"

    def add_arguments(self, parser):
        parser.add_argument("schedule", choices=tasks.SCHEDULES)

    def handle(self, *args, schedule, **options):
        names = [func.__name__ for func in tasks.registered(schedule)]
        if not names:
            self.stdout.write("В расписании «%s» задач пока нет." % schedule)
            return
        failed = tasks.run(schedule)
        if failed:
            raise CommandError("Упало задач: %d из %d — подробности в logs/app.log"
                               % (failed, len(names)))
        self.stdout.write(self.style.SUCCESS("Выполнено задач: %d (%s)" % (len(names),
                                                                           ", ".join(names))))
