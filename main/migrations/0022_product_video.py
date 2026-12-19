# -*- coding: utf-8 -*-
"""
Видео товара (ProductVideo) и права на него.

Группа «Менеджер каталога» работает с видео так же, как с фотографиями:
смотрит, добавляет, меняет и удаляет. Без этих прав таблицы «Видео» в
карточке товара заказчица просто не увидела бы.
"""

import django.db.models.deletion
import main.models
import main.validators
from django.db import migrations, models

ГРУППА = "Менеджер каталога"
ПРАВА = ("view_productvideo", "add_productvideo", "change_productvideo",
         "delete_productvideo")


def права(apps):
    return apps.get_model("auth", "Permission").objects.filter(
        content_type__app_label="main", codename__in=ПРАВА)


def завести(apps, schema_editor):
    # Права Django заводит после всех миграций, а группе они нужны сейчас
    # (как в 0009_store_permissions)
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
        ('main', '0021_banner_women_label'),
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
    ]

    operations = [
        migrations.CreateModel(
            name='ProductVideo',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('file', models.FileField(help_text='MP4 (H.264) до 20 МБ. Лучше вертикальный, 4:5 — кадр на странице товара такой же, лишнее по краям обрежется.', upload_to=main.models.video_upload_to, validators=[main.validators.validate_video], verbose_name='видео')),
                ('poster', models.ImageField(blank=True, help_text='Картинка, которая видна, пока ролик грузится. Можно не загружать — тогда виден первый кадр ролика.', upload_to=main.models.video_poster_upload_to, validators=[main.validators.validate_upload], verbose_name='обложка')),
                ('position', models.PositiveSmallIntegerField(default=0, verbose_name='порядок')),
                ('product', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='videos', to='main.product', verbose_name='товар')),
            ],
            options={
                'verbose_name': 'видео',
                'verbose_name_plural': 'видео',
                'ordering': ('position', 'id'),
            },
        ),
        migrations.RunPython(завести, убрать),
    ]
