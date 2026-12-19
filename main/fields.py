# -*- coding: utf-8 -*-
"""
Поля с русским правилом сортировки.

В PostgreSQL правило заведено миграцией 0001_russian_collation и называется
«russian». Само по себе оно ни на что не влияет — его нужно повесить на
столбец. Писать db_collation="russian" в каждом поле руками значит однажды
забыть, и один список станет сортироваться иначе, чем соседний.

В демо-копии база — SQLite. Там правило «russian» и русскоязычные функции
lower/upper/LIKE заводятся кодом при каждом подключении к базе (сигнал
connection_created в main/apps.py) — см. подключить_русскую_сортировку ниже.
Без этого SQLite не знает сортировки «russian» и не ищет «платье» в
«Платье изо льна».

Поэтому здесь два поля-заготовки. В моделях пишем их вместо обычных:

    from main.fields import CharField, TextField

    class Товар(models.Model):
        name = CharField("название", max_length=200)
        description = TextField("описание", blank=True)

Для всего, что не читает человек — код товара, артикул, служебные метки, —
берите обычные models.CharField: там сортировка по русским правилам не
нужна, а лишнее правило только мешает индексам.
"""

import re
from functools import lru_cache

from django.db import models

ПРАВИЛО = "russian"

_РУССКИЕ = "абвгдеёжзийклмнопрстуфхцчшщъыьэюя"
_ЛАТИНСКИЕ = "abcdefghijklmnopqrstuvwxyz"


def _ключ(значение):
    """Ключ сортировки: пробел, знаки, цифры, кириллица, латиница.

    Повторяет смысл русского правила PostgreSQL: кириллица идёт раньше
    латиницы, регистр на первых местах не важен, «Костюм 10» стоит раньше
    «Костюм с бомбером», а тот — раньше «Костюм-двойка».
    """
    ключ = []
    for символ in str(значение).casefold():
        if символ.isspace():
            ключ.append((0, 0))
        elif символ in _РУССКИЕ:
            ключ.append((3, _РУССКИЕ.index(символ)))
        elif символ in _ЛАТИНСКИЕ:
            ключ.append((4, _ЛАТИНСКИЕ.index(символ)))
        elif символ.isdigit():
            ключ.append((2, ord(символ)))
        elif символ.isalpha():
            ключ.append((5, ord(символ)))
        else:
            ключ.append((1, ord(символ)))
    return tuple(ключ)


def правило_сортировки(слева, справа):
    """Сравнение строк для SQLite: отрицательное, ноль или положительное."""
    слева = "" if слева is None else str(слева)
    справа = "" if справа is None else str(справа)
    к1, к2 = _ключ(слева), _ключ(справа)
    if к1 != к2:
        return -1 if к1 < к2 else 1
    if слева == справа:
        return 0
    return -1 if слева < справа else 1


def _нижний_регистр(значение):
    return значение.lower() if isinstance(значение, str) else значение


def _верхний_регистр(значение):
    return значение.upper() if isinstance(значение, str) else значение


@lru_cache(maxsize=512)
def _шаблон_like(шаблон, экранирование):
    """Переводит шаблон SQL LIKE (% и _) в регулярное выражение."""
    части = ["^"]
    позиция = 0
    while позиция < len(шаблон):
        символ = шаблон[позиция]
        if экранирование and символ == экранирование and позиция + 1 < len(шаблон):
            части.append(re.escape(шаблон[позиция + 1]))
            позиция += 2
            continue
        if символ == "%":
            части.append(".*")
        elif символ == "_":
            части.append(".")
        else:
            части.append(re.escape(символ))
        позиция += 1
    части.append("$")
    return re.compile("".join(части), re.IGNORECASE | re.DOTALL | re.UNICODE)


def _like(шаблон, значение, экранирование=""):
    """LIKE без учёта регистра для кириллицы: встроенный LIKE в SQLite
    уравнивает регистр только у латинских букв."""
    if шаблон is None or значение is None:
        return None
    шаблон, значение = str(шаблон), str(значение)
    экранирование = экранирование or ""
    return 1 if _шаблон_like(шаблон, экранирование).match(значение) else 0


def подключить_русскую_сортировку(sender, connection, **kwargs):
    """Заводит правила PostgreSQL-поведения в каждом соединении SQLite.

    В PostgreSQL правило сортировки создаёт миграция 0001, а регистр букв
    в LIKE и LOWER() не зависит от языка. В SQLite и сортировку, и функции
    lower/upper/like приходится задавать кодом при каждом открытии базы:
    иначе «платье» не находит «Платье изо льна», а «росси» — «Доставка по России».
    """
    if connection.vendor != "sqlite" or connection.connection is None:
        return
    соединение = connection.connection
    соединение.create_collation(ПРАВИЛО, правило_сортировки)
    соединение.create_function("lower", 1, _нижний_регистр, deterministic=True)
    соединение.create_function("upper", 1, _верхний_регистр, deterministic=True)
    соединение.create_function(
        "like", 2, lambda шаблон, значение: _like(шаблон, значение),
        deterministic=True,
    )
    соединение.create_function(
        "like", 3,
        lambda шаблон, значение, экран: _like(шаблон, значение, экран),
        deterministic=True,
    )


class CharField(models.CharField):
    """Строка, которую увидит человек: название, имя, город."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("db_collation", ПРАВИЛО)
        super().__init__(*args, **kwargs)


class TextField(models.TextField):
    """Текст, который увидит человек: описание, комментарий."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("db_collation", ПРАВИЛО)
        super().__init__(*args, **kwargs)
