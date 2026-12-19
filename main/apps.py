# -*- coding: utf-8 -*-
from django.apps import AppConfig
from django.contrib.admin.apps import AdminConfig


class MainConfig(AppConfig):
    name = "main"
    verbose_name = "Каталог"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        # Обработка фотографий при сохранении — main/signals.py;
        # проверки перед выкладкой — main/checks.py;
        # представление site_users для pgAdmin — main/db_views.py;
        # возврат вещей на склад при отмене и по заявкам на возврат — main/orders.py
        from django.db.backends.signals import connection_created
        from django.db.models.signals import post_migrate, pre_migrate

        from . import checks, db_views, fields, orders, signals, texts  # noqa: F401

        # Русская сортировка для SQLite (в PostgreSQL её заводит миграция 0001)
        connection_created.connect(
            fields.подключить_русскую_сортировку,
            dispatch_uid="main.sqlite_russian_collation",
        )
        pre_migrate.connect(db_views.drop_view, sender=self, dispatch_uid="main.drop_site_users")
        post_migrate.connect(db_views.create_view, sender=self, dispatch_uid="main.create_site_users")
        # тексты сайта для админки — main/texts.py
        post_migrate.connect(texts.sync, sender=self, dispatch_uid="main.sync_site_texts")

        # Пустой пункт выпадающих списков. В Django 6.1 он стал «- Select an
        # option -», а русского перевода у строки пока нет — в панели она
        # стояла по-английски. Django разрешает заменить её здесь
        from django.db.models import fields

        fields.BLANK_CHOICE_LABEL = "— не выбрано —"


class ShopAdminConfig(AdminConfig):
    """Стандартная админка со своим сайтом — main/admin_site.py.

    Так привычные admin.site и @admin.register продолжают работать, а
    вход с ограничением попыток и главная с кнопками подключаются сами.
    """

    default_site = "main.admin_site.ShopAdminSite"
