# -*- coding: utf-8 -*-
"""
Оплата картой и через СБП: что делать с заказом в зависимости от ответов банка.

Главное правило: оплату засчитываем только по ответу самого банка на наш
запрос (get_order_info). Ссылка возврата с сайта банка и уведомление лишь
повод спросить его: первая видна покупателю, а подпись второго на устаревшем
MD5. Спросить могут три пути — уведомление, возврат покупателя на сайт и
фоновая задача; какой успеет первым, не важно: apply() идемпотентна, письмо
об оплате уйдёт один раз.

Что бывает кроме обычной оплаты:
- покупатель бросил страницу банка и нажал «Оплатить» снова — старый ticket
  запрещаем, иначе можно заплатить дважды;
- заказ не оплатили за срок брони — отменяем, вещи возвращаются на склад;
- деньги пришли по отменённому заказу или второй раз — возвращаем сами;
- возврат сделали в кабинете банка — переносим его в журнал.

Порядок работы и настройка — PAYMENTS.md.
"""

import logging
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from . import avangard, mail
from .avangard import BankError
from .models import Order, PaymentAttempt, Refund, ReturnRequest, ShopSettings

log = logging.getLogger(__name__)

# Сколько опрашивать банк об оплате, потом попытку закрываем. Банк советует
# ограничивать опрос часом; берём с запасом на срок брони
ОПРОС = timedelta(hours=2)
# Заказ не отменяем, пока покупатель только что начал попытку: он вводит карту
ДАЁМ_ДОПЛАТИТЬ = timedelta(minutes=15)

СПОСОБ_ВОЗВРАТА = {PaymentAttempt.Method.CARD: Refund.Method.CARD,
                   PaymentAttempt.Method.SBP: Refund.Method.SBP}


class PayError(Exception):
    """Оплату начать нельзя. Текст показываем покупателю или сотруднику."""


def configured():
    """Доступы банка вписаны: страница оплаты заказа работает."""
    return bool(settings.AVANGARD_SHOP_ID and settings.AVANGARD_PASSWORD)


def available():
    """Покупателям предлагаем онлайн-оплату при оформлении заказа."""
    return settings.ONLINE_PAYMENT and configured()


def deadline(order):
    """До какого времени заказ ждёт оплату."""
    return order.created_at + timedelta(minutes=ShopSettings.get().payment_hold_minutes)


def описание(order):
    """Назначение платежа — в формулировке, которую просит банк (письмо от 15.10)."""
    return "Оплата за товары по заказу №%s, Заказчик %s" % (
        order.number, ("%s %s" % (order.first_name, order.last_name)).strip())


def _запретить(attempt):
    """Закрывает ticket в банке. False — банк отказал (например, 701).

    Сеть упала — BankError наверх. Отказ банка покупателя не останавливает:
    если он всё же заплатит дважды, лишнее вернётся само (см. _лишняя_оплата).
    """
    try:
        avangard.forbid(attempt.ticket)
    except avangard.BankUnavailable:
        raise
    except BankError as error:
        log.warning("банк не запретил оплату по заказу %s: %s", attempt.order.number, error)
        return False
    PaymentAttempt.objects.filter(pk=attempt.pk, status=PaymentAttempt.Status.PENDING).update(
        status=PaymentAttempt.Status.CANCELLED)
    return True


def start(order, method, *, back_url, client_ip=""):
    """Начинает оплату. Возвращает адрес страницы банка или None, если деньги уже пришли."""
    with transaction.atomic():
        # Две вкладки с одним заказом идут по очереди, а не заводят два ticket
        order = Order.objects.select_for_update().get(pk=order.pk)
        for прежняя in order.attempts.filter(status=PaymentAttempt.Status.PENDING):
            if check(прежняя):
                return None
            прежняя.refresh_from_db()
            if прежняя.status == PaymentAttempt.Status.PENDING:
                _запретить(прежняя)
        order.refresh_from_db()
        if not order.can_pay:
            raise PayError("Этот заказ уже нельзя оплатить.")
        копейки = int(order.total * 100)
        if копейки < avangard.MIN_AMOUNT:
            raise PayError("Минимальная сумма оплаты — 10 ₽.")
        if settings.AVANGARD_MAX_RUB and order.total > settings.AVANGARD_MAX_RUB:
            raise PayError("Сумма больше предела онлайн-оплаты (%d ₽). Напишите нам, и мы "
                           "предложим другой способ." % settings.AVANGARD_MAX_RUB)
        qr = method == PaymentAttempt.Method.SBP
        осталось = int((deadline(order) - timezone.now()).total_seconds() // 60)
        ticket = avangard.register(
            amount=копейки, order_number=order.bank_number, description=описание(order),
            back_url=back_url,
            client_name=("%s %s" % (order.first_name, order.last_name)).strip(),
            client_phone=order.phone, client_email=order.email,
            client_address=order.address, client_ip=client_ip,
            items=avangard.receipt_items(order), qr=qr,
            # По умолчанию QR живёт 72 часа: заказ успел бы отмениться
            qr_ttl=max(осталось, 5))
        PaymentAttempt.objects.create(
            order=order, method=method, ticket=ticket.ticket, amount=копейки,
            bank_id=ticket.bank_id, ok_code=ticket.ok_code, failure_code=ticket.failure_code)
    return avangard.pay_url(ticket.ticket)


def check(attempt):
    """Спрашивает банк о попытке и применяет ответ. True — деньги получены."""
    return apply(attempt.pk, avangard.order_info(attempt.ticket))


def apply(pk, info):
    """Применяет ответ банка к попытке. Повторный вызов ничего не меняет."""
    with transaction.atomic():
        attempt = (PaymentAttempt.objects.select_for_update().select_related("order").get(pk=pk))
        if attempt.extra_refunded:
            return False
        order = attempt.order
        attempt.bank_status = info.status
        attempt.checked_at = timezone.now()
        attempt.auth_code = info.auth_code or attempt.auth_code
        attempt.rrn = info.rrn or attempt.rrn

        if info.received:
            if info.amount and info.amount not in (attempt.amount, attempt.amount // 100):
                attempt.save()
                log.error("сумма в банке не совпала: заказ %s, ждали %s, в банке %s",
                          order.number, attempt.amount, info.amount)
                return False
            новая = attempt.status != PaymentAttempt.Status.PAID
            attempt.status = PaymentAttempt.Status.PAID
            attempt.paid_at = attempt.paid_at or timezone.now()
            attempt.save()
            уже_оплачен = order.attempts.filter(
                status=PaymentAttempt.Status.PAID).exclude(pk=attempt.pk).exists()
            if новая and (уже_оплачен or order.status == Order.Status.CANCELLED):
                _лишняя_оплата(attempt, order)
                return False
            if новая and order.mark_paid(attempt.ticket):
                mail.order_paid(order, attempt)
            _возврат_из_банка(attempt, order, info)
            return True

        if info.rejected and attempt.status == PaymentAttempt.Status.PENDING:
            attempt.status = PaymentAttempt.Status.FAILED
            Order.objects.filter(pk=order.pk, payment_status=Order.PaymentStatus.PENDING).update(
                payment_status=Order.PaymentStatus.FAILED)
        attempt.save()
        return False


def _лишняя_оплата(attempt, order):
    """Деньги за отменённый или уже оплаченный заказ: возвращаем целиком.

    В журнал заказа не пишем: это деньги не за заказ, журнал показал бы
    возврат по заказу, которого не было.
    """
    try:
        avangard.reverse(attempt.ticket, attempt.amount, avangard.refund_items(order, attempt.amount))
    except BankError as error:
        log.error("лишняя оплата по заказу %s не возвращена: %s. Верните её в кабинете банка.",
                  order.number, error)
        mail.extra_payment(order, attempt, returned=False)
        return
    attempt.status = PaymentAttempt.Status.CANCELLED
    attempt.extra_refunded = True
    attempt.save()
    log.warning("лишняя оплата по заказу %s возвращена покупателю", order.number)
    mail.extra_payment(order, attempt, returned=True)


def _возврат_из_банка(attempt, order, info):
    """Возврат сделали в кабинете банка, мимо сайта: дописываем его в журнал."""
    if not info.refund:
        return
    наши = (order.refunds.exclude(state=Refund.State.FAILED)
            .aggregate(s=Sum("amount"))["s"] or Decimal("0"))
    разница = info.refund - int(наши * 100)
    if разница > 0:
        Refund.objects.create(order=order, amount=Decimal(разница) / 100,
                              method=СПОСОБ_ВОЗВРАТА[attempt.method],
                              note="Возврат сделан в кабинете банка",
                              bank_reference=attempt.ticket, created_by_name="банк")
        order.refresh_from_db()
        order.apply_refunds()


def refund(order, amount, *, user, return_request=None, note=""):
    """Возвращает деньги через банк и записывает в журнал. PayError — что пошло не так."""
    копейки = int(amount * 100)
    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=order.pk)
        attempt = order.paid_attempt
        if attempt is None:
            raise PayError("Этот заказ оплачен не через банк на сайте.")
        if amount <= 0:
            raise PayError("Укажите сумму возврата.")
        if order.refunded + amount > order.total:
            raise PayError("Нельзя вернуть больше, чем заплатили: заказ на %s ₽, уже вернули %s ₽."
                           % (order.total, order.refunded))
        try:
            операция, rev_id = avangard.reverse(attempt.ticket, копейки,
                                                avangard.refund_items(order, копейки))
        except BankError as error:
            log.warning("возврат по заказу %s не прошёл: %s", order.number, error)
            raise PayError("Банк не провёл возврат: %s" % error.message)
        log.info("возврат %s ₽ по заказу %s принят банком, операция %s", amount, order.number,
                 rev_id or операция)
        запись = Refund.objects.create(
            order=order, return_request=return_request, amount=amount,
            method=СПОСОБ_ВОЗВРАТА[attempt.method], note=note,
            bank_reference=rev_id or операция,
            state=Refund.State.PENDING if rev_id else Refund.State.DONE,
            created_by=user, created_by_name=user.get_username())
        order.apply_refunds()
    return запись


def forbid_pending(order):
    """Заказ отменили: закрываем незавершённые попытки в банке."""
    for attempt in order.attempts.filter(status=PaymentAttempt.Status.PENDING):
        try:
            _запретить(attempt)
        except BankError as error:
            log.warning("попытку по отменённому заказу %s закрыть не удалось: %s",
                        order.number, error)


# --- Фоновые задачи ------------------------------------------------------------------
def poll_pending():
    """Опрашивает банк о незавершённых попытках: вдруг уведомление не дошло."""
    граница = timezone.now() - ОПРОС
    for attempt in PaymentAttempt.objects.filter(
            status=PaymentAttempt.Status.PENDING).select_related("order"):
        try:
            if not check(attempt) and attempt.created_at < граница:
                attempt.refresh_from_db()
                if attempt.status == PaymentAttempt.Status.PENDING:
                    _запретить(attempt)
        except BankError as error:
            log.warning("банк не ответил о заказе %s: %s", attempt.order.number, error)


def check_refunds():
    """Возвраты по СБП банк проводит не сразу: узнаём результат."""
    for запись in Refund.objects.filter(state=Refund.State.PENDING).select_related("order"):
        try:
            статус, текст = avangard.reverse_status(запись.bank_reference)
        except BankError as error:
            log.warning("статус возврата по заказу %s неизвестен: %s", запись.order.number, error)
            continue
        if статус == 1:
            Refund.objects.filter(pk=запись.pk).update(state=Refund.State.DONE)
        elif статус == 2:
            Refund.objects.filter(pk=запись.pk).update(state=Refund.State.FAILED)
            запись.order.apply_refunds()
            log.error("банк не провёл возврат %s ₽ по заказу %s: %s", запись.amount,
                      запись.order.number, текст)


def expire_unpaid():
    """Отменяет онлайн-заказы, не оплаченные за срок брони: вещи снова в продаже."""
    сейчас = timezone.now()
    граница = сейчас - timedelta(minutes=ShopSettings.get().payment_hold_minutes)
    заказы = Order.objects.filter(
        payment=Order.Payment.ONLINE, status=Order.Status.NEW, created_at__lt=граница,
        payment_status__in=(Order.PaymentStatus.PENDING, Order.PaymentStatus.FAILED))
    отменено = 0
    for order in заказы:
        if order.attempts.filter(created_at__gt=сейчас - ДАЁМ_ДОПЛАТИТЬ).exists():
            continue
        try:
            оплачен = False
            for attempt in order.attempts.filter(status=PaymentAttempt.Status.PENDING):
                оплачен = check(attempt) or оплачен
                attempt.refresh_from_db()
                if attempt.status == PaymentAttempt.Status.PENDING:
                    _запретить(attempt)
        except BankError as error:
            # Не знаем, заплатил ли покупатель: подождём следующего запуска
            log.warning("заказ %s не отменён, банк не ответил: %s", order.number, error)
            continue
        if оплачен:
            continue
        with transaction.atomic():
            order = Order.objects.select_for_update().get(pk=order.pk)
            if not order.can_pay or order.status != Order.Status.NEW:
                continue
            order.status = Order.Status.CANCELLED
            order.save(update_fields=["status", "updated_at"])
            mail.order_expired(order)
            отменено += 1
    return отменено


def reconcile(day):
    """Сверка за день: всё, что банк считает оплаченным, должно быть оплачено у нас."""
    расхождений = 0
    for операция in avangard.opers_by_date(day):
        статус = avangard.kopecks(операция.get("status_code"))
        if статус not in avangard.ПОЛУЧЕНО:
            continue
        attempt = (PaymentAttempt.objects.filter(ticket=операция.get("ticket", ""))
                   .select_related("order").first())
        if attempt is None:
            расхождений += 1
            log.error("сверка: в банке оплата %s (заказ %s), которой нет на сайте",
                      операция.get("ticket"), операция.get("order_number"))
        elif not attempt.extra_refunded and (
                attempt.status != PaymentAttempt.Status.PAID
                or статус != avangard.ИСПОЛНЕН):
            check(attempt)
    return расхождений


def return_request_of(pk, order):
    """Заявка на возврат для страницы возврата денег: только этого заказа."""
    return ReturnRequest.objects.filter(pk=pk, order=order).first() if pk else None
