# -*- coding: utf-8 -*-
"""
Страницы, которые отправляют письма: «Напишите нам» и сброс пароля.
"""

import re

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.contrib.auth.forms import PasswordResetForm
from django.core.mail import EmailMessage
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.urls import reverse, reverse_lazy

from . import mail, support
from .forms import ContactForm
from .models import Order
from .throttle import limit_posts

ОТПРАВЛЕНО = "Сообщение отправлено. Ответим в рабочие дни, обычно в течение суток."

# «Напишите нам»: вошедшему покупателю под полем «Тема» предлагаются его
# последние заказы — нажал, и тема заполнена
ТЕМА_ЗАКАЗА = "Вопрос по заказу № %s"
СВОИХ_ЗАКАЗОВ = 5
НОМЕР_ЗАКАЗА = re.compile(r"\d{6}-\d{3,}")     # 261013-001, см. Order.save


def _свои_заказы(user):
    """Последние заказы покупателя. Гостю не показываем ничего: искать заказы
    по введённому телефону или почте — значит показывать чужие."""
    if not user.is_authenticated:
        return []
    return list(Order.objects.filter(user=user).order_by("-created_at", "-pk")[:СВОИХ_ЗАКАЗОВ])


def _заказы_из_темы(user, subject):
    """Заказы покупателя, номера которых названы в теме, — для письма магазину.

    Только его собственные. Ссылка на заказ в письме значит «этот заказ сделан
    из аккаунта отправителя»: назвав чужой номер, её не получить.
    """
    if not user.is_authenticated:
        return []
    numbers = НОМЕР_ЗАКАЗА.findall(subject)
    if not numbers:
        return []
    return list(Order.objects.filter(user=user, number__in=numbers).order_by("-created_at", "-pk")[:3])


def _начальные(request, orders):
    """Что подставить в пустую форму: данные из кабинета и заказ из ссылки."""
    user = request.user
    if not user.is_authenticated:
        return {}
    profile = getattr(user, "profile", None)
    initial = {
        "first_name": user.first_name, "last_name": user.last_name, "email": user.email,
        "phone": profile.phone if profile else "",
    }
    # Плашка заказа без скриптов — обычная ссылка «?order=номер». Номер берём
    # только из показанных покупателю заказов, а не из адреса как есть.
    picked = request.GET.get("order", "")
    if any(order.number == picked for order in orders):
        initial["subject"] = ТЕМА_ЗАКАЗА % picked
    return initial


@limit_posts("contacts", 5, 60 * 60)
def contacts(request):
    orders = _свои_заказы(request.user)
    form = ContactForm(request.POST or None, initial=_начальные(request, orders))
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        if data["website"]:
            # Скрытое поле заполнил робот: делаем вид, что всё отправлено
            messages.success(request, ОТПРАВЛЕНО)
        else:
            # Сообщение сохраняется обращением в панели управления (main/support.py),
            # поэтому оно не потеряется, даже если почта магазина не настроена
            заказы = _заказы_из_темы(request.user, data["subject"])
            support.create_ticket(request, data, orders=заказы)
            mail.contact_message(request, data, заказы)
            messages.success(request, ОТПРАВЛЕНО)
        return redirect(reverse("shop:contacts") + "#write")
    picks = [{"number": order.number, "date": order.created_at, "subject": ТЕМА_ЗАКАЗА % order.number}
             for order in orders]
    return render(request, "shop/contacts.html", {"form": form, "order_picks": picks})


class QuietPasswordResetForm(PasswordResetForm):
    """Письмо уходит в фоне.

    Стандартная форма ждёт почтовый сервер прямо в запросе, и на знакомую
    почту страница отвечала заметно дольше, чем на незнакомую: по времени
    ответа можно было узнать, кто зарегистрирован.
    """

    def send_mail(self, subject_template_name, email_template_name, context, from_email,
                  to_email, html_email_template_name=None):
        subject = "".join(render_to_string(subject_template_name, context).splitlines())
        body = render_to_string(email_template_name, context)
        message = EmailMessage(subject, body, from_email, [to_email])
        if getattr(settings, "MAIL_IN_BACKGROUND", True):
            mail._pool.submit(mail._deliver, message)
        else:
            mail._deliver(message)


# Сброс пароля — стандартный Django со своими страницами и письмом. На
# незнакомую почту он отвечает так же, как на знакомую, и письма не шлёт:
# по ответу нельзя узнать, кто зарегистрирован.
password_reset = limit_posts("password-reset", 5, 60 * 60)(
    auth_views.PasswordResetView.as_view(
        form_class=QuietPasswordResetForm,
        template_name="shop/account/password_reset.html",
        email_template_name="email/password_reset.txt",
        subject_template_name="email/password_reset_subject.txt",
        success_url=reverse_lazy("shop:password_reset_done"),
    )
)
password_reset_done = auth_views.PasswordResetDoneView.as_view(
    template_name="shop/account/password_reset_sent.html")
password_reset_confirm = auth_views.PasswordResetConfirmView.as_view(
    template_name="shop/account/password_reset_confirm.html",
    success_url=reverse_lazy("shop:password_reset_complete"),
)
password_reset_complete = auth_views.PasswordResetCompleteView.as_view(
    template_name="shop/account/password_reset_complete.html")
