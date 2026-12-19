# -*- coding: utf-8 -*-
"""
Оформление заказа и адреса покупателя: формы и создание заказа.
"""

import re
from decimal import Decimal

from django import forms
from django.db import transaction
from django.db.models import Q
from django.db.models.signals import post_save
from django.dispatch import receiver

from .forms import проверить_телефон
from .models import (Address, DeliveryMethod, Order, OrderItem, Product, ProductSize,
                     ReturnItem, ReturnRequest, ShopSettings, Store)


class OutOfStock(Exception):
    """Пока человек заполнял форму, товар разобрали или сняли с продажи."""


def payment_options(user=None):
    """Способы оплаты при оформлении — что включено в «Настройках магазина» и .env.

    Если выключено всё, оставляем оплату при получении: заказ должен оформляться.

    Сотрудник видит онлайн-оплату, как только вписаны доступы банка, даже при
    ONLINE_PAYMENT=0: так весь путь покупки проверяют через корзину, а покупатель
    на тестовых доступах банка «оплатить» заказ без денег не сможет.
    """
    from . import payments

    настройки = ShopSettings.get()
    режим = настройки.on_delivery_mode
    варианты = []
    if payments.available() or (payments.configured() and getattr(user, "is_staff", False)):
        варианты.append({"value": Order.Payment.ONLINE, "title": "Картой или через СБП",
                         "note": "Сразу после оформления, на защищённой странице банка"})
    if режим != ShopSettings.OnDeliveryMode.OFF:
        варианты.append({"value": Order.Payment.ON_DELIVERY, "title": "При получении",
                         "note": ("В офисе, наличными или картой"
                                  if режим == ShopSettings.OnDeliveryMode.PICKUP
                                  else "Наличными или картой курьеру, либо в офисе"),
                         "pickup_only": режим == ShopSettings.OnDeliveryMode.PICKUP})
    if настройки.invoice_enabled:
        варианты.append({"value": Order.Payment.INVOICE, "title": "По счёту",
                         "note": "Для организаций, пришлём счёт на почту"})
    return варианты or [{"value": Order.Payment.ON_DELIVERY, "title": "При получении",
                         "note": "Наличными или картой курьеру, либо в офисе"}]


class CheckoutForm(forms.Form):
    first_name = forms.CharField(label="Имя", max_length=150)
    last_name = forms.CharField(label="Фамилия", max_length=150, required=False)
    phone = forms.CharField(label="Телефон", max_length=32)
    email = forms.EmailField(label="Почта для чека", required=False)
    delivery = forms.ModelChoiceField(
        label="Доставка", queryset=DeliveryMethod.objects.filter(is_active=True),
        empty_label=None, error_messages={"required": "Выберите способ доставки",
                                          "invalid_choice": "Выберите способ доставки из списка"},
    )
    store = forms.ModelChoiceField(label="Офис", queryset=Store.objects.all(), required=False,
                                   error_messages={"invalid_choice": "Выберите офис из списка"})
    address = forms.CharField(label="Адрес", max_length=400, required=False)
    comment = forms.CharField(label="Комментарий", max_length=1000, required=False)
    payment = forms.ChoiceField(label="Оплата", choices=Order.Payment.choices,
                                error_messages={"invalid_choice": "Выберите способ оплаты"})
    # Требование банка-эквайера: без галочки согласия с офертой заказ не оформить
    offer = forms.BooleanField(
        label="Согласие с офертой",
        error_messages={"required": "Подтвердите, что принимаете условия договора-оферты"},
    )

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.options = payment_options(user)
        self.has_online = any(item["value"] == Order.Payment.ONLINE for item in self.options)
        self.fields["payment"].choices = [(item["value"], item["title"]) for item in self.options]

    def clean_phone(self):
        return проверить_телефон(self.cleaned_data.get("phone"), required=True)

    def clean(self):
        data = super().clean()
        method = data.get("delivery")
        # Банку для чека нужна почта покупателя (раздел 1.1.2 документа)
        if data.get("payment") == Order.Payment.ONLINE and not data.get("email") \
                and "email" not in self.errors:
            self.add_error("email", "Укажите почту: на неё придёт чек")
        if method is None:
            return data
        только_самовывоз = any(item.get("pickup_only") for item in self.options
                               if item["value"] == data.get("payment"))
        if только_самовывоз and method.kind != DeliveryMethod.Kind.PICKUP:
            self.add_error("payment", "При доставке нужна предоплата: выберите другой способ оплаты")
        if method.kind == DeliveryMethod.Kind.PICKUP:
            data["address"] = ""
            if not data.get("store") and "store" not in self.errors:
                # Офис один — выбирать нечего, подставляем его сами
                офисы = list(Store.objects.all()[:2])
                if len(офисы) == 1:
                    data["store"] = офисы[0]
                elif офисы:
                    self.add_error("store", "Выберите офис, где заберёте заказ")
        else:
            data["store"] = None
            if not (data.get("address") or "").strip():
                self.add_error("address", "Укажите адрес доставки")
        return data


class AddressForm(forms.ModelForm):
    class Meta:
        model = Address
        fields = ("title", "city", "street", "building", "flat", "entrance", "floor",
                  "comment", "postcode", "is_default")

    def clean_postcode(self):
        code = (self.cleaned_data.get("postcode") or "").strip()
        if code and not re.fullmatch(r"[0-9]{6}", code):
            raise forms.ValidationError("Индекс — шесть цифр")
        return code


@transaction.atomic
def place_order(*, rows, data, user, key):
    """Создаёт заказ и списывает остатки. OutOfStock — чего-то не хватило.

    Цены и публикацию перечитываем уже внутри транзакции. Строки размеров
    блокируем в порядке id: два одновременных заказа ждут друг друга по
    очереди, а не зависают взаимно, и последнюю вещь получит один.
    """
    products = {
        product.pk: product
        for product in Product.objects.filter(pk__in=[row["product"].pk for row in rows],
                                              is_published=True, price__isnull=False)
        .prefetch_related("sizes")
    }
    нужно = Q(pk__in=[])
    for row in rows:
        product = products.get(row["product"].pk)
        if product is None:
            raise OutOfStock("«%s» больше не продаётся — уберите его из корзины." % row["product"].name)
        if not row["size"]:
            if list(product.sizes.all()):
                raise OutOfStock("У «%s» не выбран размер." % product.name)
            continue
        нужно |= Q(product_id=product.pk, label=row["size"])
    locked = {(size.product_id, size.label): size
              for size in ProductSize.objects.select_for_update().filter(нужно).order_by("pk")}

    goods = Decimal("0")
    items = []
    for row in rows:
        product = products[row["product"].pk]
        if row["size"]:
            size = locked.get((product.pk, row["size"]))
            if size is None or size.stock < row["quantity"]:
                raise OutOfStock("«%s», размер %s: в наличии %d шт. Поправьте количество в корзине."
                                 % (product.name, row["size"], size.stock if size else 0))
            size.stock -= row["quantity"]
        goods += product.price * row["quantity"]
        items.append(OrderItem(product=product, product_name=product.name,
                               article=product.article or "", size=row["size"],
                               price=product.price, quantity=row["quantity"]))

    method = data["delivery"]
    # Цена доставки — по записи из админки, а не из формы
    shipping = method.price_for(goods)

    order = Order.objects.create(
        idempotency_key=key,
        user=user if user is not None and user.is_authenticated else None,
        first_name=data["first_name"], last_name=data["last_name"],
        phone=data["phone"], email=data["email"],
        delivery_method=method, delivery_name=method.name,
        store=data["store"], address=data["address"], comment=data["comment"],
        shipping=shipping, payment=data["payment"], total=goods + shipping,
    )
    for item in items:
        item.order = order
    OrderItem.objects.bulk_create(items)
    if locked:
        ProductSize.objects.bulk_update(list(locked.values()), ["stock"])
    return order


def _restock(вернуть, знак=1):
    """Меняет остатки на {(товар, размер): штук}: знак=1 — прибавить, −1 — снять.

    Вызывать внутри транзакции. Ниже нуля остаток не уходит: вещь, которую
    успели продать ещё раз, с полки второй раз не снять.
    """
    вернуть = {ключ: штук for ключ, штук in вернуть.items() if штук > 0}
    if not вернуть:
        return
    нужно = Q(pk__in=[])
    for product_id, label in вернуть:
        нужно |= Q(product_id=product_id, label=label)
    # Тот же порядок блокировок, что при оформлении: по id
    строки = list(ProductSize.objects.select_for_update().filter(нужно).order_by("pk"))
    for строка in строки:
        строка.stock = max(0, строка.stock + знак * вернуть[(строка.product_id, строка.label)])
    ProductSize.objects.bulk_update(строки, ["stock"])


def _add(вернуть, order_item, quantity):
    # Товар удалён или без размеров — остаток у него не ведётся
    if order_item.product_id and order_item.size:
        ключ = (order_item.product_id, order_item.size)
        вернуть[ключ] = вернуть.get(ключ, 0) + quantity


# Отмена заказа и заявки на возврат двигают одни и те же вещи. Чтобы они не
# посчитали их дважды, обе стороны сначала блокируют строку заказа и только
# потом смотрят на флаги: порядок всегда «заказ → заявка → размеры».
@transaction.atomic
def return_stock(order):
    """Возвращает вещи отменённого заказа на склад. Повторно не возвращает.

    Вещи, которые уже приехали по заявкам на возврат, второй раз не
    прибавляем: они на складе с того дня, как заявку отметили полученной.
    """
    if not Order.objects.filter(pk=order.pk, stock_returned=False).update(stock_returned=True):
        return
    order.stock_returned = True
    уже = {}
    for строка in ReturnItem.objects.filter(request__order=order, request__stock_returned=True):
        уже[строка.order_item_id] = уже.get(строка.order_item_id, 0) + строка.quantity
    вернуть = {}
    for item in order.items.all():
        _add(вернуть, item, item.quantity - уже.get(item.pk, 0))
    _restock(вернуть)


@transaction.atomic
def return_request_stock(заявка):
    """Вещи из заявки на возврат доехали до магазина — снова в продаже. Один раз."""
    заказ = Order.objects.select_for_update().only("stock_returned").get(pk=заявка.order_id)
    if заказ.stock_returned:
        # Заказ отменён, и все его вещи уже вернулись на склад отменой
        return
    if not ReturnRequest.objects.filter(pk=заявка.pk, stock_returned=False).update(
            stock_returned=True):
        return
    заявка.stock_returned = True
    вернуть = {}
    for строка in заявка.items.select_related("order_item"):
        _add(вернуть, строка.order_item, строка.quantity)
    _restock(вернуть)


@transaction.atomic
def take_back_request_stock(заявка):
    """Заявка ушла из «получено» (отказ или ошибочная отметка): вещи у магазина
    больше нет, с остатков её снимаем. Один раз."""
    заказ = Order.objects.select_for_update().only("stock_returned").get(pk=заявка.order_id)
    if not ReturnRequest.objects.filter(pk=заявка.pk, stock_returned=True).update(
            stock_returned=False):
        return
    заявка.stock_returned = False
    if заказ.stock_returned:
        # Заказ отменён: все его вещи считаются у магазина, заявки остатки
        # уже не двигают (то же правило, что в return_request_stock)
        return
    снять = {}
    for строка in заявка.items.select_related("order_item"):
        _add(снять, строка.order_item, строка.quantity)
    _restock(снять, знак=-1)


def take_back_shortage(заявка):
    """Каких вещей заявки на складе уже нет: [(название, размер, нужно, есть)].

    Вещь приняли по возврату, вернули на полку — и её успели купить снова.
    Снять её с остатков уже нельзя, значит, и отказать по заявке нельзя:
    возвращать покупателю нечего. Вызывать внутри транзакции, после
    блокировки заказа: строки размеров блокируются до её конца.
    """
    if Order.objects.only("stock_returned").get(pk=заявка.order_id).stock_returned:
        return []
    нужно, названия = {}, {}
    for строка in заявка.items.select_related("order_item"):
        _add(нужно, строка.order_item, строка.quantity)
        названия[(строка.order_item.product_id, строка.order_item.size)] = (
            строка.order_item.product_name)
    if not нужно:
        return []
    условие = Q(pk__in=[])
    for product_id, label in нужно:
        условие |= Q(product_id=product_id, label=label)
    нехватка = []
    for размер in ProductSize.objects.select_for_update().filter(условие).order_by("pk"):
        ключ = (размер.product_id, размер.label)
        if размер.stock < нужно[ключ]:
            нехватка.append((названия[ключ], размер.label, нужно[ключ], размер.stock))
    return нехватка


@receiver(post_save, sender=Order)
def при_отмене_вернуть_на_склад(sender, instance, **kwargs):
    if instance.status == Order.Status.CANCELLED and not instance.stock_returned:
        return_stock(instance)


@receiver(post_save, sender=ReturnRequest)
def склад_по_статусу_возврата(sender, instance, **kwargs):
    """Вещь на складе ровно тогда, когда заявка «получена» или «оплачена».

    «Деньги возвращены» тоже значит, что вещь у магазина: шаг «Вещь получена»
    могли пропустить. Любой другой статус после этого — «Отказ», возврат к
    «Одобрена» — значит, что вещи на полке нет: её осмотрели и отправили
    обратно либо отметку поставили по ошибке.
    """
    у_магазина = instance.status in (ReturnRequest.Status.RECEIVED,
                                     ReturnRequest.Status.REFUNDED)
    if у_магазина and not instance.stock_returned:
        return_request_stock(instance)
    elif not у_магазина and instance.stock_returned:
        take_back_request_stock(instance)


# Номер, записанный цифрами с пробелами или дефисами между ними
ЧИСЛО = re.compile(r"\d(?:[ -]?\d)+")


def _луна(цифры):
    """Контрольная сумма номера карты (алгоритм Луна)."""
    сумма = 0
    for i, цифра in enumerate(reversed(цифры)):
        n = int(цифра)
        if i % 2:
            n = n * 2 - 9 if n > 4 else n * 2
        сумма += n
    return сумма % 10 == 0


def похоже_на_карту(текст):
    """Есть ли в тексте номер карты целиком: 13–19 цифр с верной контрольной суммой.

    Число берём целиком, а не кусками: у номера счёта 20 цифр, и его
    девятнадцать первых могли бы случайно сойтись с контрольной суммой.
    """
    for число in ЧИСЛО.finditer(текст or ""):
        цифры = re.sub(r"\D", "", число.group())
        if 13 <= len(цифры) <= 19 and _луна(цифры):
            return True
    return False


class ReturnForm(forms.Form):
    reason = forms.CharField(label="Причина возврата", max_length=1000)
    # Оферта, п. 7.11: если платили не через банк на сайте, деньги возвращаются
    # на счёт из заявления. Поле обязательно только для таких заказов
    refund_details = forms.CharField(label="Куда вернуть деньги", max_length=500, required=False)

    def __init__(self, *args, need_details=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["refund_details"].required = need_details
        self.fields["refund_details"].error_messages["required"] = (
            "Укажите, куда вернуть деньги: телефон для перевода по СБП и банк или реквизиты счёта")

    def clean_refund_details(self):
        value = (self.cleaned_data.get("refund_details") or "").strip()
        if похоже_на_карту(value):
            # Номер карты — платёжные данные: хранить его магазину нельзя и незачем
            raise forms.ValidationError(
                "Номер карты не пишите — укажите телефон для перевода по СБП и банк или "
                "реквизиты счёта (БИК, номер счёта, получатель).")
        return value
