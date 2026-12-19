# -*- coding: utf-8 -*-
"""
Письма магазина: подтверждение заказа покупателю, уведомление магазину и
сообщение из формы «Напишите нам». Сброс пароля отправляет сам Django
(main/views_mail.py); тексты всех писем — в templates/email.

Письмо собирается, когда заказ уже записан в базу, а отправляется в фоне:
письмо о заказе, которого не случилось, хуже никакого, а почтовый сервер,
отвечающий по 15 секунд, не должен задерживать страницу «Заказ принят».
Ошибка отправки пишется в журнал и заказ не отменяет.

На своей машине письма печатаются в окно сервера (MAILERS при DEBUG=1).
"""

import logging
from concurrent.futures import ThreadPoolExecutor

from django.conf import settings
from django.core.mail import EmailMessage
from django.db import transaction
from django.template.loader import render_to_string
from django.urls import reverse

from .models import ShopSettings

log = logging.getLogger(__name__)

# Поток только говорит с почтовым сервером: письмо уже собрано, в базу он не ходит
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="mail")


def _deliver(message):
    try:
        message.send()
    except Exception:
        log.exception("письмо «%s» не отправлено", message.subject)


def send_after_commit(subject, template, context, to, reply_to=()):
    """Собирает письмо после записи транзакции и отправляет его."""
    to = [address for address in to if address]
    if not to:
        return

    def run():
        try:
            body = render_to_string(template, context)
        except Exception:
            log.exception("письмо «%s» не собрано", subject)
            return
        message = EmailMessage(subject, body, to=to,
                               reply_to=[address for address in reply_to if address])
        if getattr(settings, "MAIL_IN_BACKGROUND", True):
            _pool.submit(_deliver, message)
        else:
            _deliver(message)

    transaction.on_commit(run)


def order_placed(request, order):
    """Покупателю — подтверждение, магазину — уведомление с контактами."""
    context = {
        "order": order,
        "items": list(order.items.all()),
        "orders_url": (request.build_absolute_uri(reverse("shop:account_orders"))
                       if order.user_id else ""),
        "admin_url": request.build_absolute_uri(reverse("admin:main_order_change",
                                                        args=[order.pk])),
        "pay_url": (request.build_absolute_uri(reverse("shop:pay", args=[order.public_id]))
                    if order.can_pay else ""),
        "hold": ShopSettings.get().payment_hold_minutes,
    }
    send_after_commit("Заказ %s принят — GOLDENTOMORROW" % order.number,
                      "email/order_customer.txt", context, [order.email])
    send_after_commit("Новый заказ %s на %d ₽" % (order.number, order.total),
                      "email/order_shop.txt", context, [ShopSettings.get().orders_email],
                      reply_to=[order.email])


def site_url():
    """https://goldentomorrow.ru — для ссылок в письмах, которые уходят без запроса."""
    хосты = [h for h in settings.ALLOWED_HOSTS if h and not h.startswith(".") and h != "*"]
    хост = хосты[0] if хосты else "localhost"
    return ("http://%s" if settings.DEBUG else "https://%s") % хост


def order_paid(order, attempt):
    """Оплата через банк пришла: покупателю — квитанция, магазину — можно собирать."""
    context = {"order": order, "attempt": attempt, "items": list(order.items.all()),
               "fiscal": settings.AVANGARD_FISCAL,
               "receipt_url": site_url() + reverse("shop:pay_receipt", args=[order.public_id]),
               "admin_url": site_url() + reverse("admin:main_order_change", args=[order.pk])}
    send_after_commit("Заказ %s оплачен — GOLDENTOMORROW" % order.number,
                      "email/order_paid_customer.txt", context, [order.email])
    send_after_commit("Заказ %s оплачен: %d ₽" % (order.number, order.total),
                      "email/order_paid_shop.txt", context, [ShopSettings.get().orders_email],
                      reply_to=[order.email])


def order_expired(order):
    """Заказ не оплатили за срок брони и он отменился."""
    send_after_commit("Заказ %s отменён: оплата не поступила — GOLDENTOMORROW" % order.number,
                      "email/order_expired.txt", {"order": order, "site": site_url()},
                      [order.email])


def extra_payment(order, attempt, returned):
    """Деньги пришли по отменённому или уже оплаченному заказу."""
    context = {"order": order, "attempt": attempt, "returned": returned,
               "amount": attempt.amount // 100,
               "admin_url": site_url() + reverse("admin:main_order_change", args=[order.pk])}
    if returned:
        send_after_commit("Оплата по заказу %s возвращена — GOLDENTOMORROW" % order.number,
                          "email/payment_returned.txt", context, [order.email])
    send_after_commit("Лишняя оплата по заказу %s" % order.number, "email/payment_extra_shop.txt",
                      context, [ShopSettings.get().orders_email])


def contact_message(request, data, orders=()):
    """Сообщение из «Напишите нам». False — некуда отправить: почта магазина не указана.

    orders — заказы отправителя, названные в теме (их подбирает страница, и
    только из его собственных): в письме к каждому идёт ссылка в админку.
    """
    recipient = ShopSettings.get().orders_email
    if not recipient:
        log.warning("сообщение из формы не отправлено: в настройках магазина нет почты")
        return False
    user = request.user
    context = {
        "data": data,
        # Имя и почту в форме можно вписать любые, аккаунт — нет
        "account": (user.email or user.get_username()) if user.is_authenticated else "",
        "orders": [{"order": order,
                    "admin_url": request.build_absolute_uri(
                        reverse("admin:main_order_change", args=[order.pk]))}
                   for order in orders],
    }
    send_after_commit("Сообщение с сайта: %s" % data["subject"], "email/contact.txt",
                      context, [recipient], reply_to=[data["email"]])
    return True


def return_requested(request, заявка):
    """Магазину — заявка на возврат: что возвращают, почему и от кого."""
    order = заявка.order
    context = {
        "request_": заявка,
        "order": order,
        "items": list(заявка.items.select_related("order_item")),
        "admin_url": request.build_absolute_uri(
            reverse("admin:main_returnrequest_change", args=[заявка.pk])),
    }
    send_after_commit("Возврат по заказу %s" % order.number, "email/return_request.txt",
                      context, [ShopSettings.get().orders_email], reply_to=[order.email])
