# -*- coding: utf-8 -*-
"""
Права заказчика на баллы и возвраты.

Группа «Менеджер каталога»:
- видит движения баллов и может добавить начисление вручную (например,
  извинение за задержку). Менять и удалять записи нельзя: история баллов —
  это то, чем объясняют покупателю его остаток;
- видит заявки на возврат и меняет их статус. Создавать заявки в админке
  нельзя: их оформляет покупатель на сайте.
"""

from django.db import migrations

ГРУППА = "Менеджер каталога"
ПРАВА = ("view_bonusentry", "add_bonusentry",
         "view_returnrequest", "change_returnrequest", "view_returnitem")


def права(apps):
    return apps.get_model("auth", "Permission").objects.filter(
        content_type__app_label="main", codename__in=ПРАВА)


def завести(apps, schema_editor):
    # Права Django заводит после всех миграций, а группе они нужны сейчас.
    from django.contrib.auth.management import create_permissions

    for app_config in apps.get_app_configs():
        app_config.models_module = True
        create_permissions(app_config, apps=apps, verbosity=0)
        app_config.models_module = None

    group, _ = apps.get_model("auth", "Group").objects.get_or_create(name=ГРУППА)
    group.permissions.add(*права(apps))


def убрать(apps, schema_editor):
    group = apps.get_model("auth", "Group").objects.filter(name=ГРУППА).first()
    if group:
        group.permissions.remove(*права(apps))


class Migration(migrations.Migration):

    dependencies = [
        ("main", "0013_bonus_and_returns"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [
        migrations.RunPython(завести, убрать),
    ]
