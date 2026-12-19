# -*- coding: utf-8 -*-
"""
Страницы оплаты: выбор способа, возврат с сайта банка, уведомление от банка.

Страница оплаты открывается по случайному ключу заказа — так за заказ может
заплатить и гость, и человек с другого устройства по ссылке из письма. Личных
данных на ней нет: только номер и сумма.

Тексты успеха и неуспеха, кнопка со значками и галочка — требования банка
(«Требуемый текст на сайте»), менять их нельзя: банк проверяет сайт по ним.
"""

import ipaddress
import logging

from django.conf import settings
from django.contrib import messages
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import avangard, payments
from .admin_site import client_ip
from .avangard import BankError
from .models import Order, PaymentAttempt, Refund
from .throttle import limit_posts

log = logging.getLogger(__name__)

ПОВТОРОВ_ПРОВЕРКИ = 12      # сколько раз страница сама обновится, ожидая банк


def _order(token):
    order = get_object_or_404(Order, public_id=token)
    if order.payment != Order.Payment.ONLINE or not payments.configured():
        raise Http404
    return order


@never_cache
@limit_posts("pay", 15, 10 * 60)
def pay(request, token):
    """Страница заказа с кнопками оплаты. Кнопка — запрос к банку и переход к нему."""
    order = _order(token)
    if request.method == "POST" and order.can_pay:
        способ = request.POST.get("method")
        разрешено = [PaymentAttempt.Method.CARD]
        if settings.ONLINE_PAYMENT_SBP:
            разрешено.append(PaymentAttempt.Method.SBP)
        if способ not in разрешено:
            messages.error(request, "Выберите способ оплаты.")
        elif not request.POST.get("offer"):
            messages.error(request, "Подтвердите, что принимаете условия договора-оферты.")
        else:
            адрес_возврата = request.build_absolute_uri(reverse("shop:pay_return", args=[token]))
            try:
                адрес = payments.start(order, способ, back_url=адрес_возврата,
                                       client_ip=client_ip(request))
            except payments.PayError as error:
                messages.error(request, str(error))
            except BankError as error:
                log.warning("оплата заказа %s не началась: %s", order.number, error)
                messages.error(request, "Банк сейчас не отвечает. Попробуйте через минуту.")
            else:
                if адрес is None:
                    return redirect("shop:pay_return", token=token)
                return redirect(адрес)
        return redirect("shop:pay", token=token)
    return render(request, "shop/pay.html", {
        "order": order, "state": "pay" if order.can_pay else _состояние(order),
        "deadline": payments.deadline(order), "sbp": settings.ONLINE_PAYMENT_SBP,
        "fiscal": settings.AVANGARD_FISCAL, "attempt": order.paid_attempt,
    })


def _состояние(order, attempt=None, отказ=False):
    if order.payment_status in (Order.PaymentStatus.PAID, Order.PaymentStatus.PARTIAL,
                                Order.PaymentStatus.REFUNDED):
        return "paid"
    if order.status == Order.Status.CANCELLED:
        return "closed"
    if отказ or (attempt is not None and attempt.status == PaymentAttempt.Status.FAILED):
        return "failed"
    if attempt is not None and attempt.status == PaymentAttempt.Status.PENDING:
        return "processing"
    return "failed" if attempt is not None else "closed"


@csrf_exempt
@never_cache
def pay_return(request, token):
    """Покупатель вернулся с сайта банка. Спрашиваем банк, а не верим ссылке.

    result_code из адреса — лишь подсказка: при отказе не ждём опроса и сразу
    говорим, что оплата не прошла. Заявить об успехе он не может.
    """
    order = _order(token)
    attempt = order.attempts.order_by("-created_at").first()
    if attempt is not None and attempt.status == PaymentAttempt.Status.PENDING:
        try:
            payments.check(attempt)
        except BankError as error:
            log.warning("после возврата покупателя банк не ответил о заказе %s: %s",
                        order.number, error)
        attempt.refresh_from_db()
        order.refresh_from_db()
    отказ = bool(attempt and attempt.failure_code
                 and request.GET.get("result_code") == attempt.failure_code)
    try:
        попытка = max(0, int(request.GET.get("n", 0)))
    except ValueError:
        попытка = 0
    return render(request, "shop/pay.html", {
        "order": order, "state": _состояние(order, attempt, отказ),
        "next_try": попытка + 1 if попытка < ПОВТОРОВ_ПРОВЕРКИ else None,
        "sbp": settings.ONLINE_PAYMENT_SBP, "deadline": payments.deadline(order),
        "fiscal": settings.AVANGARD_FISCAL, "attempt": order.paid_attempt,
    })


@never_cache
def pay_receipt(request, token):
    """Квитанция об оплате. Кассовый чек присылает на почту онлайн-касса, не сайт."""
    order = get_object_or_404(Order, public_id=token)
    attempt = order.paid_attempt
    if attempt is None:
        raise Http404
    return render(request, "shop/pay_receipt.html", {
        "order": order, "attempt": attempt, "items": order.items.all(),
        "refunds": order.refunds.exclude(state=Refund.State.FAILED),
        "fiscal": settings.AVANGARD_FISCAL,
    })


def _адрес_банка(адрес):
    разрешено = settings.AVANGARD_NOTIFY_IPS
    if not разрешено:
        return True
    try:
        ip = ipaddress.ip_address(адрес)
        return any(ip in ipaddress.ip_network(сеть, strict=False) for сеть in разрешено)
    except ValueError:
        return False


@csrf_exempt
@require_POST
@limit_posts("bank-notify", 120, 60)
def notify(request):
    """Уведомление банка об оплате. Ответ 202 — принято; иначе банк повторит до 6 раз.

    Адрес этой страницы сообщают банку (https, без переадресаций). Подпись
    отсекает чужие запросы, а саму оплату всё равно подтверждает запрос к банку.
    """
    адрес = client_ip(request)
    if not payments.configured():
        raise Http404
    if not _адрес_банка(адрес):
        log.warning("уведомление с чужого адреса %s", адрес)
        return HttpResponse(status=403)
    try:
        данные = avangard.parse_notification(request.POST)
    except BankError:
        log.warning("неразборчивое уведомление с адреса %s", адрес)
        return HttpResponse(status=400)
    ticket = данные.get("ticket", "")
    attempt = (PaymentAttempt.objects.filter(ticket=ticket).select_related("order").first()
               if ticket else None)
    номер, сумма = данные.get("order_number", ""), данные.get("amount", "")
    подпись = данные.get("signature")
    # Если банк пришлёт сумму в другом виде («2000.0»), подпись всё равно по копейкам
    верно = данные.get("shop_id") == settings.AVANGARD_SHOP_ID and (
        avangard.valid_signature(подпись, номер, сумма)
        or (attempt is not None and avangard.valid_signature(подпись, номер, attempt.amount)))
    if not верно:
        log.warning("уведомление с неверной подписью с адреса %s", адрес)
        return HttpResponse(status=403)
    if attempt is None:
        log.error("уведомление об оплате, которой нет на сайте: заказ %s", номер)
        return HttpResponse("OK", status=202)
    PaymentAttempt.objects.filter(pk=attempt.pk).update(notified_at=timezone.now(),
                                                        notify_ip=адрес)
    try:
        payments.check(attempt)
    except BankError as error:
        log.warning("уведомление принято, но банк не подтвердил заказ %s: %s",
                    attempt.order.number, error)
        return HttpResponse(status=503)
    return HttpResponse("OK", status=202)
