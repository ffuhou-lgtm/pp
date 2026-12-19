# -*- coding: utf-8 -*-
"""
Клиент интернет-эквайринга банка «Авангард» (API iacq v5, документ 4.3).

Только разговор с банком: собрать запрос, отправить, разобрать ответ. Что
делать с ответом, решает main/payments.py. Подробности и порядок работы —
PAYMENTS.md в корне проекта.

Обмен «сервер — сервер» (host2host): XML в параметре xml, POST по https.
Покупатель видит только ticket; пароль магазина с нашего сервера не уходит
никуда, кроме банка, и в журнал не пишется — поэтому запросы мы не логируем.

Что мы выяснили сверх PDF (библиотека банка github.com/av-dev-gh/avg-php-lib):
- успешная оплата — status_code 3; в примерах PDF стоит 5, но по таблице это
  частичный возврат. Поэтому «деньги поступили» — это 3, 5 и 6 (см. ПОЛУЧЕНО);
- в уведомлении сумма в копейках строкой («2000»), подпись считается по ней;
- в строке чека есть поле isService: 1 — услуга (наша доставка).
"""

import hashlib
import hmac
import json
import logging
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from django.conf import settings

log = logging.getLogger(__name__)

TIMEOUT = 12            # секунд: покупатель ждёт, а рабочих потоков у сайта немного
MAX_ANSWER = 2_000_000  # байт: ответ банка — короткий XML
ITEMS_LIMIT = 500       # знаков в order_items (Varchar(500) в документе)
MIN_AMOUNT = 1000       # копеек: минимальная сумма оплаты — 10 ₽

# Статусы заказа (приложение 1 документа)
НЕ_НАЙДЕН, ОБРАБАТЫВАЕТСЯ, ОТБРАКОВАН, ИСПОЛНЕН, ЧАСТИЧНЫЙ_ВОЗВРАТ, ВОЗВРАТ = 0, 1, 2, 3, 5, 6
ПОЛУЧЕНО = (ИСПОЛНЕН, ЧАСТИЧНЫЙ_ВОЗВРАТ, ВОЗВРАТ)


class BankError(Exception):
    """Банк ответил ошибкой. code — код из приложения 2 документа."""

    def __init__(self, code, message):
        super().__init__("%s: %s" % (code, message))
        self.code = code
        self.message = message


class BankUnavailable(BankError):
    """Банк не ответил: сеть, таймаут, не тот формат. Обычно стоит повторить позже."""

    def __init__(self, message):
        super().__init__("сеть", message)


def _transport(url, body):
    """Отправляет запрос и возвращает байты ответа. В тестах подменяется банком-заглушкой."""
    request = urllib.request.Request(url, data=body, headers={
        "Content-Type": "application/x-www-form-urlencoded; charset=utf-8"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as answer:
        return answer.read(MAX_ANSWER)


def _parse(raw):
    # DOCTYPE в ответах банка не бывает, а в XML он — путь к подстановке чужих сущностей
    if b"<!DOCTYPE" in raw[:2000].upper() or b"<!ENTITY" in raw[:2000].upper():
        raise BankUnavailable("в ответе DOCTYPE")
    try:
        return ET.fromstring(raw)
    except ET.ParseError as error:
        raise BankUnavailable("ответ не разобрать: %s" % error)


def fields_of(element):
    """Поля XML одним словарём, имена — маленькими буквами."""
    return {child.tag.lower(): (child.text or "").strip() for child in element}


def _call(service, root, fields):
    """Запрос к сервису. Возвращает разобранный корневой элемент ответа."""
    элемент = ET.Element(root)
    полный = {"shop_id": settings.AVANGARD_SHOP_ID, "shop_passwd": settings.AVANGARD_PASSWORD,
              **fields}
    for name, value in полный.items():
        if value not in (None, ""):
            ET.SubElement(элемент, name).text = str(value)
    xml = '<?xml version="1.0" encoding="UTF-8"?>' + ET.tostring(элемент, encoding="unicode")
    body = urllib.parse.urlencode({"xml": xml}, encoding="utf-8").encode("ascii")
    try:
        raw = _transport("%s/h2h/%s" % (settings.AVANGARD_URL, service), body)
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise BankUnavailable("%s: %s" % (service, getattr(error, "reason", error)))
    ответ = _parse(raw)
    данные = fields_of(ответ)
    код = данные.get("response_code", "0")
    if код not in ("0", ""):
        raise BankError(код, данные.get("response_message", "без описания"))
    return ответ


def kopecks(value):
    """Число из ответа банка («2000», «10000.0», пусто) — целым."""
    try:
        return int(Decimal(str(value or "0").replace(",", ".")))
    except (InvalidOperation, ValueError):
        return 0


# --- Сервисы -------------------------------------------------------------------------
@dataclass
class Ticket:
    ticket: str
    bank_id: str
    ok_code: str
    failure_code: str


@dataclass
class OrderInfo:
    status: int
    amount: int
    refund: int
    auth_code: str
    rrn: str
    description: str

    @property
    def received(self):
        """Деньги поступали: исполнен, даже если потом вернули часть или всё."""
        return self.status in ПОЛУЧЕНО

    @property
    def rejected(self):
        return self.status == ОТБРАКОВАН


def register(*, amount, order_number, description, back_url, client_name="", client_phone="",
             client_email="", client_address="", client_ip="", items="", qr=False, qr_ttl=None):
    """Регистрирует попытку оплаты и возвращает ticket (раздел 2.2)."""
    ответ = fields_of(_call("reg", "new_order", {
        "amount": amount, "order_number": order_number, "order_description": description[:500],
        "language": "RU", "back_url": back_url, "back_url_ok": back_url, "back_url_fail": back_url,
        "client_name": client_name[:254], "client_phone": client_phone[:30],
        "client_email": client_email[:60], "client_address": client_address[:254],
        "client_ip": client_ip[:100], "order_items": items,
        "is_qr": 1 if qr else None, "qr_ttl": qr_ttl if qr else None,
    }))
    if not ответ.get("ticket"):
        raise BankUnavailable("банк не вернул ticket")
    return Ticket(ответ["ticket"], ответ.get("id", ""), ответ.get("ok_code", ""),
                  ответ.get("failure_code", ""))


def pay_url(ticket):
    """Куда отправить покупателя: страница банка с вводом карты или QR-кодом."""
    return "%s/pay?%s" % (settings.AVANGARD_URL, urllib.parse.urlencode({"ticket": ticket}))


def order_info(ticket):
    """Настоящее состояние оплаты (раздел 2.3). Версия 3 — с суммой, возвратом и RRN."""
    данные = fields_of(_call("get_order_info", "get_order_info",
                             {"ticket": ticket, "version": 3}))
    return OrderInfo(status=kopecks(данные.get("status_code")),
                     amount=kopecks(данные.get("amount")),
                     refund=kopecks(данные.get("refund_amount")),
                     auth_code=данные.get("auth_code", ""), rrn=данные.get("rrn", ""),
                     description=данные.get("status_desc", ""))


def reverse(ticket, amount, items=""):
    """Возврат денег (раздел 2.4). Возвращает (номер операции, rev_id).

    По карте возврат проходит сразу. По QR банк только принимает его: rev_id
    есть, а результат узнаём через reverse_status.
    """
    данные = fields_of(_call("reverse_order", "reverse_order",
                             {"ticket": ticket, "amount": amount, "order_items": items}))
    return данные.get("id", ""), данные.get("rev_id", "")


def reverse_status(rev_id):
    """Состояние возврата по QR: 0 — в работе, 1 — исполнен, 2 — ошибка (раздел 2.4.1)."""
    данные = fields_of(_call("reverse_status", "reverse_status", {"rev_id": rev_id}))
    return kopecks(данные.get("status_id")), данные.get("status_desc", "")


def forbid(ticket):
    """Запрещает оплату по ticket (раздел 2.7): заказ отменён или начата новая попытка."""
    _call("cancel_order", "cancel_order", {"ticket": ticket})


def opers_by_date(day):
    """Все операции за день (раздел 2.6): список словарей."""
    ответ = _call("get_opers_by_date", "get_opers_by_date",
                  {"date": day.strftime("%d.%m.%Y"), "version": 2})
    return [fields_of(элемент) for элемент in ответ.iter() if элемент.tag.lower() == "oper_info"]


# --- Подпись уведомления -------------------------------------------------------------
def _md5(text):
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def signature(order_number, amount):
    """UPPER(MD5(UPPER(MD5(av_sign) + MD5(shop_id + order_number + amount)))) — раздел 3.1."""
    склейка = _md5(settings.AVANGARD_AV_SIGN) + _md5(
        "%s%s%s" % (settings.AVANGARD_SHOP_ID, order_number, amount))
    return _md5(склейка.upper()).upper()


def valid_signature(given, order_number, amount):
    if not given or not settings.AVANGARD_AV_SIGN:
        return False
    return hmac.compare_digest(signature(order_number, amount), given.strip().upper())


def parse_notification(post):
    """Поля уведомления: банк шлёт их параметрами POST либо XML в параметре xml."""
    if post.get("xml"):
        return fields_of(_parse(post["xml"].encode("utf-8")))
    return {name.lower(): value.strip() for name, value in post.items()}


# --- Строки чека ---------------------------------------------------------------------
def _rub(kop):
    return kop // 100 if kop % 100 == 0 else round(kop / 100, 2)


def _json(rows):
    return json.dumps(rows, ensure_ascii=False, separators=(",", ":"))


def receipt_items(order):
    """Строки чека (order_items). Пустая строка — если фискализация не включена.

    Сумма строк обязана равняться сумме оплаты, а весь текст — поместиться в
    500 знаков. Длинные корзины не влезают, поэтому сокращаем названия, а в
    крайнем случае собираем товары одной строкой. Доставка — отдельной строкой
    с isService=1: в чеке это услуга.
    """
    if not settings.AVANGARD_FISCAL:
        return ""
    товары = [("%s%s" % (item.product_name, ", %s" % item.size if item.size else ""),
               item.quantity, int(item.price * 100)) for item in order.items.all()]
    доставка = int(order.shipping * 100)
    всего = int(order.total * 100)

    def собрать(names):
        rows = [{"num": n, "name": name, "quantity": qty, "price": _rub(price),
                 "fullPrice": _rub(price * qty)}
                for n, (name, qty, price) in enumerate(names, start=1)]
        if доставка:
            rows.append({"num": len(rows) + 1, "name": "Доставка", "quantity": 1,
                         "price": _rub(доставка), "fullPrice": _rub(доставка), "isService": 1})
        return _json(rows)

    if sum(qty * price for _, qty, price in товары) + доставка == всего:
        for предел in (64, 40, 24, 14):
            текст = собрать([(name[:предел].strip(), qty, price) for name, qty, price in товары])
            if len(текст) <= ITEMS_LIMIT:
                return текст
    return собрать([("Товары по заказу %s" % order.number, 1, всего - доставка)])


def refund_items(order, amount):
    """Строка чека возврата: одной суммой, какие бы вещи ни вернули."""
    if not settings.AVANGARD_FISCAL:
        return ""
    return _json([{"num": 1, "name": "Возврат по заказу %s" % order.number, "quantity": 1,
                   "price": _rub(amount), "fullPrice": _rub(amount)}])
