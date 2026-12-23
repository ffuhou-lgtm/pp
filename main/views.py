# -*- coding: utf-8 -*-
"""
Страницы витрины.

Этап 1 переноса — всё, что только показывает: главная, каталог, коллекции,
товар, поиск, избранное, магазины и текстовые страницы. Корзина, оформление
и кабинет подключаются на этапе 2; до тех пор их адреса ведут на страницу
«Скоро» (main/urls.py), чтобы ссылки в шапке и меню не ломали сайт.
"""

import time

from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db.models import Count, Min, Q
from django.db.models.functions import Lower
from django.http import Http404, JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import Resolver404, resolve, reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.csrf import csrf_failure as django_csrf_failure
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from .admin_site import (ADMIN_SESSION_AGE, LOGIN_LIMIT_IP, LOGIN_LIMIT_USER, LOGIN_WINDOW,
                         admin_confirmed, client_ip, login_user_key)
from . import email_codes, seo, texts, two_factor
from .security_log import событие
from .forms import LoginForm, ProfileForm, RegisterForm, change_email, найти_по_почте
from .models import (Category, Collection, Color, DeliveryMethod, Product, ProductSize,
                     Profile, Store, default_banner_sources, yandex_widget_url)
from .throttle import limit_posts

SORTS = {
    "recommended": ("position", "-created_at"),
    "cheap": ("price",),
    "expensive": ("-price",),
    "new": ("-created_at",),
}

# Подписи выпадающего списка сортировки — в порядке макета
SORT_LABELS = (
    ("recommended", "Мы рекомендуем"),
    ("cheap", "Сначала дешёвые"),
    ("expensive", "Сначала дорогие"),
    ("new", "Новинки"),
)

def as_int(value, default=0):
    """Число из адреса. Всё, что приходит от клиента, — строка неизвестного
    содержания: голый int() на «абв» уронил бы страницу."""
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def published():
    return (Product.objects.filter(is_published=True)
            .select_related("category")
            .prefetch_related("sizes", "photos"))


def _facets(request, base):
    """Окно фильтров: цена, цвет, размер, материал.

    Счётчики берутся из выборки до фильтров — по разделу или запросу, — иначе,
    отметив один цвет, человек видел бы у остальных ноль и решил бы, что их нет.
    """
    цвета_выбраны = request.GET.getlist("color")
    размеры_выбраны = request.GET.getlist("size")
    материалы_выбраны = request.GET.getlist("material")
    цена_от = as_int(request.GET.get("price-min"))
    цена_до = as_int(request.GET.get("price-max"))

    выборка = base
    if цвета_выбраны:
        выборка = выборка.filter(color__slug__in=цвета_выбраны)
    if размеры_выбраны:
        # Размер, которого нет в наличии, не значит, что вещь можно купить
        выборка = выборка.filter(sizes__label__in=размеры_выбраны, sizes__stock__gt=0).distinct()
    if материалы_выбраны:
        выборка = выборка.filter(material__in=материалы_выбраны)
    if цена_от > 0:
        выборка = выборка.filter(price__gte=цена_от)
    if цена_до > 0:
        выборка = выборка.filter(price__lte=цена_до)

    # Подзапрос, а не список: PostgreSQL посчитает сам, без выгрузки всех id
    свои = base.values("pk")

    цвета = (Color.objects
             .annotate(total=Count("products", filter=Q(products__in=свои), distinct=True))
             .filter(total__gt=0).order_by("position", "name"))

    размеры = (ProductSize.objects
               .filter(product__in=свои, stock__gt=0)
               .values("label")
               .annotate(total=Count("product", distinct=True), порядок=Min("position"))
               .order_by("порядок", "label"))

    материалы = (base.exclude(material="")
                 .values("material")
                 .annotate(total=Count("pk", distinct=True))
                 .order_by("material"))

    сколько = (len(цвета_выбраны) + len(размеры_выбраны) + len(материалы_выбраны)
               + (1 if цена_от > 0 else 0) + (1 if цена_до > 0 else 0))

    return выборка, {
        "facet_colors": цвета,
        "facet_sizes": размеры,
        "facet_materials": материалы,
        "picked_colors": цвета_выбраны,
        "picked_sizes": размеры_выбраны,
        "picked_materials": материалы_выбраны,
        "price_min": цена_от or "",
        "price_max": цена_до or "",
        "filters_on": сколько,
    }


def _grid(request, queryset, **extra):
    """Общая логика витрины: раздел, поиск, фильтры, сортировка."""
    # Ярлыки разделов считаем по тому, что открыто (весь каталог или одна
    # коллекция), до любых фильтров: ярлык раздела, в котором у этой
    # коллекции нет ни одной вещи, вёл бы на пустую страницу
    база = queryset
    category = request.GET.get("category", "all")
    if category != "all":
        queryset = queryset.filter(category__slug=category)

    query = (request.GET.get("q") or "").strip()
    if query:
        needle = query.lower()
        queryset = queryset.annotate(
            _name=Lower("name"), _article=Lower("article")
        ).filter(Q(_name__contains=needle) | Q(_article__contains=needle))

    queryset, facets = _facets(request, queryset)

    sort = request.GET.get("sort", "recommended")
    queryset = queryset.order_by(*SORTS.get(sort, SORTS["recommended"]))

    context = {
        "products": queryset,
        "categories": Category.objects.filter(products__in=база.values("pk")).distinct(),
        "active_category": category,
        # Куда ведут ярлыки разделов. Пусто — остаёмся на этой же странице
        "tag_url": "",
        "active_sort": sort,
        "sorts": SORT_LABELS,
        "sort_label": dict(SORT_LABELS).get(sort, "Мы рекомендуем"),
        "query": query,
        "total": queryset.count(),
    }
    context.update(facets)
    context.update(extra)
    return context


def home(request):
    """Главная: три блока коллекций, между ними кадр-разделитель и факты."""
    products = published()
    # Заголовки блоков — из «Текстов сайта» (home_new_title и другие)
    тексты = texts.for_request(request)
    план = (
        ("new", 4, False, False),
        ("women", 4, True, False),
        ("men", 3, False, True),
    )
    blocks = []
    якорь = True
    for slug, columns, plate, facts in план:
        подборка = products.filter(collections__slug=slug)
        items = list(подборка[:columns])
        # Кадр с вышивкой и факты стоят на своих местах, даже если в
        # коллекции пока нет товаров: каталог заводят с нуля, и без этого
        # главная теряла их вместе с пустым блоком
        block = {"items": items, "plate_before": plate, "facts_before": facts}
        if items:
            block.update({
                "eyebrow": тексты["home_%s_eyebrow" % slug],
                "title": тексты["home_%s_title" % slug], "columns": columns,
                "total": подборка.count(), "anchor": якорь,
                "href": reverse("shop:collection", args=[slug]),
            })
            якорь = False
        blocks.append(block)

    # Заставка играет при каждом заходе на главную; ждать её не нужно —
    # «Пропустить» и любая прокрутка сразу открывают страницу (film.js)
    return render(request, "shop/home.html", {
        "blocks": blocks, "masthead_mod": "masthead--over",
    })


def catalog(request):
    return render(request, "shop/catalog.html", _grid(
        request, published(), title="Каталог", eyebrow="",
        banner=default_banner_sources(),
    ))


def collection(request, slug):
    obj = get_object_or_404(Collection, slug=slug)
    return render(request, "shop/catalog.html", _grid(
        request, published().filter(collections=obj),
        collection=obj, banner=obj.banner_sources,
        title=obj.title or obj.name, eyebrow=obj.eyebrow,
    ))


def search(request):
    """Поиск. Ярлыки разделов здесь уводят в каталог, а не сужают найденное:
    человек нажимает раздел, чтобы посмотреть раздел."""
    return render(request, "shop/search.html", _grid(
        request, published(), tag_url=reverse("shop:catalog")))


def product(request, slug):
    item = get_object_or_404(published(), slug=slug)
    related = published().filter(category=item.category).exclude(pk=item.pk)[:4]
    section, section_href = "Каталог", reverse("shop:catalog")
    first = item.collections.filter(slug__in=("women", "men")).first()
    if first:
        section = first.title or first.name
        section_href = first.get_absolute_url()
    return render(request, "shop/product.html", {
        "product": item,
        "related": related,
        "sizes": item.sizes.all(),
        "looks": item.looks,
        "videos": item.videos.all(),
        "schema": seo.product_schema(request, item),
        "section": section,
        "section_href": section_href,
    })


def wishlist(request):
    """Отложенное хранится в браузере: отдаём все товары, а нужные
    показывает static/js/modules/store.js."""
    return render(request, "shop/wishlist.html", _grid(request, published()))


def office(request):
    """Офис: адрес, как добраться и Яндекс Карта с меткой."""
    offices = list(Store.objects.all())
    return render(request, "shop/office.html", {
        "offices": offices, "map_widget": yandex_widget_url(offices),
    })


def delivery(request):
    """Доставка: способы, цены и сроки из админки."""
    return render(request, "shop/delivery.html", {
        "methods": DeliveryMethod.objects.filter(is_active=True),
    })


# --- Покупатели ------------------------------------------------------------------
# Пределы попыток входа — те же, что у админки (main/admin_site.py). Счётчик по
# логину общий с админкой, по адресу посетителя — свой.
SIGNUP_LIMIT = 5          # новых аккаунтов с одного адреса
SIGNUP_ATTEMPTS = 20      # отправок формы регистрации с одного адреса
SIGNUP_WINDOW = 60 * 60   # за час
EMAIL_CHANGE_TTL = 60 * 60   # сколько живёт начатая смена почты


def _next_url(request):
    """Куда вернуть после входа — только на страницу этого же сайта."""
    nxt = request.GET.get("next", "")
    if url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()},
                                       require_https=request.is_secure()):
        return nxt
    return None


def _count(key, window):
    cache.set(key, cache.get(key, 0) + 1, window)


def login_view(request):
    if request.user.is_authenticated:
        return redirect("shop:account")

    form = LoginForm(request, data=request.POST or None)
    if request.method == "POST":
        email = (request.POST.get("email") or "").strip().lower()
        найден = найти_по_почте(email)
        ip_key = "site-login-ip:%s" % client_ip(request)
        user_key = login_user_key(найден.username if найден else email)

        # В окно блокировки не пускаем и с верным паролем: иначе перебор
        # просто продолжился бы
        if cache.get(ip_key, 0) >= LOGIN_LIMIT_IP or (
                user_key and cache.get(user_key, 0) >= LOGIN_LIMIT_USER):
            messages.error(request, "Слишком много попыток входа. Попробуйте через %d минут."
                           % (LOGIN_WINDOW // 60))
            return render(request, "shop/account/login.html", {"form": LoginForm(request)},
                          status=429)

        if form.is_valid():
            cache.delete_many([key for key in (ip_key, user_key) if key])
            user = form.user
            login(request, user)
            if user.is_staff:
                # Сессия сотрудника — не дольше, чем при входе в админку: иначе
                # «Не выходить» на сайте продлевало бы доступ к админке на неделю
                request.session.set_expiry(ADMIN_SESSION_AGE)
            elif not form.cleaned_data["remember"]:
                request.session.set_expiry(0)
            return redirect(_next_url(request) or "shop:account")

        _count(ip_key, LOGIN_WINDOW)
        if user_key:
            _count(user_key, LOGIN_WINDOW)

    return render(request, "shop/account/login.html", {"form": form})


def register(request):
    if request.user.is_authenticated:
        return redirect("shop:account")

    form = RegisterForm(request.POST or None)
    if request.method == "POST":
        ip = client_ip(request)
        made_key, tries_key = "site-signup-ip:%s" % ip, "site-signup-try:%s" % ip
        if cache.get(made_key, 0) >= SIGNUP_LIMIT or cache.get(tries_key, 0) >= SIGNUP_ATTEMPTS:
            messages.error(request, "Слишком много регистраций с этого адреса. Попробуйте через час.")
            return render(request, "shop/account/register.html", {"form": RegisterForm()},
                          status=429)
        _count(tries_key, SIGNUP_WINDOW)
        if form.is_valid():
            # Аккаунт появится после кода из письма. Занятая почта получает
            # письмо «войдите», а страница отвечает одинаково
            email = form.cleaned_data["email"]
            email_codes.start(request, email_codes.REGISTER, email, form.pending(),
                              taken=найти_по_почте(email) is not None)
            return redirect("shop:register_confirm")

    return render(request, "shop/account/register.html", {"form": form})


def _confirm_page(request, purpose, back_url):
    """Общее у двух подтверждений: повторная отправка и страница с полем для кода."""
    data = email_codes.pending(request, purpose)
    context = {"email": data["email"], "purpose": purpose, "back_url": back_url,
               "minutes": email_codes.CODE_TTL // 60,
               "wait": email_codes.seconds_to_resend(request, purpose)}
    return render(request, "shop/account/confirm_email.html", context)


def _resend(request, purpose):
    if email_codes.resend(request, purpose):
        messages.success(request, "Отправили новый код. Прежний больше не действует.")
    else:
        messages.error(request, "Новый код можно запросить через %d с."
                       % email_codes.seconds_to_resend(request, purpose))


@limit_posts("register-confirm", 30, 15 * 60)
def register_confirm(request):
    if request.user.is_authenticated:
        return redirect("shop:account")
    purpose = email_codes.REGISTER
    if email_codes.pending(request, purpose) is None:
        return redirect("shop:register")

    if request.method == "POST":
        if "resend" in request.POST:
            _resend(request, purpose)
            return redirect("shop:register_confirm")
        data, error = email_codes.check(request, purpose, request.POST.get("code"))
        if error:
            messages.error(request, error)
            return redirect("shop:register_confirm")
        user = RegisterForm.create(data["email"], data["payload"])
        if user is None:
            # Человек уже доказал, что ящик его, — теперь сказать можно
            messages.error(request, "К этой почте уже привязан аккаунт. Войдите или восстановите пароль.")
            return redirect("shop:login")
        _count("site-signup-ip:%s" % client_ip(request), SIGNUP_WINDOW)
        login(request, user)
        messages.success(request, "Почта подтверждена, аккаунт создан")
        return redirect("shop:account")

    return _confirm_page(request, purpose, reverse("shop:register"))


@require_POST
def logout_view(request):
    """Выход только по POST: по ссылке его дёргали бы чужой страницей через <img>."""
    logout(request)
    messages.success(request, "Вы вышли из аккаунта")
    return redirect("shop:home")


@login_required
@limit_posts("profile", 10, 60 * 60)
def account_profile(request):
    profile, _ = Profile.objects.get_or_create(user=request.user)
    if request.method == "POST":
        # Неверные пароли считаем вместе со входом: иначе эта форма стала бы
        # способом перебирать пароль без предела
        key = login_user_key(request.user.username)
        form = ProfileForm(request.POST, user=request.user,
                           locked=cache.get(key, 0) >= LOGIN_LIMIT_USER)
        if not form.is_valid() and form.wrong_password:
            _count(key, LOGIN_WINDOW)
        if form.is_valid():
            form.save()
            new_email = form.new_email
            if new_email:
                занята = найти_по_почте(new_email)
                # password_ok и started проверяет account_email_confirm: смену,
                # начатую без пароля или давно, подтвердить нельзя
                email_codes.start(request, email_codes.CHANGE_EMAIL, new_email,
                                  {"user": request.user.pk, "password_ok": True,
                                   "started": time.time()},
                                  taken=занята is not None and занята.pk != request.user.pk)
                messages.success(request, "Сохранено. Новая почта заработает после кода из письма.")
                return redirect("shop:account_email_confirm")
            messages.success(request, "Сохранено")
            return redirect("shop:account_profile")
    else:
        form = ProfileForm(user=request.user, initial={
            "first_name": request.user.first_name,
            "last_name": request.user.last_name,
            "email": request.user.email,
            "phone": profile.phone,
            # В виде 1998-12-31: так значение понимает поле-календарь браузера
            "birthday": profile.birthday.isoformat() if profile.birthday else "",
        })
    return render(request, "shop/account/profile.html", {"form": form, "profile": profile})


@login_required
@limit_posts("email-confirm", 30, 15 * 60)
def account_email_confirm(request):
    purpose = email_codes.CHANGE_EMAIL
    pending = email_codes.pending(request, purpose)
    payload = pending["payload"] if pending else {}
    начата = payload.get("started")
    if (pending is None or payload.get("user") != request.user.pk
            # Пароль спрашивают в начале смены (ProfileForm). Запись без этой
            # отметки или старше часа не подтверждаем: её могли оставить в
            # сессии на чужом устройстве и вернуться к ней позже.
            or not payload.get("password_ok")
            or not isinstance(начата, (int, float)) or time.time() - начата > EMAIL_CHANGE_TTL):
        email_codes.forget(request, purpose)
        if pending is not None:
            messages.error(request, "Смена почты не завершена вовремя. Начните её заново.")
        return redirect("shop:account_profile")

    if request.method == "POST":
        if "resend" in request.POST:
            _resend(request, purpose)
            return redirect("shop:account_email_confirm")
        data, error = email_codes.check(request, purpose, request.POST.get("code"))
        if error:
            messages.error(request, error)
            return redirect("shop:account_email_confirm")
        прежняя = request.user.email
        if not change_email(request.user, data["email"]):
            messages.error(request, "К этой почте уже привязан другой аккаунт.")
            return redirect("shop:account_profile")
        if прежняя and прежняя.lower() != data["email"]:
            # Если почту сменил не владелец, прежний адрес хотя бы узнает об этом
            from . import mail
            from .models import ShopSettings

            mail.send_after_commit("Почта аккаунта изменена — GOLDENTOMORROW",
                                   "email/email_changed.txt", {}, [прежняя],
                                   reply_to=[ShopSettings.get().orders_email])
        messages.success(request, "Почта подтверждена и изменена")
        return redirect("shop:account_profile")

    return _confirm_page(request, purpose, reverse("shop:account_profile"))


@login_required
@limit_posts("admin-enter", 20, 15 * 60)
def admin_enter(request):
    """Кнопка «Панель управления»: пароль ещё раз — и в админку.

    Покупателю страница не существует (404): незачем подсказывать, что за
    ней что-то есть. Неудачные попытки считаются вместе со входом в админку.
    """
    user = request.user
    if not (user.is_active and user.is_staff):
        raise Http404
    nxt = two_factor.admin_next(request)

    if request.method == "GET" and admin_confirmed(request):
        # Панель в этой сессии уже открыта: пароль второй раз не спрашиваем
        return redirect(nxt)

    if request.method == "POST":
        ip_key = "admin-login-ip:%s" % client_ip(request)
        user_key = login_user_key(user.username)
        if cache.get(ip_key, 0) >= LOGIN_LIMIT_IP or cache.get(user_key, 0) >= LOGIN_LIMIT_USER:
            messages.error(request, "Слишком много попыток. Попробуйте через %d минут."
                           % (LOGIN_WINDOW // 60))
            return render(request, "shop/account/admin_enter.html",
                          {"next": nxt, "two_factor": two_factor.enabled()}, status=429)
        if user.check_password(request.POST.get("password") or ""):
            cache.delete_many([ip_key, user_key])
            # Дальше — код из приложения на телефоне (main/two_factor.py)
            return two_factor.password_passed(request, nxt)
        _count(ip_key, LOGIN_WINDOW)
        _count(user_key, LOGIN_WINDOW)
        messages.error(request, "Неверный пароль")

    return render(request, "shop/account/admin_enter.html",
                  {"next": nxt, "two_factor": two_factor.enabled()})


@require_POST
@login_required
def account_delete(request):
    """Удаление учётной записи — право покупателя по 152-ФЗ. Профиль уходит вместе с ней."""
    user = request.user
    if user.is_staff or user.is_superuser:
        messages.error(request, "Учётную запись сотрудника удаляют в админке.")
        return redirect("shop:account_profile")
    key = login_user_key(user.username)
    if cache.get(key, 0) >= LOGIN_LIMIT_USER or not user.check_password(request.POST.get("password") or ""):
        _count(key, LOGIN_WINDOW)
        messages.error(request, "Неверный пароль — аккаунт не удалён.")
        return redirect("shop:account_profile")
    logout(request)
    user.delete()
    messages.success(request, "Учётная запись удалена.")
    return redirect("shop:home")


# --- Защита форм от подделки (CSRF) ------------------------------------------------
# Формы, которые можно просто показать заново: GET по тому же адресу выводит
# ту же форму. На остальных отказ — прежняя страница «Форма устарела».
CSRF_RETRY = {"login", "register", "password_reset", "contacts"}


def csrf_failure(request, reason=""):
    """Отказ защиты от подделки запросов (CSRF_FAILURE_VIEW).

    Почти всегда это не атака: страница с формой пролежала в памяти браузера
    («Назад», восстановленная вкладка), а токен тем временем сменился —
    например, после входа или выхода. Раньше человек упирался в «Форма
    устарела» и не мог ни войти, ни зарегистрироваться.

    Теперь для входа, регистрации, сброса пароля и «Напишите нам» открываем
    ту же форму заново, уже со свежим токеном, и просим повторить. Отправка
    при этом не выполняется — защита не ослабевает.
    """
    try:
        match = resolve(request.path_info)
    except Resolver404:
        match = None
    if (request.method == "POST" and match is not None and match.namespace == "shop"
            and match.url_name in CSRF_RETRY):
        событие("CSRF_RETRY", путь=request.path_info, адрес=client_ip(request))
        messages.warning(request, "Страница успела устареть, поэтому форму пришлось обновить. "
                                  "Введите данные ещё раз — теперь всё получится.")
        return redirect(request.get_full_path())
    событие("CSRF_FAILED", путь=request.path_info, адрес=client_ip(request),
            причина=reason or "-")
    return django_csrf_failure(request, reason)


@never_cache
@require_GET
def csrf_token(request):
    """Свежий токен для форм на странице, показанной из памяти браузера.

    Его берёт static/js/modules/freshtoken.js. Прочитать ответ может только
    сам сайт: чужие страницы без разрешения CORS его не увидят.
    """
    return JsonResponse({"token": get_token(request)})

