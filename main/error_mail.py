# -*- coding: utf-8 -*-
"""
Письмо разработчику, когда на сайте что-то сломалось.

Без него об ошибке узнают только из журнала на сервере или из еженедельной
сводки — а если у покупателя сорвалась оплата, знать нужно в тот же час.
Адреса — ERROR_REPORT_TO в .env (через запятую); пусто — писем нет.

Чего в письме нет. Стандартный обработчик Django кладёт в письмо весь запрос:
отправленную форму, куки, заголовки. В форме оформления — имя, телефон и
адрес покупателя, а почта разработчика может лежать за границей, и это была
бы передача персональных данных. Здесь только что и где сломалось: адрес
страницы, тип ошибки, короткое сообщение и строки кода, без значений
переменных.

Сколько писем. Одна и та же ошибка — не чаще раза в 30 минут, всего — не
больше 20 писем в час. Если упала база, ошибкой станет каждый запрос, и без
предела ящик засыпало бы за минуту. Предел держится в общем кеше сайта, а на
случай, когда недоступен и он, — ещё и в памяти процесса.

Отправка — в фоне: почтовый сервер, отвечающий по 15 секунд, не должен
задерживать и без того сломавшуюся страницу.
"""

import hashlib
import logging
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

SAME_ERROR_PAUSE = 30 * 60
PER_HOUR = 20
MESSAGE_LIMIT = 300

_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="error-mail")
_lock = threading.Lock()
_sent_here = {}            # ключ ошибки → когда письмо ушло из этого процесса
_hour_here = [0.0, 0]      # начало часа, сколько писем за час из этого процесса


def _short(text, limit=MESSAGE_LIMIT):
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _place(record):
    """Где сломалось: последняя строка трассировки в коде проекта, иначе место записи."""
    if record.exc_info and record.exc_info[2] is not None:
        frames = traceback.extract_tb(record.exc_info[2])
        ours = [f for f in frames if "site-packages" not in f.filename] or frames
        frame = ours[-1]
        return "%s:%s" % (frame.filename.replace("\\", "/").split("/srv/gd/")[-1], frame.lineno)
    return "%s:%s" % (record.pathname.replace("\\", "/").split("/srv/gd/")[-1], record.lineno)


def _key(record):
    kind = record.exc_info[0].__name__ if record.exc_info and record.exc_info[0] else ""
    raw = "%s|%s|%s|%s" % (record.name, record.msg, kind, _place(record))
    return hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest()[:24]


def _allowed(key):
    """Можно ли слать: та же ошибка не чаще раза в 30 минут, всего — 20 писем в час."""
    now = time.time()
    with _lock:
        if now - _sent_here.get(key, 0) < SAME_ERROR_PAUSE:
            return False
        if now - _hour_here[0] >= 3600:
            _hour_here[:] = [now, 0]
        if _hour_here[1] >= PER_HOUR:
            return False
    try:
        from django.core.cache import cache

        if not cache.add("error-mail:%s" % key, 1, SAME_ERROR_PAUSE):
            return False
        hour = "error-mail-hour:%d" % (now // 3600)
        cache.add(hour, 0, 3600)
        if cache.incr(hour) > PER_HOUR:
            return False
    except Exception:
        pass                # кеш в базе, а база может быть причиной ошибки
    with _lock:
        _sent_here[key] = now
        _hour_here[1] += 1
        for old in [k for k, t in _sent_here.items() if now - t >= SAME_ERROR_PAUSE]:
            del _sent_here[old]
    return True


def _body(record):
    request = getattr(record, "request", None)
    lines = ["Время: %s" % time.strftime("%d.%m.%Y %H:%M:%S", time.localtime(record.created)),
             "Где: %s" % _place(record),
             "Журнал: %s, %s" % (record.name, record.levelname)]
    if request is not None:
        lines.append("Страница: %s %s" % (request.method, _short(request.path, 200)))
    lines.append("Запись: %s" % _short(record.getMessage()))
    if record.exc_info and record.exc_info[0] is not None:
        kind, value, tb = record.exc_info
        lines += ["", "Ошибка: %s: %s" % (kind.__name__, _short(value)), "",
                  "Трассировка (только строки кода):"]
        for frame in traceback.extract_tb(tb):
            lines.append("  %s:%s в %s" % (frame.filename.replace("\\", "/").split("/srv/gd/")[-1],
                                           frame.lineno, frame.name))
            if frame.line:
                lines.append("      %s" % _short(frame.line, 160))
    lines += ["", "Подробности — в logs/app.log на сервере. Такая же ошибка в ближайшие "
                  "30 минут письма не вызовет."]
    return "\n".join(lines)


def _send(subject, body, recipients):
    from django.core.mail import EmailMessage

    try:
        EmailMessage(subject, body, to=recipients).send()
    except Exception:
        # Сюда не пишем через logging: письмо об ошибке письма — путь к петле
        pass


class ErrorMailHandler(logging.Handler):
    """Шлёт записи уровня ERROR и выше на ERROR_REPORT_TO (подключён в LOGGING)."""

    def __init__(self):
        super().__init__(level=logging.ERROR)

    def emit(self, record):
        try:
            from django.conf import settings

            recipients = list(getattr(settings, "ERROR_REPORT_TO", None) or [])
            if not recipients or not _allowed(_key(record)):
                return
            subject = _short("Ошибка на сайте GOLDENTOMORROW: %s" % (
                record.exc_info[0].__name__ if record.exc_info and record.exc_info[0]
                else record.getMessage()), 120)
            body = _body(record)
            if getattr(settings, "MAIL_IN_BACKGROUND", True):
                _pool.submit(_send, subject, body, recipients)
            else:
                _send(subject, body, recipients)
        except Exception:
            self.handleError(record)
