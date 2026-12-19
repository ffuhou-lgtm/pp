# -*- coding: utf-8 -*-
"""
Офис вместо магазинов и тексты сайта, которые правятся в админке.

- Store теперь «офис»: магазинов у бренда нет, есть офис, где забирают
  заказы. Таблица и имя модели прежние — меняются только подписи.
- Заводим сам офис, если адресов ещё нет: Москва, Старокачаловская улица,
  дом 3, корпус 3. Часы работы перенесены со страницы «Контакты» — их стоит
  проверить в админке.
- Стартовые тексты про самовывоз «из магазина» правим на «из офиса», но
  только если заказчик их не менял.
- SiteText — тексты страниц (подвал, «О бренде», контакты, реквизиты и
  другие). Сами строки заводит main.texts.sync после migrate.
- Группа «Менеджер каталога» видит и правит тексты; добавлять и удалять их
  нельзя: набор текстов задаёт сайт.
"""

import django.db.models.deletion
from django.db import migrations, models

ГРУППА = "Менеджер каталога"
ПРАВА = ("view_sitetext", "change_sitetext")

ОФИС = {
    "name": "Офис GOLDENTOMORROW",
    "address": "Москва, Старокачаловская улица, дом 3, корпус 3",
    "metro": "Бульвар Дмитрия Донского, Улица Старокачаловская",
    "hours": "Пн–Вс 10:00–19:00",
    "latitude": "55.569014",
    "longitude": "37.581990",
    "position": 10,
}

БЫЛО_САМОВЫВОЗ = "Из магазина в Москве, забрать завтра после 12:00"
СТАЛО_САМОВЫВОЗ = "Из офиса в Москве, забрать завтра после 12:00"
БЫЛО_ДОСТАВКА = "Самовывоз из магазина бесплатно, курьер по Москве от 350 ₽.\nНа возврат 14 дней."
СТАЛО_ДОСТАВКА = "Самовывоз из офиса бесплатно, курьер по Москве от 350 ₽.\nНа возврат 14 дней."


def права(apps):
    return apps.get_model("auth", "Permission").objects.filter(
        content_type__app_label="main", codename__in=ПРАВА)


def завести(apps, schema_editor):
    Store = apps.get_model("main", "Store")
    if not Store.objects.exists():
        Store.objects.create(**ОФИС)

    # Только нетронутые стартовые тексты: что заказчик написал сам, не трогаем
    apps.get_model("main", "DeliveryMethod").objects.filter(
        note=БЫЛО_САМОВЫВОЗ).update(note=СТАЛО_САМОВЫВОЗ)
    apps.get_model("main", "ShopSettings").objects.filter(
        delivery_returns=БЫЛО_ДОСТАВКА).update(delivery_returns=СТАЛО_ДОСТАВКА)

    # Права Django заводит после всех миграций, а группе они нужны сейчас.
    from django.contrib.auth.management import create_permissions

    for app_config in apps.get_app_configs():
        app_config.models_module = True
        create_permissions(app_config, apps=apps, verbosity=0)
        app_config.models_module = None

    group, _ = apps.get_model("auth", "Group").objects.get_or_create(name=ГРУППА)
    group.permissions.add(*права(apps))


def убрать(apps, schema_editor):
    # Офис и тексты оставляем: это уже данные заказчика. Снимаем только права.
    group = apps.get_model("auth", "Group").objects.filter(name=ГРУППА).first()
    if group:
        group.permissions.remove(*права(apps))


class Migration(migrations.Migration):

    dependencies = [
        ("main", "0018_collection_banners_moscow"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [
        migrations.CreateModel(
            name="SiteText",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False,
                                           verbose_name="ID")),
                ("key", models.CharField(editable=False, max_length=60, unique=True,
                                         verbose_name="ключ")),
                ("page", models.CharField(
                    choices=[("common", "Контакты и реквизиты — на всех страницах"),
                             ("footer", "Подвал"), ("home", "Главная"), ("about", "О бренде"),
                             ("contacts", "Контакты"), ("delivery", "Доставка и оплата"),
                             ("office", "Офис")],
                    editable=False, max_length=20, verbose_name="страница")),
                ("label", models.CharField(editable=False, max_length=120, verbose_name="что это")),
                ("hint", models.CharField(blank=True, editable=False, max_length=250,
                                          verbose_name="подсказка")),
                ("kind", models.CharField(
                    choices=[("line", "Строка"), ("text", "Текст с абзацами"),
                             ("phone", "Телефон"), ("email", "Почта")],
                    default="line", editable=False, max_length=10, verbose_name="вид")),
                ("text", models.TextField(
                    blank=True, db_collation="russian",
                    help_text="Пусто — на сайте эта строка не показывается.",
                    verbose_name="текст")),
                ("position", models.PositiveSmallIntegerField(default=0, editable=False,
                                                              verbose_name="порядок")),
                ("updated_at", models.DateTimeField(auto_now=True, verbose_name="изменён")),
            ],
            options={
                "verbose_name": "текст сайта",
                "verbose_name_plural": "тексты сайта",
                "ordering": ("position",),
            },
        ),
        migrations.AlterModelOptions(
            name="store",
            options={"ordering": ("position", "name"), "verbose_name": "офис",
                     "verbose_name_plural": "офис"},
        ),
        migrations.AlterField(
            model_name="deliverymethod",
            name="kind",
            field=models.CharField(
                choices=[("pickup", "Самовывоз: покупатель забирает заказ в офисе"),
                         ("address", "Доставка: покупатель указывает адрес")],
                default="address", max_length=10, verbose_name="что спросить у покупателя"),
        ),
        migrations.AlterField(
            model_name="order",
            name="store",
            field=models.ForeignKey(blank=True, null=True,
                                    on_delete=django.db.models.deletion.SET_NULL,
                                    related_name="orders", to="main.store",
                                    verbose_name="офис самовывоза"),
        ),
        migrations.AlterField(
            model_name="shopsettings",
            name="delivery_returns",
            field=models.TextField(
                db_collation="russian",
                default="Самовывоз из офиса бесплатно, курьер по Москве от 350 ₽.\nНа возврат 14 дней.",
                help_text="Показывается у всех товаров, где не написан свой текст. "
                          "Каждый пункт — с новой строки.",
                verbose_name="доставка и возврат"),
        ),
        migrations.RunPython(завести, убрать),
    ]
