# -*- coding: utf-8 -*-
"""
manage.py security_report [--days 7] [--output ФАЙЛ] — сводка событий безопасности.

Читает logs/security.log и его ротации (security.log.1 … .5), куда пишутся
неудачные входы в панель, блокировки, неверные коды входа по коду, отказы
CSRF и превышения пределов частых запросов формы (main/security_log.py).

Показывает, сколько событий каждого вида было за период, с каких адресов
и по каким логинам. Пароли и коды в журнал не попадают.

    python manage.py security_report
    python manage.py security_report --days 30 --output logs/backup/security-2026-12-23.txt
"""

import re
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from main.security_log import СОБЫТИЯ

# 2026-12-23 16:30:00,123 WARNING main.security LOGIN_FAILED адрес=...
СТРОКА = re.compile(
    r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d+ \w+ main\.security (\w+)(.*)$")
ПАРА = re.compile(r"(\w+)=([^\s]+)")


class Command(BaseCommand):
    help = "Сводка событий безопасности из logs/security.log за период"

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=7,
                            help="за сколько последних дней считать (по умолчанию 7)")
        parser.add_argument("--output", default="",
                            help="записать сводку в файл (кроме вывода на экран)")

    def handle(self, days, output, **options):
        if days < 1:
            raise CommandError("--days должно быть положительным числом")
        # Журнал пишется системным локальным временем (formatter asctime)
        now = datetime.now()
        начало = now - timedelta(days=days)

        файлы = self._файлы()
        события = []
        for файл in файлы:
            for строка in self._прочитать(файл):
                найдено = СТРОКА.match(строка)
                if not найдено:
                    continue
                try:
                    момент = datetime.strptime(найдено.group(1), "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    continue
                if момент < начало:
                    continue
                код = найдено.group(2)
                детали = dict(ПАРА.findall(найдено.group(3)))
                события.append((момент, код, детали))

        строки = self._сводка(события, days, начало, now, файлы)
        for строка in строки:
            self.stdout.write(строка)
        if output:
            путь = Path(output)
            if not путь.is_absolute():
                путь = Path(settings.BASE_DIR) / путь
            путь.parent.mkdir(parents=True, exist_ok=True)
            путь.write_text("\n".join(строки) + "\n", encoding="utf-8")
            self.stdout.write("Сводка записана: %s" % путь)
        self.stdout.write("Всего событий за период: %d" % len(события))

    def _файлы(self):
        папка = Path(settings.LOG_DIR)
        основной = папка / "security.log"
        файлы = [основной] if основной.exists() else []
        for номер in range(1, 6):
            ротация = папка / ("security.log.%d" % номер)
            if ротация.exists():
                файлы.append(ротация)
        return файлы

    def _прочитать(self, файл):
        try:
            return файл.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return []

    def _сводка(self, события, days, начало, now, файлы):
        строки = [
            "Сводка событий безопасности GOLDENTOMORROW",
            "Период: с %s по %s (%d дн.)" % (начало.strftime("%d.%m.%Y %H:%M"),
                                            now.strftime("%d.%m.%Y %H:%M"), days),
            "Журналы: " + (", ".join(ф.name for ф in файлы) if файлы else "файлов нет"),
            "",
        ]
        if not события:
            строки.append("Событий за период нет.")
            return строки

        по_кодам = Counter(код for _, код, _ in события)
        строки.append("По видам событий:")
        for код, количество in по_кодам.most_common():
            строки.append("  %-14s %4d  %s" % (код, количество, СОБЫТИЯ.get(код, "—")))
        строки.append("")

        адреса = Counter(детали["адрес"] for _, _, детали in события if детали.get("адрес"))
        if адреса:
            строки.append("Адреса, с которых чаще всего приходят события:")
            for адрес, количество in адреса.most_common(5):
                строки.append("  %-20s %4d" % (адрес, количество))
            строки.append("")

        логины = Counter(детали["логин"] for _, код, детали in события
                         if детали.get("логин") and код in ("LOGIN_FAILED", "LOGIN_BLOCKED"))
        if логины:
            строки.append("Логины с неудачными попытками входа:")
            for логин, количество in логины.most_common(5):
                строки.append("  %-20s %4d" % (логин, количество))
            строки.append("")

        подозрительные = [с for с in события
                          if с[1] in ("LOGIN_BLOCKED", "2FA_BLOCKED", "CSRF_FAILED", "RATE_LIMIT")]
        if подозрительные:
            строки.append("Последние блокировки и отказы:")
            for момент, код, детали in sorted(подозрительные, key=lambda с: с[0])[-10:]:
                детали_текст = " ".join("%s=%s" % (k, v) for k, v in детали.items())
                строки.append("  %s %-12s %s" % (момент.strftime("%d.%m.%Y %H:%M"), код,
                                                 детали_текст))
            строки.append("")
        return строки
