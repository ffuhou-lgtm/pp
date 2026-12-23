# -*- coding: utf-8 -*-
"""
Техническая поддержка: создание обращения из формы «Напишите нам».

Форма на странице контактов по-прежнему отправляет письмо магазину, но теперь
ещё и заводит обращение в панели управления (модель SupportTicket). Письмо
может не уйти — например, не настроен ящик или почтовый сервер недоступен,
а обращение в панели остаётся, и покупатель не теряется.

Категорию по умолчанию подсказываем по теме: если в теме назван свой заказ,
это «Заказ», иначе «Другое». Сотрудник уточняет категорию и приоритет в
панели. Срок ответа считается от приоритета: высокий — 4 часа, обычный —
сутки, низкий — трое суток (СРОК_ОТВЕТА_ЧАСОВ в main/models.py).
"""

from .models import КатегорияОбращения, SupportTicket


def create_ticket(request, data, orders=()):
    """Создаёт обращение из проверенных данных формы «Напишите нам».

    data — cleaned_data формы ContactForm; orders — заказы покупателя,
    названные в теме (их подбирает views_mail._заказы_из_темы).
    """
    user = request.user
    order = orders[0] if orders else None
    name = " ".join(part for part in (data.get("first_name", ""), data.get("last_name", ""))
                    if part).strip()
    ticket = SupportTicket(
        user=user if user.is_authenticated else None,
        order=order,
        channel=SupportTicket.Channel.SITE,
        name=name or data.get("email", ""),
        email=data.get("email", ""),
        phone=data.get("phone", "") or "",
        category=КатегорияОбращения.ORDER if order else КатегорияОбращения.OTHER,
        subject=data.get("subject", ""),
        message=data.get("message", ""),
        status=SupportTicket.Status.NEW,
        priority=SupportTicket.Priority.NORMAL,
    )
    ticket.save()
    return ticket
