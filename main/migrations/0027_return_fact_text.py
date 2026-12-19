# -*- coding: utf-8 -*-
"""
Текст «Факт 2» на главной противоречил оферте: «Забираем сами, деньги
возвращаем на карту». По оферте (п. 7.9, 7.11, 7.12) вещь покупатель
отправляет сам, а деньги возвращаются тем же путём, каким платили, в течение
10 рабочих дней. Меняем текст, только если его не правили в панели.
"""

from django.db import migrations

СТАРЫЙ = "Столько есть на возврат, если размер не подошёл. Забираем сами, деньги возвращаем на карту."
НОВЫЙ = ("Столько есть на возврат, если размер не подошёл. Вещь отправляете сами, деньги вернём "
         "в течение 10 рабочих дней.")


def вперёд(apps, schema_editor):
    SiteText = apps.get_model("main", "SiteText")
    SiteText.objects.filter(key="home_fact2_text", text=СТАРЫЙ).update(text=НОВЫЙ)


def назад(apps, schema_editor):
    SiteText = apps.get_model("main", "SiteText")
    SiteText.objects.filter(key="home_fact2_text", text=НОВЫЙ).update(text=СТАРЫЙ)


class Migration(migrations.Migration):

    dependencies = [
        ('main', '0026_refunds_and_delivery_proof'),
    ]

    operations = [
        migrations.RunPython(вперёд, назад),
    ]
