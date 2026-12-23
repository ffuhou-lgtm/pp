# -*- coding: utf-8 -*-
"""
Вход в панель в два шага: пароль, затем код из приложения на телефоне.

Зачем. Скоро из панели можно будет возвращать покупателям деньги, а в ней
уже лежат заказы с именами, телефонами и адресами. Пароль можно подсмотреть,
подобрать или выудить поддельным письмом. Код меняется каждые 30 секунд и
живёт только в телефоне сотрудника — одного пароля для входа больше мало.

Как устроено:
1. Пароль верен (форма входа админки или кнопка «Панель управления» на
   сайте) — панель ещё закрыта, в сессии отметка «пароль введён», она живёт
   5 минут. Сотрудника отправляем на страницу кода.
2. Ключа у сотрудника ещё нет — страница показывает QR-код, его сканируют
   приложением («Яндекс Ключ», Google Authenticator и любое другое с TOTP).
   Ключ считается подключённым после первого верного кода.
3. Код верен — панель открыта (admin_site.confirm_admin), как раньше после
   пароля. Код того же 30-секундного шага второй раз не примется.
4. Пять неверных кодов за 15 минут — закрываем и требуем пароль заново.

О подключении и о сбросе ключа сотруднику уходит письмо: если это сделал не
он, он узнает сразу. Сбросить ключ (потерян телефон) — удалить запись
«Вход по коду» в панели или manage.py reset_2fa на сервере.

Выключатель на крайний случай — ADMIN_2FA=0 в .env: вход снова по одному
паролю. Доступ к .env и так есть только у того, у кого есть сервер.
"""

import hashlib
import time

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme, urlencode
from django.utils.safestring import mark_safe
from django.views.decorators.cache import never_cache

from . import qr, totp
from .admin_site import PASSWORD_OK, admin_confirmed, client_ip, confirm_admin
from .security_log import событие
from .throttle import limit_posts

PASSWORD_TTL = 5 * 60       # сколько после пароля ждём код
CODE_LIMIT = 5              # неверных кодов подряд
CODE_WINDOW = 15 * 60


def enabled():
    return getattr(settings, "ADMIN_2FA", True)


def admin_next(request):
    """Куда вести после входа: только адрес внутри панели, иначе — её главная."""
    admin_home = reverse("admin:index")
    nxt = request.GET.get("next", "")
    if nxt.startswith(admin_home) and url_has_allowed_host_and_scheme(
            nxt, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return nxt
    return admin_home


def _with_next(name, nxt):
    return "%s?%s" % (reverse(name), urlencode({"next": nxt}))


def password_passed(request, nxt):
    """Пароль к панели верен: без второго шага — сразу в панель, иначе — к коду."""
    if not enabled():
        confirm_admin(request)
        return redirect(nxt)
    request.session[PASSWORD_OK] = time.time()
    return redirect(_with_next("shop:admin_code", nxt))


def _password_fresh(request):
    stamp = request.session.get(PASSWORD_OK)
    return isinstance(stamp, (int, float)) and time.time() - stamp <= PASSWORD_TTL


def _code_key(user):
    digest = hashlib.sha256(str(user.pk).encode()).hexdigest()[:32]
    return "admin-code-user:%s" % digest


def _notify(user, template, subject):
    if user.email:
        from . import mail

        mail.send_after_commit(subject, template, {"user": user}, [user.email])


@never_cache
@login_required
@limit_posts("admin-code", 30, CODE_WINDOW)
def admin_code(request):
    """Страница кода из приложения. Сотруднику без ключа — сначала QR-код."""
    from .models import TwoFactor

    user = request.user
    if not (user.is_active and user.is_staff):
        raise Http404
    nxt = admin_next(request)
    if admin_confirmed(request):
        return redirect(nxt)
    if not enabled() or not _password_fresh(request):
        request.session.pop(PASSWORD_OK, None)
        if request.method == "POST":
            messages.error(request, "Время на ввод кода вышло. Введите пароль ещё раз.")
        return redirect(_with_next("shop:admin_enter", nxt))

    record = TwoFactor.objects.filter(user=user).first()
    if record is None:
        record = TwoFactor.objects.create(user=user, secret=totp.new_secret())
    enrolling = record.confirmed_at is None
    key = _code_key(user)

    if request.method == "POST":
        if cache.get(key, 0) >= CODE_LIMIT:
            событие("2FA_BLOCKED", сотрудник=user.get_username(), адрес=client_ip(request))
            request.session.pop(PASSWORD_OK, None)
            messages.error(request, "Слишком много неверных кодов. Попробуйте через %d минут."
                           % (CODE_WINDOW // 60))
            return redirect(_with_next("shop:admin_enter", nxt))
        step = totp.verify(record.secret, request.POST.get("code"), record.last_step)
        fields = {"last_step": step}
        if enrolling:
            fields["confirmed_at"] = timezone.now()
        # Условие на шаг — в самом запросе: два одновременных запроса с одним
        # кодом не пройдут оба
        if step is not None and TwoFactor.objects.filter(
                pk=record.pk, last_step__lt=step).update(**fields):
            cache.delete(key)
            confirm_admin(request)
            if enrolling:
                _notify(user, "email/two_factor_on.txt",
                        "Вход в панель по коду включён — GOLDENTOMORROW")
            return redirect(nxt)
        cache.set(key, cache.get(key, 0) + 1, CODE_WINDOW)
        ip_key = "admin-login-ip:%s" % client_ip(request)
        cache.set(ip_key, cache.get(ip_key, 0) + 1, CODE_WINDOW)
        событие("2FA_FAILED", сотрудник=user.get_username(), адрес=client_ip(request))
        messages.error(request, "Код не подошёл. Проверьте время на телефоне и введите "
                                "свежий код из приложения.")

    context = {"next": nxt, "enrolling": enrolling}
    if enrolling:
        account = user.email or user.username
        context["qr"] = mark_safe(qr.svg(totp.provisioning_uri(record.secret, account)))
        context["secret"] = totp.grouped(record.secret)
    return render(request, "shop/account/admin_code.html", context)


def notify_reset(user):
    """Ключ сотрудника удалён — пусть он об этом знает (вызывает main/signals.py)."""
    _notify(user, "email/two_factor_reset.txt", "Вход в панель по коду сброшен — GOLDENTOMORROW")
