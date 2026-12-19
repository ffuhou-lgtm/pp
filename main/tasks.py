# -*- coding: utf-8 -*-
"""
Фоновые задачи: то, что сайт должен делать сам, без запроса посетителя.

Расписание держит systemd на сервере (deploy/gd-tasks-*.timer), он же
запускает manage.py run_tasks. Здесь — только список задач:

- often — каждые 5 минут: опрос банка о незавершённых оплатах и возвратах,
  отмена заказов, не оплаченных за срок брони;
- daily — раз в сутки ночью: уборка, письмо магазину о просроченных
  возвратах, сверка с банком за вчерашний день.

Задача — функция без аргументов, возвращает строку для журнала. Упавшая
задача не мешает остальным: ошибка уходит в журнал и письмом
(main/error_mail.py), а команда завершается с ошибкой — systemd пометит
запуск неудачным.
"""

import logging
import time

log = logging.getLogger(__name__)

SCHEDULES = ("often", "daily")
_TASKS = {schedule: [] for schedule in SCHEDULES}


def task(schedule):
    """Добавляет функцию в расписание: @task("daily")."""
    if schedule not in _TASKS:
        raise ValueError("Нет такого расписания: %s" % schedule)

    def decorator(func):
        _TASKS[schedule].append(func)
        return func
    return decorator


def registered(schedule):
    return list(_TASKS[schedule])


def run(schedule):
    """Выполняет задачи расписания по очереди. Возвращает число упавших."""
    failed = 0
    for func in registered(schedule):
        name = "%s.%s" % (func.__module__, func.__name__)
        started = time.monotonic()
        try:
            result = func()
        except Exception:
            failed += 1
            log.exception("фоновая задача %s упала", name)
            continue
        log.info("фоновая задача %s: %s (%.1f с)", name, result or "готово",
                 time.monotonic() - started)
    return failed


# --- Задачи ----------------------------------------------------------------------
@task("daily")
def clear_sessions():
    """Удаляет истёкшие сессии: без уборки таблица растёт с каждым посетителем."""
    from django.conf import settings
    from django.contrib.sessions.models import Session
    from django.utils import timezone

    if settings.SESSION_ENGINE != "django.contrib.sessions.backends.db":
        return "сессии не в базе — убирать нечего"
    deleted, _ = Session.objects.filter(expire_date__lt=timezone.now()).delete()
    return "удалено истёкших сессий: %d" % deleted


@task("daily")
def remind_overdue_returns():
    """Письмо магазину о заявках на возврат, у которых вышел срок по оферте.

    Ответить покупателю — 5 рабочих дней, вернуть деньги — 10 (п. 7.8, 7.11).
    Пока заявка просрочена, письмо приходит каждое утро.
    """
    from django.urls import reverse

    from . import mail
    from .models import ReturnRequest, ShopSettings

    просрочены = [заявка for заявка in ReturnRequest.objects.exclude(
                      status__in=ReturnRequest.ОКОНЧАТЕЛЬНЫЕ).select_related("order")
                  if заявка.overdue()]
    if not просрочены:
        return "просроченных возвратов нет"
    адрес = ShopSettings.get().orders_email
    if not адрес:
        return "просрочено возвратов: %d, но почта магазина не указана" % len(просрочены)
    сайт = mail.site_url()
    строки = [{"заявка": заявка, "что": заявка.overdue(),
               "ссылка": сайт + reverse("admin:main_returnrequest_change", args=[заявка.pk])}
              for заявка in просрочены]
    mail.send_after_commit("Просрочены возвраты: %d — GOLDENTOMORROW" % len(просрочены),
                           "email/returns_overdue.txt", {"rows": строки}, [адрес])
    return "письмо о просроченных возвратах: %d" % len(просрочены)


@task("often")
def sync_payments():
    """Банк: что с незавершёнными оплатами и возвратами. Без доступов — ничего."""
    from . import payments

    if not payments.configured():
        return "оплата не настроена"
    payments.poll_pending()
    payments.check_refunds()
    # Пока оплату видит только банк на проверке, заказы не отменяем: ему
    # нужна живая ссылка, сколько бы ни шла проверка
    отменено = payments.expire_unpaid() if payments.available() else 0
    return "отменено неоплаченных заказов: %d" % отменено


@task("daily")
def reconcile_payments():
    """Сверка с банком за вчерашний день: расхождение придёт письмом об ошибке."""
    from datetime import timedelta

    from django.utils import timezone

    from . import payments

    if not payments.configured():
        return "оплата не настроена"
    return "расхождений: %d" % payments.reconcile(timezone.localdate() - timedelta(days=1))
