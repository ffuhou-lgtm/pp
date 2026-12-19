# -*- coding: utf-8 -*-
"""
Правило сортировки русского текста.

База создана с Russian_Russia.1251 — это windows-локаль, и поменять её
у готовой базы нельзя: PostgreSQL задаёт правило сортировки один раз, при
создании. Пересоздавать базу не нужно — правило можно завести отдельным
объектом и вешать его на нужные столбцы.

Так даже надёжнее, чем полагаться на настройку базы: правило приезжает
вместе с миграцией, и на боевом сервере порядок будет тот же, что на
рабочей машине, независимо от того, какая там системная локаль.

Само имя «russian» — местное. Если на сервере не окажется ICU, здесь
меняется одна строка (provider = libc, locale = 'ru_RU.utf8'), а модели
и весь остальной код остаются как есть.

Что именно чинится. Windows-локаль ставит латиницу перед кириллицей и
иначе обходится с дефисом:

    было:  e-mail  email  Zebra  Егор  ...  Костюм-двойка  костюм 10
    стало: Егор  ...  костюм 10  Костюм с бомбером  Костюм-двойка  ...  Zebra

По правилам русского языка латиница идёт после кириллицы, а дефис не
считается за букву — на витрине это заметно на списках вроде «Костюм с
бомбером» и «Костюм-двойка».

В демо-копии база — SQLite: правил сортировки PostgreSQL там нет, поэтому
миграция на SQLite ничего не делает и остаётся пустой, чтобы история
миграций совпадала с рабочим проектом.
"""

from django.db import migrations

СОЗДАТЬ = """
CREATE COLLATION IF NOT EXISTS russian (
    provider = icu,
    locale = 'ru-RU',
    deterministic = true
);
"""

УБРАТЬ = "DROP COLLATION IF EXISTS russian;"


def создать_правило(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(СОЗДАТЬ)


def убрать_правило(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(УБРАТЬ)


class Migration(migrations.Migration):

    initial = True
    dependencies = []

    operations = [
        migrations.RunPython(создать_правило, убрать_правило),
    ]
