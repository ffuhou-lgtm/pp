# -*- coding: utf-8 -*-
"""
Адреса витрины. Те же, что на старом сайте: /catalog/, /c/<код>/, /p/<код>/.

Пространство имён shop: шаблоны пишут {% url 'shop:catalog' %}, и
перенесённые шаблоны работают без правки.
"""

from django.urls import path
from django.views.generic import RedirectView, TemplateView

from . import two_factor, views, views_mail, views_orders, views_pay

app_name = "shop"


def page(template):
    return TemplateView.as_view(template_name="shop/%s.html" % template)


urlpatterns = [
    path("", views.home, name="home"),
    path("catalog/", views.catalog, name="catalog"),
    path("c/<slug:slug>/", views.collection, name="collection"),
    path("p/<slug:slug>/", views.product, name="product"),
    path("search/", views.search, name="search"),
    path("wishlist/", views.wishlist, name="wishlist"),
    path("office/", views.office, name="office"),
    # Раньше раздел назывался «Магазины»: старые ссылки ведут на офис
    path("stores/", RedirectView.as_view(pattern_name="shop:office", permanent=True)),
    path("about/", page("about"), name="about"),
    path("contacts/", views_mail.contacts, name="contacts"),
    path("delivery/", views.delivery, name="delivery"),
    path("payment/", page("payment"), name="payment"),
    path("offer/", page("offer"), name="offer"),
    path("privacy/", page("privacy"), name="privacy"),
    path("terms/", page("terms"), name="terms"),

    # Корзина и оформление
    path("cart/", views_orders.cart, name="cart"),
    path("cart/add/", views_orders.cart_add, name="cart_add"),
    path("cart/update/", views_orders.cart_update, name="cart_update"),
    path("cart/remove/", views_orders.cart_remove, name="cart_remove"),
    path("cart/clear/", views_orders.cart_clear, name="cart_clear"),
    path("checkout/", views_orders.checkout, name="checkout"),
    path("checkout/done/<uuid:token>/", views_orders.checkout_done, name="checkout_done"),

    # Кабинет покупателя
    path("account/", views_orders.account_orders, name="account"),
    path("account/orders/", views_orders.account_orders, name="account_orders"),
    path("account/addresses/", views_orders.account_addresses, name="account_addresses"),
    path("account/addresses/<int:pk>/", views_orders.account_address_edit,
         name="account_address_edit"),
    path("account/returns/", views_orders.account_returns, name="account_returns"),
    path("account/returns/<int:pk>/", views_orders.account_return_new, name="account_return_new"),
    path("account/profile/", views.account_profile, name="account_profile"),
    path("account/login/", views.login_view, name="login"),
    path("account/register/", views.register, name="register"),
    path("csrf-token/", views.csrf_token, name="csrf_token"),
    path("account/register/confirm/", views.register_confirm, name="register_confirm"),
    path("account/email/confirm/", views.account_email_confirm, name="account_email_confirm"),
    path("account/logout/", views.logout_view, name="logout"),
    path("account/delete/", views.account_delete, name="account_delete"),
    path("pay/notify/", views_pay.notify, name="pay_notify"),
    path("pay/<uuid:token>/", views_pay.pay, name="pay"),
    path("pay/<uuid:token>/return/", views_pay.pay_return, name="pay_return"),
    path("pay/<uuid:token>/receipt/", views_pay.pay_receipt, name="pay_receipt"),
    path("account/admin/", views.admin_enter, name="admin_enter"),
    path("account/admin/code/", two_factor.admin_code, name="admin_code"),

    # Сброс пароля по почте
    path("account/password/", views_mail.password_reset, name="password_reset"),
    path("account/password/sent/", views_mail.password_reset_done, name="password_reset_done"),
    path("account/password/<uidb64>/<token>/", views_mail.password_reset_confirm,
         name="password_reset_confirm"),
    path("account/password/done/", views_mail.password_reset_complete,
         name="password_reset_complete"),
]
