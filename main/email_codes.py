# -*- coding: utf-8 -*-
"""
Код подтверждения почты: при регистрации и при смене почты в профиле.

Аккаунт или новая почта появляются только после того, как человек ввёл код
из письма, — значит, ящик настоящий и принадлежит ему.

Как это устроено:
- код из шести цифр живёт 15 минут, на него пять попыток;
- в сессии (она на сервере, в базе) лежит только хеш кода и данные формы,
  пароль — уже хешем;
- на один адрес — не больше пяти писем в час: иначе через форму можно было бы
  засыпать письмами чужой ящик. Сверх предела код не заводится вовсе, чтобы
  новые попытки не давали лишних шансов угадать;
- если почта уже занята, страница отвечает так же, как для свободной, а
  владельцу уходит письмо «войдите или восстановите пароль» вместо кода. Так
  по ответу сайта не узнать, кто зарегистрирован.
"""

import hashlib
import secrets
import time

from django.urls import reverse
from django.utils.crypto import constant_time_compare, salted_hmac

from . import mail
from .throttle import over_limit

CODE_TTL = 15 * 60
CODE_ATTEMPTS = 5
RESEND_AFTER = 60
MAILS_PER_ADDRESS = 5
MAILS_WINDOW = 60 * 60

REGISTER = "register"
CHANGE_EMAIL = "email"


def _session_key(purpose):
    return "email-code:%s" % purpose


def _hash(purpose, email, code):
    return salted_hmac("main.email_codes", "%s:%s:%s" % (purpose, email, code)).hexdigest()


def pending(request, purpose):
    """Что ждёт подтверждения: {"email", "payload", ...} или None."""
    return request.session.get(_session_key(purpose))


def forget(request, purpose):
    request.session.pop(_session_key(purpose), None)


def start(request, purpose, email, payload, taken):
    """Запоминает, что подтверждаем, и отправляет письмо.

    taken — почта уже принадлежит другому аккаунту: кода не будет, владельцу
    уходит письмо со ссылками на вход и восстановление пароля.
    """
    request.session[_session_key(purpose)] = {
        "email": email, "payload": payload, "taken": bool(taken),
        "hash": "", "expires": 0, "attempts": 0, "sent": 0,
    }
    _send(request, purpose)


def seconds_to_resend(request, purpose):
    data = pending(request, purpose)
    if not data:
        return 0
    return max(0, int(data["sent"] + RESEND_AFTER - time.time()))


def resend(request, purpose):
    """Новый код взамен прежнего. False — ещё рано, прошло меньше минуты."""
    if pending(request, purpose) is None or seconds_to_resend(request, purpose):
        return False
    _send(request, purpose)
    return True


def _send(request, purpose):
    data = pending(request, purpose)
    now = time.time()
    email = data["email"]
    data.update(hash="", expires=now + CODE_TTL, attempts=0, sent=now)
    request.session.modified = True

    адрес = hashlib.sha256(email.encode("utf-8")).hexdigest()[:32]
    if over_limit("email-code-mail:%s" % адрес, MAILS_PER_ADDRESS, MAILS_WINDOW):
        return

    if data["taken"]:
        context = {
            "purpose": purpose,
            "login_url": request.build_absolute_uri(reverse("shop:login")),
            "reset_url": request.build_absolute_uri(reverse("shop:password_reset")),
        }
        mail.send_after_commit("Ваш аккаунт GOLDENTOMORROW", "email/code_taken.txt", context,
                               [email])
        return

    code = "%06d" % secrets.randbelow(1_000_000)
    data["hash"] = _hash(purpose, email, code)
    context = {"code": code, "purpose": purpose, "minutes": CODE_TTL // 60}
    # Код только в тексте письма: тема видна на заблокированном экране
    # телефона, а при сбое отправки попадает в журнал сервера
    mail.send_after_commit("Код подтверждения — GOLDENTOMORROW", "email/code.txt",
                           context, [email])


def check(request, purpose, code):
    """Проверяет код. Возвращает (данные, None) при успехе или (None, текст ошибки)."""
    data = pending(request, purpose)
    if data is None:
        return None, "Начните заново: мы не нашли, что подтверждать."
    if time.time() > data["expires"]:
        return None, "Код устарел — запросите новый."
    if data["attempts"] >= CODE_ATTEMPTS:
        return None, "Слишком много попыток — запросите новый код."
    data["attempts"] += 1
    request.session.modified = True
    code = "".join((code or "").split())
    if not data["hash"] or not constant_time_compare(data["hash"],
                                                     _hash(purpose, data["email"], code)):
        return None, "Неверный код. Проверьте письмо — нужен последний присланный код."
    forget(request, purpose)
    return data, None
