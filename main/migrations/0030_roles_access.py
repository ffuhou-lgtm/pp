# -*- coding: utf-8 -*-
"""
Роли сотрудников для практики ПМ.02: «Менеджер заказов» и «Служба поддержки».

Группа «Менеджер каталога» заведена раньше (миграции 0009–0022) и не меняется.

- «Менеджер заказов» видит и обрабатывает заказы и возвраты, смотрит товары
  и фотографии (чтобы понимать состав заказа), но не меняет каталог,
  настройки магазина и не удаляет заказы и возвраты.
- «Служба поддержки» работает с обращениями и базой знаний, видит заказы и
  возвраты покупателя (только просмотр), чтобы ответить по существу.
  Сотрудников, настройки магазина и каталог не трогает.

Принцип минимальных привилегий: у каждой роли только те права, которые
нужны для её задач. Полный доступ — только у суперпользователя
(администратора).
"""

from django.db import migrations

РОЛИ = {
    "Менеджер заказов": (
        "view_order", "change_order", "view_orderitem",
        "view_returnrequest", "change_returnrequest",
        "view_returnitem", "change_returnitem",
        "view_refund", "view_paymentattempt",
        "view_product", "view_productphoto",
    ),
    "Служба поддержки": (
        "view_supportticket", "add_supportticket", "change_supportticket",
        "view_knowledgearticle", "add_knowledgearticle", "change_knowledgearticle",
        "view_order", "view_orderitem",
        "view_returnrequest", "view_returnitem",
    ),
}


def права(apps, codenames):
    return apps.get_model("auth", "Permission").objects.filter(
        content_type__app_label="main", codename__in=codenames)


def завести(apps, schema_editor):
    from django.contrib.auth.management import create_permissions

    Group = apps.get_model("auth", "Group")
    for название, codenames in РОЛИ.items():
        # Права на новые модели могли ещё не создаться — создаём их до выдачи
        for app_config in apps.get_app_configs():
            app_config.models_module = True
            create_permissions(app_config, apps=apps, verbosity=0)
            app_config.models_module = None
        group, _ = Group.objects.get_or_create(name=название)
        group.permissions.add(*права(apps, codenames))


def убрать(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    for название in РОЛИ:
        group = Group.objects.filter(name=название).first()
        if group:
            group.delete()


class Migration(migrations.Migration):

    dependencies = [
        ("main", "0029_support"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [
        migrations.RunPython(завести, убрать),
    ]
