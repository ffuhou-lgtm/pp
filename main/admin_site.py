# -*- coding: utf-8 -*-
"""
Свой сайт админки: ограничение попыток входа и главная с кнопками.

Стандартная админка Django даёт перебирать пароли бесконечно. Здесь два
предела, и оба закрывают вход на 15 минут:

- 8 неудач подряд с одного адреса — против перебора с одной машины;
- 20 неудач подряд по одному логину с любых адресов — против перебора
  через много машин. Предел выше, чтобы посторонний не мог легко закрыть
  вход настоящему владельцу, просто вводя его логин.

В окно блокировки не проходит и верный пароль: иначе перебор просто
продолжился бы.

Счётчики лежат в кеше (CACHES в настройках): он в базе и общий для всех
рабочих процессов сервера.

Пароль на входе в админку. Вход на сайте ещё не открывает админку: сотрудник
подтверждает пароль ещё раз — формой входа админки или кнопкой «Панель
управления» на сайте (main/views.py, admin_enter). Подтверждение живёт, пока
в админке работают, и гаснет после часа без действий: чужой человек за
оставленным компьютером увидит витрину, но не заказы с данными покупателей.

Пока сотрудник печатает на странице панели, запросов к серверу нет, и час мог
истечь посреди длинного описания товара. Поэтому страница сама продлевает
подтверждение, пока на ней работают, а перед отправкой любой формы проверяет,
что панель ещё открыта (static/admin/keepalive.js и keepalive ниже).
"""

import hashlib
import ipaddress
import time

from django.conf import settings
from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.core.cache import cache
from django.db.models import Count, Q, Sum
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.http import urlencode

from .security_log import событие

LOGIN_LIMIT_IP = 8
LOGIN_LIMIT_USER = 20
LOGIN_WINDOW = 15 * 60

# Сессия админки живёт 12 часов, а не неделю, как у будущих покупателей:
# украденная кука администратора даёт весь каталог.
ADMIN_SESSION_AGE = 12 * 60 * 60

ADMIN_CONFIRMED = "admin-confirmed-at"
# Час без действий. Работающему человеку срок продлевает сама страница
# (keepalive), так что он касается только оставленного компьютера
ADMIN_IDLE = 60 * 60

# Пароль введён, ждём код из приложения (main/two_factor.py)
PASSWORD_OK = "admin-password-ok-at"


def confirm_admin(request):
    """Вход подтверждён (пароль, а с ADMIN_2FA — и код): открываем админку в этой сессии.

    Ключ сессии меняем — права выросли, и старый ключ, если его кто-то
    подсмотрел, их не получит.
    """
    request.session.cycle_key()
    request.session.pop(PASSWORD_OK, None)
    request.session[ADMIN_CONFIRMED] = time.time()
    request.session.set_expiry(ADMIN_SESSION_AGE)


def admin_confirmed(request):
    """Подтверждён ли пароль недавно. Каждое действие в админке продлевает срок."""
    stamp = request.session.get(ADMIN_CONFIRMED)
    now = time.time()
    if not isinstance(stamp, (int, float)) or now - stamp > ADMIN_IDLE:
        return False
    if now - stamp > 60:
        # Не чаще раза в минуту: иначе сессия записывалась бы на каждый запрос
        request.session[ADMIN_CONFIRMED] = now
    return True


def client_ip(request):
    """Адрес посетителя.

    За своим nginx настоящий адрес — последний в X-Forwarded-For: его
    дописывает сам nginx. Всё, что левее, прислал клиент, и подделать это
    может кто угодно. Брать первый адрес — значит позволить обходить
    ограничение попыток, меняя заголовок на каждом запросе.
    """
    address = request.META.get("REMOTE_ADDR", "")
    if getattr(settings, "TRUST_PROXY", False):
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        parts = [part.strip() for part in forwarded.split(",") if part.strip()]
        if parts:
            address = parts[-1]
    return _network(address) or "unknown"


def _network(address):
    """IPv6 считаем по сети /64: её целиком выдают одной машине, и счётчик по
    полному адресу обходился бы сменой адреса внутри сети."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address
    if ip.version == 6:
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network("%s/64" % ip, strict=False))
    return str(ip)


def login_user_key(username):
    """Ключ счётчика неудачных входов по логину.

    Общий для админки и входа на сайте (main/views.py): иначе пароль
    сотрудника можно было бы перебирать вдвое дольше, чередуя две формы.
    """
    username = (username or "").strip().lower()
    if not username:
        return None
    # Логин хешируем: в ключ кеша не должны попадать произвольные символы
    digest = hashlib.sha256(username.encode("utf-8")).hexdigest()[:32]
    return "admin-login-user:%s" % digest


def _login_keys(request):
    ip_key = "admin-login-ip:%s" % client_ip(request)
    return ip_key, login_user_key(request.POST.get("username"))


class ShopAdminSite(admin.AdminSite):
    site_header = "GOLDENTOMORROW"
    site_title = "GOLDENTOMORROW"
    index_title = "Управление магазином"
    # «Открыть сайт» в шапке панели: посмотреть, как правка выглядит на витрине
    site_url = "/"

    def has_permission(self, request):
        return super().has_permission(request) and admin_confirmed(request)

    def get_urls(self):
        return [
            path("keepalive/", self.admin_view(self.keepalive), name="keepalive"),
            # Свой адрес выхода, без проверки подтверждения. Стандартный идёт
            # через admin_view: когда панель закрылась по простою, «Выйти»
            # отправляло на страницу пароля, а сессия сайта оставалась жива —
            # кабинет был открыт следующему, кто сядет за компьютер.
            # Выход — только POST и с ключом формы (LogoutView).
            path("logout/", self.logout, name="logout"),
            # Закрытые файлы — документы о вручении заказа (main/storage.py)
            path("private/<path:name>", self.admin_view(self.private_file), name="private_file"),
            *super().get_urls(),
        ]

    def private_file(self, request, name):
        """Закрытый файл — только сотруднику, который видит заказы."""
        if not request.user.has_perm("main.view_order"):
            raise PermissionDenied
        from .storage import serve

        return serve(name)

    def keepalive(self, request):
        """Сюда стучится страница панели, пока на ней работают, и перед отправкой формы.

        Сам запрос продлевает подтверждение (admin_view → has_permission →
        admin_confirmed). Если панель уже закрылась, admin_view ответит
        переадресацией на вход — по ней скрипт и понимает, что форму сейчас
        отправлять нельзя: набранное пропало бы.

        В ответе — свежий ключ формы: после повторного входа в соседней
        вкладке старый ключ на странице уже не годится.
        """
        return JsonResponse({"csrf": get_token(request)})

    def login(self, request, extra_context=None):
        user = request.user
        if (request.method == "GET" and user.is_active and user.is_staff
                and not admin_confirmed(request)):
            # Сотрудник уже вошёл на сайте — ему нужен только пароль, а не
            # форма с логином и непонятным «нет доступа»
            target = reverse("shop:admin_enter")
            nxt = request.GET.get("next")
            return redirect(target + ("?" + urlencode({"next": nxt}) if nxt else ""))

        ip_key, user_key = _login_keys(request)

        blocked = cache.get(ip_key, 0) >= LOGIN_LIMIT_IP or (
            user_key is not None and cache.get(user_key, 0) >= LOGIN_LIMIT_USER
        )
        # Отправку формы закрываем всем, даже с чужой сессией покупателя: иначе
        # достаточно зарегистрироваться на сайте, чтобы перебирать пароли без предела
        if blocked and (request.method == "POST" or not self.has_permission(request)):
            if request.method == "POST":
                событие("LOGIN_BLOCKED", адрес=client_ip(request),
                        логин=request.POST.get("username") or "-")
            context = dict(
                self.each_context(request),
                title="Вход временно закрыт",
                minutes=LOGIN_WINDOW // 60,
            )
            return TemplateResponse(request, "admin/login_blocked.html", context, status=429)

        response = super().login(request, extra_context)

        if request.method == "POST":
            user = request.user
            if user.is_authenticated and user.is_active and user.is_staff:
                cache.delete_many([key for key in (ip_key, user_key) if key])
                # Пароль верен; дальше — код из приложения (main/two_factor.py).
                # Куда вести потом — адрес, который проверил и выбрал Django
                from .two_factor import password_passed

                nxt = getattr(response, "url", "") or reverse("admin:index")
                if not nxt.startswith(reverse("admin:index")):
                    nxt = reverse("admin:index")
                return password_passed(request, nxt)
            else:
                for key in (ip_key, user_key):
                    if key:
                        cache.set(key, cache.get(key, 0) + 1, LOGIN_WINDOW)
                событие("LOGIN_FAILED", адрес=client_ip(request),
                        логин=request.POST.get("username") or "-")
        return response

    def index(self, request, extra_context=None):
        """Главная: кнопки действий, счётчики и последние изменённые товары."""
        extra = {}
        if request.user.has_perm("main.view_product"):
            from .models import Product

            products = Product.objects.all()
            stats = products.aggregate(
                total=Count("id"),
                published=Count("id", filter=Q(is_published=True)),
                drafts=Count("id", filter=Q(is_published=False)),
            )
            stats["no_photos"] = products.filter(photos__isnull=True).count()
            # Закончились: размеры заведены, но у всех остаток ноль
            stats["sold_out"] = (
                products.annotate(size_count=Count("sizes"), stock_total=Sum("sizes__stock"))
                .filter(size_count__gt=0, stock_total=0)
                .count()
            )
            extra["shop_stats"] = stats
            extra["recent_products"] = (
                products.prefetch_related("photos").order_by("-updated_at")[:8]
            )
        from .models import Order, ReturnRequest, ShopSettings, SupportTicket

        if request.user.has_perm("main.view_order"):
            extra["new_orders"] = Order.objects.filter(status=Order.Status.NEW).count()
        if request.user.has_perm("main.view_returnrequest"):
            extra["new_returns"] = ReturnRequest.objects.filter(
                status=ReturnRequest.Status.NEW).count()
            # Вышел срок из оферты: ответить — 5 рабочих дней, вернуть деньги — 10
            extra["overdue_returns"] = sum(
                1 for заявка in ReturnRequest.objects.exclude(
                    status__in=ReturnRequest.ОКОНЧАТЕЛЬНЫЕ) if заявка.overdue())
        if request.user.has_perm("main.view_supportticket"):
            extra["new_tickets"] = SupportTicket.objects.filter(
                status=SupportTicket.Status.NEW).count()
            открытые = SupportTicket.objects.exclude(
                status__in=(SupportTicket.Status.RESOLVED, SupportTicket.Status.CLOSED))
            extra["open_tickets"] = открытые.count()
            extra["overdue_tickets"] = sum(1 for обращение in открытые if обращение.overdue)
        # Без почты заказы приходят молча: ни письма, ни звонка — пока кто-то
        # случайно не откроет список
        extra["no_orders_email"] = not ShopSettings.get().orders_email
        extra.update(extra_context or {})
        return super().index(request, extra)
