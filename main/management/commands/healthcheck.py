# -*- coding: utf-8 -*-
"""
manage.py healthcheck — быстрая проверка состояния сайта GOLDENTOMORROW.

Проверяет:
- база данных отвечает, быстрая проверка целостности SQLite;
- была ли за последние сутки успешная резервная копия (logs/backup/backup.log);
- когда последний раз проверялось восстановление (logs/backup/last-restore-check.txt);
- свободное место на дисках сайта и резервных копий;
- режим отладки DEBUG (на сервере должен быть 0; в демо-копии допустимо 1).

Код возврата 0 — критичных проблем нет (замечания WARN допустимы), 1 — есть FAIL.
Команда безопасна: ничего не меняет, только читает.

    python manage.py healthcheck
"""

import re
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import connection

from main.models import Product, SupportTicket

ДАТА_В_СТРОКЕ = re.compile(r"^(\d{4}-\d{2}-\d{2}[ _]\d{2}:\d{2}:\d{2})")
БЭКАП_УСПЕХ = "Бэкап завершён успешно"


class Command(BaseCommand):
    help = "Проверяет базу, резервные копии, проверку восстановления и место на дисках"

    def handle(self, *args, **options):
        # Журналы бэкапа и файлы отметок пишутся системным локальным временем
        now = datetime.now()
        итоги = []   # (уровень, название, текст)

        итоги.append(self._база())
        итоги.append(self._бэкап(now))
        итоги.append(self._восстановление(now))
        итоги.append(self._отладка())
        итоги.extend(self._диски())

        for уровень, название, текст in итоги:
            self.stdout.write("[%-4s] %s: %s" % (уровень, название, текст))

        ошибок = sum(1 for уровень, _, _ in итоги if уровень == "FAIL")
        замечаний = sum(1 for уровень, _, _ in итоги if уровень == "WARN")
        self.stdout.write("")
        if ошибок:
            self.stdout.write("Итог: НУЖНО ВНИМАНИЕ — критичных проблем: %d, замечаний: %d"
                              % (ошибок, замечаний))
            sys.exit(1)
        self.stdout.write("Итог: состояние в норме (замечаний: %d)" % замечаний)

    # --- База ---------------------------------------------------------------------
    def _база(self):
        try:
            with connection.cursor() as курсор:
                курсор.execute("SELECT 1")
                курсор.fetchone()
            движок = connection.vendor
            if движок == "sqlite":
                with connection.cursor() as курсор:
                    курсор.execute("PRAGMA quick_check")
                    проверка = курсор.fetchone()[0]
                if проверка != "ok":
                    return "FAIL", "База данных", "быстрая проверка SQLite: %s" % проверка
            товаров = Product.objects.filter(is_published=True).count()
            открытых = SupportTicket.objects.exclude(
                status__in=(SupportTicket.Status.RESOLVED, SupportTicket.Status.CLOSED)
            ).count()
            return "OK", "База данных", "отвечает (%s); опубликовано товаров: %d, открытых обращений: %d" % (
                движок, товаров, открытых)
        except Exception as ошибка:   # noqa: BLE001 — healthcheck не должен падать от базы
            return "FAIL", "База данных", "нет доступа: %s" % ошибка

    # --- Резервная копия ------------------------------------------------------------
    def _бэкап(self, now):
        папка = Path(settings.LOG_DIR) / "backup"
        журнал = папка / "backup.log"
        if not журнал.exists():
            return "WARN", "Резервная копия", "журнал %s не найден — копии ещё не делались" % журнал
        последняя = None
        try:
            for строка in журнал.read_text(encoding="utf-8", errors="replace").splitlines():
                if БЭКАП_УСПЕХ not in строка:
                    continue
                найдено = ДАТА_В_СТРОКЕ.match(строка)
                if найдено:
                    try:
                        последняя = datetime.strptime(найдено.group(1).replace("_", " "),
                                                      "%Y-%m-%d %H:%M:%S")
                    except ValueError:
                        continue
        except OSError as ошибка:
            return "WARN", "Резервная копия", "журнал не читается: %s" % ошибка
        if последняя is None:
            return "FAIL", "Резервная копия", "в журнале нет успешных копий"
        возраст = now - последняя
        if возраст > timedelta(hours=30):
            return "FAIL", "Резервная копия", "последняя успешная %s — %s назад (больше суток)" % (
                последняя.strftime("%d.%m.%Y %H:%M"), self._срок(возраст))
        return "OK", "Резервная копия", "последняя успешная %s (%s назад)" % (
            последняя.strftime("%d.%m.%Y %H:%M"), self._срок(возраст))

    # --- Проверка восстановления ------------------------------------------------------
    def _восстановление(self, now):
        файл = Path(settings.LOG_DIR) / "backup" / "last-restore-check.txt"
        if not файл.exists():
            return "WARN", "Проверка восстановления", "отметки %s нет — тестовое восстановление не запускалось" % файл
        try:
            первая = файл.read_text(encoding="utf-8", errors="replace").splitlines()[0]
        except (OSError, IndexError):
            return "WARN", "Проверка восстановления", "отметка не читается"
        найдено = ДАТА_В_СТРОКЕ.match(первая)
        if not найдено:
            return "WARN", "Проверка восстановления", "в отметке нет даты"
        try:
            момент = datetime.strptime(найдено.group(1).replace("_", " "), "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return "WARN", "Проверка восстановления", "дата в отметке непонятна"
        возраст = now - момент
        if возраст > timedelta(days=8):
            return "FAIL", "Проверка восстановления", "последняя %s — %s назад (больше недели)" % (
                момент.strftime("%d.%m.%Y %H:%M"), self._срок(возраст))
        return "OK", "Проверка восстановления", "последняя %s (%s назад)" % (
            момент.strftime("%d.%m.%Y %H:%M"), self._срок(возраст))

    # --- Отладка ---------------------------------------------------------------------
    def _отладка(self):
        if getattr(settings, "DEBUG", False):
            return "WARN", "Режим отладки", "DEBUG=1 — нормально для демо-копии, на сервере должен быть 0"
        return "OK", "Режим отладки", "DEBUG=0"

    # --- Диски ------------------------------------------------------------------------
    def _диски(self):
        результат = []
        проверены = set()
        пути = [("диск сайта", Path(settings.BASE_DIR))]
        резервные = Path.home() / "Backups"
        if резервные.exists():
            пути.append(("диск резервных копий", резервные))
        for название, путь in пути:
            try:
                использование = shutil.disk_usage(str(путь))
            except OSError as ошибка:
                результат.append(("WARN", "Место на диске (%s)" % название, "не проверить: %s" % ошибка))
                continue
            свободно_гб = использование.free / (1024 ** 3)
            всего_гб = использование.total / (1024 ** 3)
            буква = путь.drive or ""
            if буква in проверены:
                continue
            проверены.add(буква)
            текст = "свободно %.1f ГБ из %.1f ГБ (%s)" % (
                свободно_гб, всего_гб, str(путь))
            подпись = "Место на диске %s" % (буква.rstrip(":") or название)
            if свободно_гб < 1:
                результат.append(("FAIL", подпись, текст))
            elif свободно_гб < 2:
                результат.append(("WARN", подпись, текст))
            else:
                результат.append(("OK", подпись, текст))
        return результат

    @staticmethod
    def _срок(дельта):
        часов = int(дельта.total_seconds() // 3600)
        if часов < 1:
            return "%d мин" % max(1, int(дельта.total_seconds() // 60))
        if часов < 48:
            return "%d ч" % часов
        return "%d дн" % (часов // 24)
