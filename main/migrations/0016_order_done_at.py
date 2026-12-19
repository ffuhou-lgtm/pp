# -*- coding: utf-8 -*-
"""
Order.done_at — когда заказ отмечен выполненным. От этого дня считается
срок возврата (раньше считался от оформления).

Уже выполненным заказам ставим дату последнего изменения — ближе к дню
получения у нас ничего нет.
"""

from django.db import migrations, models
from django.db.models import F


def заполнить(apps, schema_editor):
    Order = apps.get_model("main", "Order")
    Order.objects.filter(status="done", done_at__isnull=True).update(done_at=F("updated_at"))


class Migration(migrations.Migration):

    dependencies = [
        ("main", "0015_security_fixes"),
    ]

    operations = [
        migrations.AddField(
            model_name="order",
            name="done_at",
            field=models.DateTimeField(blank=True, editable=False, null=True,
                                       verbose_name="выполнен"),
        ),
        migrations.RunPython(заполнить, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="shopsettings",
            name="return_days",
            field=models.PositiveSmallIntegerField(
                default=14, verbose_name="срок возврата, дней",
                help_text="Сколько дней после получения заказа вещь можно вернуть. Отсчёт — "
                          "с того дня, когда заказ отмечен выполненным."),
        ),
    ]
