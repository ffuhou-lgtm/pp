# -*- coding: utf-8 -*-
"""
Права заказчика на заказы.

Группа «Менеджер каталога» видит заказы и их состав, меняет статус и
отмечает оплату. Создавать заказы в админке и удалять их не может: заказ
рождается на сайте вместе со списанием остатков, а удалённый заказ — это
пропавший бухгалтерский документ.
"""

from django.db import migrations

ГРУППА = "Менеджер каталога"
ПРАВА = ("view_order", "change_order", "view_orderitem")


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
        ("main", "0011_orders"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [
        migrations.RunPython(завести, убрать),
    ]
