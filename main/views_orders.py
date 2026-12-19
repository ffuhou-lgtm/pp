# -*- coding: utf-8 -*-
"""
Корзина, оформление заказа, заказы и адреса в кабинете.

Оплата пока только при получении или по счёту: онлайн-оплата появится с
подключением Т-Банка.
"""

import uuid

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from django.utils import timezone

from .cart import Cart
from .models import (DeliveryMethod, Order, ReturnItem, ReturnRequest, ShopSettings, Store)
from .orders import AddressForm, CheckoutForm, OutOfStock, ReturnForm, place_order
from .throttle import limit_posts
from .views import as_int, published

CHECKOUT_TOKEN = "checkout-token"
# Ключи заказов, оформленных в этом браузере: только им открыта страница «Заказ принят»
PLACED = "orders-placed"
PLACED_KEEP = 20


def _tell(request, basket):
    for text in basket.dropped:
        messages.warning(request, text)


# --- Корзина -----------------------------------------------------------------------
def cart(request):
    basket = Cart(request)
    context = basket.totals()
    _tell(request, basket)
    context["suggestions"] = published().exclude(pk__in=[row["product"].pk for row in context["rows"]])[:4]
    return render(request, "shop/cart.html", context)


@require_POST
@limit_posts("cart-add", 60, 5 * 60)
def cart_add(request):
    item = get_object_or_404(published(), slug=request.POST.get("slug", ""))
    size = request.POST.get("size", "")
    sizes = {s.label: s for s in item.sizes.all()}
    if sizes and not size:
        messages.error(request, "Выберите размер")
        return redirect(item.get_absolute_url())
    if size and (size not in sizes or sizes[size].stock <= 0):
        messages.error(request, "Этого размера сейчас нет")
        return redirect(item.get_absolute_url())
    if not Cart(request).add(item, size, as_int(request.POST.get("quantity"), 1)):
        messages.error(request, "Этого товара сейчас нет")
        return redirect(item.get_absolute_url())
    messages.success(request, "%s — в корзине" % item.name)
    return redirect("shop:cart")


@require_POST
@limit_posts("cart-update", 120, 5 * 60)
def cart_update(request):
    """Кнопки «плюс» и «минус» шлют step, поле ввода — quantity."""
    basket = Cart(request)
    key = request.POST.get("key", "")
    step = request.POST.get("step")
    if step:
        basket.change(key, as_int(step))
    else:
        basket.set_quantity(key, as_int(request.POST.get("quantity")))
    return redirect("shop:cart")


@require_POST
@limit_posts("cart-remove", 60, 5 * 60)
def cart_remove(request):
    Cart(request).remove(request.POST.get("key", ""))
    return redirect("shop:cart")


@require_POST
@limit_posts("cart-clear", 30, 5 * 60)
def cart_clear(request):
    Cart(request).clear()
    messages.success(request, "Корзина очищена")
    return redirect("shop:cart")


# --- Оформление ---------------------------------------------------------------------
def _remember(request, order):
    placed = [key for key in request.session.get(PLACED, []) if key != str(order.public_id)]
    request.session[PLACED] = ([str(order.public_id)] + placed)[:PLACED_KEEP]


def _may_view(request, order):
    """Страницу заказа видит тот, кто его оформил: этот браузер или владелец аккаунта."""
    if str(order.public_id) in request.session.get(PLACED, []):
        return True
    user = request.user
    return user.is_authenticated and (order.user_id == user.pk or user.has_perm("main.view_order"))


def _after_order(order):
    """Заказ оформлен: онлайн-оплату ждёт страница с кнопками банка."""
    if order.can_pay:
        return redirect("shop:pay", token=order.public_id)
    return redirect("shop:checkout_done", token=order.public_id)


def _initial(request):
    user = request.user
    if not user.is_authenticated:
        return {}
    profile = getattr(user, "profile", None)
    address = user.addresses.first()
    return {
        "first_name": user.first_name, "last_name": user.last_name, "email": user.email,
        "phone": profile.phone if profile else "",
        "address": address.full if address else "",
    }


@limit_posts("checkout", 10, 10 * 60)
def checkout(request):
    """Оформление заказа.

    В форме — одноразовый ключ: его забираем из сессии до создания заказа, а
    уникальность в базе не даст второго заказа при двойном нажатии.
    """
    basket = Cart(request)
    totals = basket.totals()
    _tell(request, basket)
    if not totals["rows"]:
        return redirect("shop:cart")
    if request.method == "POST" and basket.dropped:
        # Пока человек заполнял форму, что-то закончилось: заказ с другим
        # составом без его ведома не оформляем
        return redirect("shop:cart")

    form = CheckoutForm(initial=_initial(request), user=request.user)
    if request.method == "POST":
        sent = request.POST.get("checkout_token", "")
        if not sent or sent != request.session.get(CHECKOUT_TOKEN):
            twin = Order.objects.filter(idempotency_key=sent).first() if sent else None
            if twin is not None and _may_view(request, twin):
                return _after_order(twin)
            messages.error(request, "Форма устарела — проверьте заказ и подтвердите ещё раз.")
            return redirect("shop:checkout")
        request.session.pop(CHECKOUT_TOKEN, None)

        form = CheckoutForm(request.POST, user=request.user)
        if form.is_valid():
            try:
                order = place_order(rows=totals["rows"], data=form.cleaned_data,
                                    user=request.user, key=sent)
            except OutOfStock as ошибка:
                messages.error(request, str(ошибка))
                return redirect("shop:cart")
            except IntegrityError:
                # Соседний запрос с тем же ключом успел раньше — это то же нажатие,
                # и письма о нём уже ушли
                order = Order.objects.filter(idempotency_key=sent).first()
                if order is None:
                    raise
            else:
                from . import mail

                mail.order_placed(request, order)
            basket.clear()
            _remember(request, order)
            return _after_order(order)

    token = uuid.uuid4().hex
    request.session[CHECKOUT_TOKEN] = token

    methods = [{"method": method, "price": method.price_for(totals["total"])}
               for method in DeliveryMethod.objects.filter(is_active=True)]
    selected = str(form["delivery"].value() or "")
    chosen = next((item for item in methods if str(item["method"].pk) == selected),
                  methods[0] if methods else None)
    totals.update({
        "form": form,
        "checkout_token": token,
        "methods": methods,
        "chosen": chosen,
        "grand_total": totals["total"] + (chosen["price"] if chosen else 0),
        "stores": list(Store.objects.all()),
    })
    return render(request, "shop/checkout.html", totals)


def checkout_done(request, token):
    order = get_object_or_404(Order.objects.select_related("store").prefetch_related("items"),
                              public_id=token)
    if not _may_view(request, order):
        # 404, а не 403: посторонний не должен узнать, что такой заказ есть
        raise Http404
    return render(request, "shop/checkout_done.html", {"order": order})


# --- Кабинет: заказы и адреса -------------------------------------------------------
@login_required
def account_orders(request):
    orders = request.user.orders.select_related("store").prefetch_related("items__product__photos")
    return render(request, "shop/account/orders.html", {"orders": orders})


@login_required
@limit_posts("addresses", 30, 10 * 60)
def account_addresses(request):
    мои = request.user.addresses.all()
    if request.method == "POST":
        if "delete" in request.POST:
            # Только свои: чужой номер просто ничего не найдёт
            мои.filter(pk=as_int(request.POST["delete"])).delete()
            messages.success(request, "Адрес удалён")
            return redirect("shop:account_addresses")
        if "make_default" in request.POST:
            address = get_object_or_404(мои, pk=as_int(request.POST["make_default"]))
            address.is_default = True
            address.save()
            return redirect("shop:account_addresses")

        form = AddressForm(request.POST)
        if form.is_valid():
            address = form.save(commit=False)
            address.user = request.user
            if not мои.filter(is_default=True).exists():
                address.is_default = True
            address.save()
            messages.success(request, "Адрес сохранён")
            return redirect("shop:account_addresses")
        # С ошибками — отдельной страницей: в закрытом окне их не видно
        return render(request, "shop/account/address_edit.html", {"form": form, "address": None})

    return render(request, "shop/account/addresses.html",
                  {"addresses": мои, "form": AddressForm()})


@login_required
@limit_posts("addresses", 30, 10 * 60)
def account_address_edit(request, pk):
    address = get_object_or_404(request.user.addresses, pk=pk)
    form = AddressForm(request.POST or None, instance=address)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Адрес сохранён")
        return redirect("shop:account_addresses")
    return render(request, "shop/account/address_edit.html", {"form": form, "address": address})


# --- Кабинет: возвраты --------------------------------------------------------------
def _returnable(order):
    """Что ещё можно вернуть по заказу: (позиция заказа, сколько осталось)."""
    занято = {}
    отклонён = ReturnRequest.Status.DECLINED
    for item in (ReturnItem.objects.filter(request__order=order)
                 .exclude(request__status=отклонён)):
        занято[item.order_item_id] = занято.get(item.order_item_id, 0) + item.quantity
    return [(item, item.quantity - занято.get(item.pk, 0)) for item in order.items.all()]


def _can_return(order, days):
    """Вернуть можно отправленный заказ или выполненный, пока не вышел срок.

    Срок считается с получения, то есть с отметки «выполнен»: по закону о
    продаже на расстоянии он идёт с момента получения, а не с оформления.
    Отправленный заказ ещё в пути — срок не начался.
    """
    if order.status == Order.Status.SHIPPED:
        return True
    if order.status != Order.Status.DONE:
        return False
    получен = order.done_at or order.created_at
    прошло = (timezone.localdate() - timezone.localtime(получен).date()).days
    return прошло <= days


@login_required
def account_returns(request):
    days = ShopSettings.get().return_days
    orders = [order for order in request.user.orders.prefetch_related("items")
              if _can_return(order, days)
              and any(осталось > 0 for _, осталось in _returnable(order))]
    заявки = (ReturnRequest.objects.filter(user=request.user)
              .select_related("order").prefetch_related("items__order_item", "refunds"))
    return render(request, "shop/account/returns.html",
                  {"requests": заявки, "orders": orders, "days": days})


@login_required
@limit_posts("returns", 20, 60 * 60)
def account_return_new(request, pk):
    # Чужой заказ просто не найдётся
    order = get_object_or_404(request.user.orders, pk=pk)
    if request.method == "POST":
        # Две отправки подряд ждут друг друга: иначе обе увидели бы один и тот
        # же остаток и заявили бы к возврату больше, чем куплено
        Order.objects.select_for_update().only("pk").get(pk=order.pk)
    days = ShopSettings.get().return_days
    строки = [(item, осталось) for item, осталось in _returnable(order) if осталось > 0]
    if not _can_return(order, days) or not строки:
        messages.error(request, "По этому заказу возврат уже не оформить.")
        return redirect("shop:account_returns")

    # Заплатил через банк на сайте — деньги уйдут тем же путём; иначе нужны реквизиты
    нужны_реквизиты = order.paid_attempt is None
    form = ReturnForm(request.POST or None, need_details=нужны_реквизиты)
    if request.method == "POST":
        выбрано = {}
        for item, осталось in строки:
            количество = min(as_int(request.POST.get("item-%d" % item.pk)), осталось)
            if количество > 0:
                выбрано[item] = количество
        if not выбрано:
            messages.error(request, "Отметьте, что возвращаете.")
        elif form.is_valid():
            заявка = ReturnRequest.objects.create(
                order=order, user=request.user, reason=form.cleaned_data["reason"],
                refund_details=form.cleaned_data["refund_details"])
            ReturnItem.objects.bulk_create([
                ReturnItem(request=заявка, order_item=item, quantity=количество)
                for item, количество in выбрано.items()
            ])
            from . import mail

            mail.return_requested(request, заявка)
            messages.success(request, "Заявка на возврат принята. Ответим в течение рабочего дня.")
            return redirect("shop:account_returns")

    return render(request, "shop/account/return_new.html",
                  {"order": order, "rows": строки, "form": form,
                   "need_details": нужны_реквизиты})
