# -*- coding: utf-8 -*-
"""
Стартовые способы доставки и права заказчика на них.

Цены и сроки взяты со старого сайта. Заказчик меняет их в админке, в разделе
«Доставка: цены и сроки». Данные записаны прямо здесь, а не взяты из
моделей, по той же причине, что в 0003: миграция должна давать тот же
результат и через год.

Группа «Менеджер каталога» может смотреть, добавлять и менять способы
доставки. Удалять не может: ненужный способ выключают.
"""

from django.db import migrations

СПОСОБЫ = (
    ("Самовывоз", "pickup", 0, "Из магазина в Москве, забрать завтра после 12:00", 10),
    ("Курьер по Москве", "address", 350, "Завтра, интервал выберете в СМС", 20),
    ("Доставка по России", "address", 200, "2–7 дней, отправим трек-номер", 30),
)

ГРУППА = "Менеджер каталога"
ПРАВА = ("view_deliverymethod", "add_deliverymethod", "change_deliverymethod")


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

    DeliveryMethod = apps.get_model("main", "DeliveryMethod")
    for name, kind, price, note, position in СПОСОБЫ:
        DeliveryMethod.objects.get_or_create(
            name=name, defaults={"kind": kind, "price": price, "note": note, "position": position})

    group, _ = apps.get_model("auth", "Group").objects.get_or_create(name=ГРУППА)
    group.permissions.add(*права(apps))


def убрать(apps, schema_editor):
    # Способы доставки при откате не трогаем: заказчик мог их уже поменять.
    group = apps.get_model("auth", "Group").objects.filter(name=ГРУППА).first()
    if group:
        group.permissions.remove(*права(apps))


class Migration(migrations.Migration):

    dependencies = [
        ("main", "0005_delivery_and_settings"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [
        migrations.RunPython(завести, убрать),
    ]
