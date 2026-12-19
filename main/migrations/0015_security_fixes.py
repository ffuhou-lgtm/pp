# -*- coding: utf-8 -*-
"""
Исправления после проверки безопасности.

- Order.stock_returned: отмена возвращает вещи на склад ровно один раз.
- ReturnRequest.bonus_settled: баллы за возвращённые вещи снимаются один раз.
- Таблица кеша gd_cache: счётчики попыток входа и лимиты форм переехали из
  файлов в базу (CACHES в gd/settings.py).
"""

from django.core.management import call_command
from django.db import migrations, models


def завести_кеш(apps, schema_editor):
    call_command("createcachetable", database=schema_editor.connection.alias, verbosity=0)


def убрать_кеш(apps, schema_editor):
    schema_editor.execute("DROP TABLE IF EXISTS gd_cache")


class Migration(migrations.Migration):

    dependencies = [
        ("main", "0014_bonus_return_permissions"),
    ]

    operations = [
        migrations.AddField(
            model_name="order",
            name="stock_returned",
            field=models.BooleanField(default=False, editable=False,
                                      verbose_name="вещи возвращены на склад"),
        ),
        migrations.AddField(
            model_name="returnrequest",
            name="bonus_settled",
            field=models.BooleanField(default=False, editable=False,
                                      verbose_name="баллы пересчитаны"),
        ),
        migrations.RunPython(завести_кеш, убрать_кеш),
    ]
