# -*- coding: utf-8 -*-
"""
Русские склонения для шаблонов.

Встроенный фильтр pluralize знает два числа — «товар» и «товары». В
русском их три: 1 позиция, 2 позиции, 5 позиций. С pluralize на витрине
выходило «15 позиции».

    {% load russian %}
    {{ total }} {% plural total "позиция,позиции,позиций" %}
"""

from django import template

register = template.Library()


@register.filter
def lines(text):
    """Непустые строки текста — для списков, которые в админке пишут построчно."""
    return [line.strip() for line in (text or "").splitlines() if line.strip()]


@register.simple_tag
def plural(number, forms):
    """Выбирает форму слова по числу.

    forms — три варианта через запятую: для 1, для 2–4, для 5 и больше.
    """
    variants = [f.strip() for f in forms.split(",")]
    if len(variants) != 3:
        return variants[-1] if variants else ""

    try:
        n = abs(int(number))
    except (TypeError, ValueError):
        return variants[2]

    # 11–14 — исключение: «одиннадцать позиций», а не «позиция»
    if 11 <= n % 100 <= 14:
        return variants[2]

    last = n % 10
    if last == 1:
        return variants[0]
    if 2 <= last <= 4:
        return variants[1]
    return variants[2]
