# -*- coding: utf-8 -*-
"""
Одноразовые коды для входа в панель (TOTP, RFC 6238).

Тот же стандарт, что у «Яндекс Ключа», Google Authenticator и других
приложений-аутентификаторов: сотрудник один раз добавляет в приложение
секретный ключ (QR-кодом), и приложение каждые 30 секунд показывает новый
шестизначный код. Сервер считает тот же код из того же ключа и времени.

Библиотека не нужна: код — это HMAC-SHA1 от номера 30-секундного шага.

Что учтено:
- часы телефона и сервера могут разойтись — принимаем код соседнего шага;
- подсмотренный код второй раз не проходит: запоминаем последний принятый
  шаг, и код того же или более раннего шага отклоняется;
- сравнение кода — hmac.compare_digest, время ответа не подсказывает цифры.
"""

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote, urlencode

STEP = 30           # секунд на один код
DIGITS = 6
DRIFT = 1           # сколько соседних шагов прощаем расхождению часов
ISSUER = "GOLDENTOMORROW"


def new_secret():
    """Новый ключ: 160 случайных бит, в base32 — как ждут приложения."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii")


def _key(secret):
    secret = secret.replace(" ", "").upper()
    return base64.b32decode(secret + "=" * (-len(secret) % 8))


def code_at(secret, step, digits=DIGITS):
    """Код для номера шага (HOTP, RFC 4226)."""
    digest = hmac.new(_key(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10 ** digits).zfill(digits)


def current_step(now=None):
    return int((time.time() if now is None else now) // STEP)


def verify(secret, code, last_step=0, now=None):
    """Номер шага, если код верный и ещё не использован, иначе None."""
    code = "".join((code or "").split())
    if len(code) != DIGITS or not code.isdigit():
        return None
    step = current_step(now)
    for candidate in range(step - DRIFT, step + DRIFT + 1):
        if candidate <= last_step:
            continue
        if hmac.compare_digest(code_at(secret, candidate), code):
            return candidate
    return None


def provisioning_uri(secret, account):
    """Ссылка otpauth:// — её и кодирует QR, который сканирует приложение."""
    label = quote("%s:%s" % (ISSUER, account), safe=":@")
    return "otpauth://totp/%s?%s" % (label, urlencode({"secret": secret, "issuer": ISSUER}))


def grouped(secret):
    """Ключ группами по четыре — так его проще перепечатать в приложение руками."""
    return " ".join(secret[i:i + 4] for i in range(0, len(secret), 4))
