# -*- coding: utf-8 -*-
"""
Мелочи, которые мешали работать в админке.

- ReturnRequest.stock_returned: полученный возврат сам возвращает вещи на
  склад, ровно один раз.
- Collection.banner: баннер выбирается из списка, а не вписывается путём.
- Группа «Менеджер каталога» может удалять товары. Какие именно — решает
  ProductAdmin.has_delete_permission: только черновики без заказов.
"""

import django.core.validators
from django.db import migrations, models

ГРУППА = "Менеджер каталога"
ПРАВА = ("delete_product",)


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
        ("main", "0016_order_done_at"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [
        migrations.AddField(
            model_name="returnrequest",
            name="stock_returned",
            field=models.BooleanField(default=False, editable=False,
                                      verbose_name="вещи возвращены на склад"),
        ),
        migrations.AlterField(
            model_name="collection",
            name="banner",
            field=models.CharField(
                blank=True, max_length=120, verbose_name="баннер",
                help_text="Картинка наверху страницы коллекции.",
                choices=[("", "Как у каталога — интерьер"),
                         ("banners/banner-interior", "Интерьер"),
                         ("banners/banner-field", "Поле"),
                         ("banners/banner-forest", "Лес"),
                         ("banners/banner-palms", "Пальмы"),
                         ("banners/banner-wheat", "Пшеница")],
                validators=[django.core.validators.RegexValidator(
                    "^[a-z0-9][a-z0-9_-]*(/[a-z0-9][a-z0-9_-]*)*$",
                    "Путь из латинских букв, цифр, «-», «_» и «/» — например banners/banner-field")],
            ),
        ),
        migrations.RunPython(завести, убрать),
    ]
