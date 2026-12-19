# -*- coding: utf-8 -*-
"""
Стартовые данные каталога и права заказчика.

Заводит пять категорий и пять коллекций, общий текст «Доставка и возврат»
и группу «Менеджер каталога». Состав данных скопирован сюда, а не взят из
main/models.py: миграция должна давать тот же результат и через год,
когда константы в моделях поменяются.

Что может заказчик в группе «Менеджер каталога»:
- товары, категории, коллекции, цвета — смотреть, добавлять, менять;
- фотографии и размеры — ещё и удалять (иначе не убрать неудачный снимок);
- доставку и возврат — смотреть и менять.

Удалять товары нельзя: вместо этого их снимают с публикации. Это
обратимо, а удаление — нет. Пользователей и настройки заказчик не видит.
"""

from django.db import migrations

КАТЕГОРИИ = (
    ("dress", "Платья", 10),
    ("knit", "Трикотаж", 20),
    ("suit", "Костюмы", 30),
    ("shirt", "Рубашки", 40),
    ("tee", "Футболки", 50),
)

КОЛЛЕКЦИИ = (
    ("new", "Новинки", 10),
    ("women", "Женское", 20),
    ("men", "Мужское", 30),
    ("kids", "Детское", 40),
    ("sale", "Распродажа", 50),
)

ДОСТАВКА = (
    "Самовывоз из магазина бесплатно, курьер по Москве от 350 ₽.\n"
    "На возврат 14 дней."
)

ГРУППА = "Менеджер каталога"

ПРАВА = {
    "product": ("view", "add", "change"),
    "productphoto": ("view", "add", "change", "delete"),
    "productsize": ("view", "add", "change", "delete"),
    "category": ("view", "add", "change"),
    "collection": ("view", "add", "change"),
    "color": ("view", "add", "change"),
    "shopsettings": ("view", "change"),
}


def завести(apps, schema_editor):
    # Права Django заводит после всех миграций. Группе они нужны прямо
    # сейчас, поэтому создаём их заранее — это штатный приём.
    from django.contrib.auth.management import create_permissions

    for app_config in apps.get_app_configs():
        app_config.models_module = True
        create_permissions(app_config, apps=apps, verbosity=0)
        app_config.models_module = None

    Category = apps.get_model("main", "Category")
    Collection = apps.get_model("main", "Collection")
    ShopSettings = apps.get_model("main", "ShopSettings")
    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")

    for slug, name, position in КАТЕГОРИИ:
        Category.objects.get_or_create(slug=slug, defaults={"name": name, "position": position})

    for slug, name, position in КОЛЛЕКЦИИ:
        Collection.objects.get_or_create(slug=slug, defaults={"name": name, "position": position})

    ShopSettings.objects.get_or_create(pk=1, defaults={"delivery_returns": ДОСТАВКА})

    group, _ = Group.objects.get_or_create(name=ГРУППА)
    codenames = ["%s_%s" % (action, model) for model, actions in ПРАВА.items() for action in actions]
    group.permissions.set(
        Permission.objects.filter(content_type__app_label="main", codename__in=codenames)
    )


def убрать(apps, schema_editor):
    # Категории и коллекции при откате не трогаем: к ним уже могли
    # привязать товары. Убираем только группу.
    apps.get_model("auth", "Group").objects.filter(name=ГРУППА).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("main", "0002_initial"),
        # Конкретные миграции, а не __latest__: иначе новая миграция auth
        # в следующей версии Django сломала бы migrate уже развёрнутой базы
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [
        migrations.RunPython(завести, убрать),
    ]
