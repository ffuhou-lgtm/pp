# -*- coding: utf-8 -*-
"""
Новые шапки коллекций «Новинки», «Женское» и «Мужское»: Москва вечером.

Раньше у всех трёх стоял общий баннер с девушкой в интерьере — в том числе
у мужской коллекции. Назначаем новые, только если заказчик не выбрал свой.
"""

import django.core.validators
from django.db import migrations, models

НОВЫЕ = {"new": "banners/banner-new", "women": "banners/banner-women",
         "men": "banners/banner-men"}


def назначить(apps, schema_editor):
    Collection = apps.get_model("main", "Collection")
    for slug, banner in НОВЫЕ.items():
        Collection.objects.filter(slug=slug, banner="").update(banner=banner)


def вернуть(apps, schema_editor):
    Collection = apps.get_model("main", "Collection")
    for slug, banner in НОВЫЕ.items():
        Collection.objects.filter(slug=slug, banner=banner).update(banner="")


class Migration(migrations.Migration):

    dependencies = [
        ("main", "0017_returns_stock_banners"),
    ]

    operations = [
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
                         ("banners/banner-wheat", "Пшеница"),
                         ("banners/banner-women", "Женское: Москва вечером"),
                         ("banners/banner-men", "Мужское: Москва вечером"),
                         ("banners/banner-new", "Новинки: Москва вечером")],
                validators=[django.core.validators.RegexValidator(
                    "^[a-z0-9][a-z0-9_-]*(/[a-z0-9][a-z0-9_-]*)*$",
                    "Путь из латинских букв, цифр, «-», «_» и «/» — например banners/banner-field")],
            ),
        ),
        migrations.RunPython(назначить, вернуть),
    ]
