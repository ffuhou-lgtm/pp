# -*- coding: utf-8 -*-
"""
Настройки демо-версии проекта gd (SQLite).

Всё, что отличается между рабочей машиной и сервером, берётся из .env:
режим отладки, адреса сайта, пароль базы, путь к админке. Образец ключей —
.env.example; сам .env в репозиторий не попадает.

По умолчанию настройки боевые: DEBUG выключен. Забыть включить отладку на
своей машине — неудобство, а забыть выключить на сервере — дыра.

Отличия демо-копии от рабочего проекта: база данных — встроенная SQLite
(файл db.sqlite3), а не PostgreSQL; остальной код и оформление те же.
"""

import os
from pathlib import Path
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured
from django.utils.csp import CSP
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# Путь к .env явный: без него python-dotenv ищет файл от текущей папки,
# и при запуске из другого места настройки молча не подхватываются.
load_dotenv(BASE_DIR / ".env")


def env_bool(name, default=False):
    """Да/нет из .env: 1, true, yes, on — да; всё прочее — нет."""
    value = os.getenv(name)
    if value is None or not value.strip():
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def env_list(name):
    """Список через запятую: «a.ru, www.a.ru» → ["a.ru", "www.a.ru"]."""
    return [part.strip() for part in os.getenv(name, "").split(",") if part.strip()]


# --- Основное ----------------------------------------------------------------
SECRET_KEY = os.getenv("SECRET_KEY", "")
if not SECRET_KEY:
    raise ImproperlyConfigured(
        "В .env нет SECRET_KEY. Сгенерируйте ключ командой\n"
        "  python -c \"from django.core.management.utils import "
        "get_random_secret_key as k; print(k())\"\n"
        "и впишите его в .env."
    )

DEBUG = env_bool("DEBUG", False)

ALLOWED_HOSTS = env_list("ALLOWED_HOSTS")
if DEBUG and not ALLOWED_HOSTS:
    ALLOWED_HOSTS = ["localhost", "127.0.0.1"]

CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS")

# Админка не по /admin/: этот адрес боты перебирают первым делом.
# На сервере впишите в .env что-нибудь неочевидное.
ADMIN_URL = (os.getenv("ADMIN_URL") or "admin").strip().strip("/") or "admin"
ADMIN_URL += "/"

# X-Forwarded-For можно верить только за своим прокси: заголовок
# подделывается кем угодно. Включайте, когда перед Django встанет nginx.
TRUST_PROXY = env_bool("TRUST_PROXY", False)


# --- Приложения --------------------------------------------------------------
INSTALLED_APPS = [
    # Стандартная админка, но со своим сайтом: ограничение попыток входа
    # и главная с кнопками. См. main/apps.py и main/admin_site.py.
    "main.apps.ShopAdminConfig",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Карта сайта для поисковиков — main/sitemaps.py
    "django.contrib.sitemaps",

    "main.apps.MainConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # Политика безопасности содержимого — SECURE_CSP ниже
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Кабинет, вход и оформление заказа браузер не хранит (main/middleware.py)
    "main.middleware.PrivatePagesMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "gd.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        # Своя папка шаблонов стоит первой: так главная и форма товара в
        # админке заменяют стандартные независимо от порядка приложений.
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                # Меню, подборка в панели поиска, счётчик корзины
                "main.context_processors.shop",
            ],
        },
    },
]

WSGI_APPLICATION = "gd.wsgi.application"


# --- База данных -------------------------------------------------------------
# Демо-копия работает на встроенной SQLite: отдельный сервер базы не нужен,
# все данные лежат в файле db.sqlite3 рядом с manage.py. В рабочем проекте
# была PostgreSQL — код приложения от этого не зависит.
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
        # Каждый запрос — одна транзакция: упало посередине — в базе ничего
        # не записалось наполовину.
        "ATOMIC_REQUESTS": True,
        # Если файл занят другим запросом, подождать до 20 секунд, а не падать
        # с ошибкой «database is locked».
        "OPTIONS": {"timeout": 20},
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Общий кеш для всех рабочих процессов: в нём счётчики попыток входа и лимиты
# форм. Кеш в памяти у каждого процесса свой, и при трёх процессах gunicorn
# перебирать пароли можно было бы втрое дольше. Кеш в базе, а не в файлах:
# файловый на 300 записях стирает случайную треть, а с ней и действующие
# блокировки; база сначала убирает истёкшие. Таблицу заводит миграция main.0015.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "gd_cache",
        "OPTIONS": {"MAX_ENTRIES": 100_000},
    }
}


# --- Пароли ------------------------------------------------------------------
# Argon2 первым: он стоит перебору дороже, чем принятый по умолчанию PBKDF2.
# Остальные оставлены, чтобы старые хеши продолжали проверяться.
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
    "django.contrib.auth.hashers.ScryptPasswordHasher",
]

# В админку входят с правом менять весь каталог — пароль не короче 10 знаков.
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    # Не короче 6 знаков у покупателя и 10 у сотрудника (main/validators.py)
    {"NAME": "main.validators.ДлинаПароля", "OPTIONS": {"покупатель": 6, "сотрудник": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]


# --- Язык и время ------------------------------------------------------------
LANGUAGE_CODE = "ru"
TIME_ZONE = "Europe/Moscow"
USE_I18N = True
USE_TZ = True


# --- Файлы -------------------------------------------------------------------
STATIC_URL = "/static/"
# Сюда collectstatic собирает статику для nginx. Имя staticfiles, а не
# static: папка static — это исходники (стили админки, ассеты сайта).
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

# Файлы с персональными данными (документы о вручении заказа): nginx их не
# раздаёт, открываются только через панель — main/storage.py
PRIVATE_ROOT = BASE_DIR / "private"

# Тело запроса без файлов: защита от «залью гигабайт в форму». Сами
# фотографии идут отдельным потоком и проверяются в main/validators.py.
DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
# Файл крупнее 2.5 МБ пишется во временный файл, а не держится в памяти:
# пачка из тридцати снимков с телефона иначе съела бы полгигабайта.
FILE_UPLOAD_MAX_MEMORY_SIZE = 2_500_000

# Загруженные файлы не должны быть исполняемыми
FILE_UPLOAD_PERMISSIONS = 0o644

# AVIF и WebP к фотографиям собираются в фоне после сохранения, а не в
# запросе. Замер: ~2.4 с на фото; двадцать фото держали бы запрос дольше,
# чем сервер его ждёт. Подробности — main/signals.py. В тестах False.
PHOTO_VARIANTS_IN_BACKGROUND = True


# --- Безопасность ------------------------------------------------------------
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
# DENY: страницы нельзя встроить в чужой iframe — это закрывает кликджекинг.
# Окно «＋» у категории в админке открывается отдельным окном браузера,
# а не во фрейме, поэтому DENY ему не мешает.
X_FRAME_OPTIONS = "DENY"

# Политика безопасности содержимого: браузер выполняет скрипты и стили
# только с нашего адреса. Даже если в описание товара как-то попадёт
# <script>, он не запустится. Та же политика, с которой Django проверяет
# свою админку (django/contrib/admin/tests.py). Кроме своих файлов:
# - blob: — превью фото, выбранных для загрузки, но ещё не отправленных;
# - frame-src yandex.ru — Яндекс Карта на странице «Офис». Это готовый
#   виджет во фрейме: его скрипты живут внутри фрейма и к нашей странице
#   доступа не имеют, поэтому script-src остаётся только своим.
SECURE_CSP = {
    "default-src": [CSP.NONE],
    "script-src": [CSP.SELF],
    "style-src": [CSP.SELF],
    "img-src": [CSP.SELF, "blob:"],
    "font-src": [CSP.SELF],
    # Ролик-заставка на главной и ролики коллекций лежат в своей статике
    "media-src": [CSP.SELF],
    "manifest-src": [CSP.SELF],
    "connect-src": [CSP.SELF],
    "frame-src": ["https://yandex.ru"],
    "form-action": [CSP.SELF],
    "frame-ancestors": [CSP.NONE],
    "base-uri": [CSP.NONE],
}

SESSION_COOKIE_AGE = 60 * 60 * 24 * 7   # неделя вместо двух
SESSION_COOKIE_HTTPONLY = True          # сессию не должен читать JS
SESSION_COOKIE_SAMESITE = "Lax"         # закрывает классический CSRF
CSRF_COOKIE_SAMESITE = "Lax"
# Отказ CSRF на входе и регистрации не тупик, а повтор формы (main/views.py)
CSRF_FAILURE_VIEW = "main.views.csrf_failure"
CSRF_COOKIE_HTTPONLY = True             # токен берётся из формы, скриптам кука не нужна

# Вход покупателей на сайте (main/views.py). Закрытые страницы кабинета
# отправляют на вход и возвращают обратно после него.
LOGIN_URL = "shop:login"
LOGIN_REDIRECT_URL = "shop:account"
LOGOUT_REDIRECT_URL = "shop:home"
# Ссылка из письма о сбросе пароля действует 2 часа (в Django по умолчанию — 3 дня)
PASSWORD_RESET_TIMEOUT = 2 * 60 * 60

if not DEBUG:
    # Включаем, только когда сертификат уже работает: с включённым HSTS
    # браузер откажется ходить по http, и откатиться раньше срока нельзя.
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", True)
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    # В список предзагрузки HSTS браузеров сайт не отправляем: выйти из
    # него — месяцы. Решение за владельцем домена, когда сайт устоится.
    SECURE_HSTS_PRELOAD = False
    SILENCED_SYSTEM_CHECKS = ["security.W021"]
    # За nginx Django не видит, что соединение защищённое, — это сообщает
    # заголовок от nginx. Верим ему, только когда прокси свой: иначе клиент
    # сам пришлёт «https» и Django сочтёт открытое соединение защищённым.
    if TRUST_PROXY:
        SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    # Версия в имени файла (site.3f9a0c1e.css): статику можно отдавать с
    # долгим кешем, а после выкладки браузер сразу возьмёт новую вёрстку.
    # Имена и опись составляет collectstatic.
    STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.ManifestStaticFilesStorage"},
    }


# --- Почта -------------------------------------------------------------------
# На рабочей машине письма печатаются в консоль. На сервере — через SMTP
# почтового сервиса, данные ящика в .env. Консоль на сервере означала бы,
# что письма молча не уходят; check --deploy такое не пропускает.
if DEBUG:
    # Демо-копия: письма печатаются в консоль и сохраняются в logs/mail,
    # чтобы код подтверждения регистрации можно было прочитать без почты.
    MAILERS = {
        "default": {
            "BACKEND": "main.demo_mail.EmailBackend",
            "OPTIONS": {"file_path": str(BASE_DIR / "logs" / "mail")},
        },
    }
else:
    MAILERS = {
        "default": {
            "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
            "OPTIONS": {
                "host": os.getenv("EMAIL_HOST", ""),
                "port": int(os.getenv("EMAIL_PORT") or 465),
                "username": os.getenv("EMAIL_HOST_USER", ""),
                "password": os.getenv("EMAIL_HOST_PASSWORD", ""),
                "use_ssl": env_bool("EMAIL_USE_SSL", True),
                "use_tls": env_bool("EMAIL_USE_TLS", False),
                "timeout": 15,
            },
        },
    }

DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL") or "noreply@localhost"
SERVER_EMAIL = DEFAULT_FROM_EMAIL

# Куда слать еженедельную сводку о попытках взлома (deploy/security-report.sh,
# manage.py send_report). Пусто — сводка только сохраняется на сервере.
SECURITY_REPORT_TO = env_list("SECURITY_REPORT_TO")

# Куда слать письмо, когда на сайте ошибка (main/error_mail.py): сразу, а не
# в недельной сводке. Пусто — ошибки только в logs/app.log.
ERROR_REPORT_TO = env_list("ERROR_REPORT_TO")

# Вход в панель в два шага: пароль и код из приложения на телефоне
# (main/two_factor.py). Выключать только на крайний случай — потерян доступ.
ADMIN_2FA = env_bool("ADMIN_2FA", True)

# Онлайн-оплата картой и через СБП (банк «Авангард»). Пока выключена,
# страница «Оплата» говорит, что она скоро появится.
ONLINE_PAYMENT = env_bool("ONLINE_PAYMENT", False)
# Кнопка СБП отдельным выключателем: у неё нет тестового режима
ONLINE_PAYMENT_SBP = env_bool("ONLINE_PAYMENT_SBP", True)

# Подключение к банку (main/avangard.py). Вписывает deploy/set-payment.sh;
# секреты — только здесь, в .env, не в базе и не в git. Порядок работы — PAYMENTS.md.
AVANGARD_URL = (os.getenv("AVANGARD_URL") or "https://pay.techsitea.ru/v5_iacq").rstrip("/")
AVANGARD_SHOP_ID = (os.getenv("AVANGARD_SHOP_ID") or "").strip()
AVANGARD_PASSWORD = (os.getenv("AVANGARD_PASSWORD") or "").strip()
AVANGARD_AV_SIGN = (os.getenv("AVANGARD_AV_SIGN") or "").strip()
# Передавать банку строки чека: включить, когда банк настроит онлайн-кассу
AVANGARD_FISCAL = env_bool("AVANGARD_FISCAL", False)
# С каких адресов банк шлёт уведомления (адреса и подсети через запятую).
# Пусто — принимаем с любых: защищают подпись и контрольный запрос к банку.
AVANGARD_NOTIFY_IPS = env_list("AVANGARD_NOTIFY_IPS")
# Максимальная сумма одной оплаты в рублях, если банк её назовёт. 0 — без предела
AVANGARD_MAX_RUB = int(os.getenv("AVANGARD_MAX_RUB") or 0)
if AVANGARD_SHOP_ID:
    # Кнопка оплаты — форма на нашем сайте, а её ответ ведёт на страницу банка.
    # Браузер сверяет с form-action и такую переадресацию
    SECURE_CSP["form-action"].append("https://" + urlsplit(AVANGARD_URL).netloc)


# --- Записи о сбоях ----------------------------------------------------------
# Пишем в файл рядом с проектом, а ошибки уровня ERROR ещё и письмом на
# ERROR_REPORT_TO (main/error_mail.py). Стандартные письма Django на ADMINS не
# используем: они кладут в письмо всю форму запроса с данными покупателя.
LOG_DIR = BASE_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "full": {"format": "{asctime} {levelname} {name} {message}", "style": "{"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "full"},
        "file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": LOG_DIR / "app.log",
            "maxBytes": 5 * 1024 * 1024,
            "backupCount": 5,
            "encoding": "utf-8",
            "formatter": "full",
        },
        "mail": {"()": "main.error_mail.ErrorMailHandler"},
        # События безопасности для еженедельной сводки (manage.py security_report):
        # неудачные входы, блокировки, отказы CSRF, превышение частых запросов.
        # Отдельный файл, чтобы сводка не тонула в обычных записях app.log.
        "security": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": LOG_DIR / "security.log",
            "maxBytes": 5 * 1024 * 1024,
            "backupCount": 5,
            "encoding": "utf-8",
            "formatter": "full",
        },
    },
    "root": {"handlers": ["console", "file", "mail"], "level": "INFO"},
    "loggers": {
        # Пятисотки и необработанные исключения
        "django.request": {"handlers": ["console", "file", "mail"], "level": "WARNING",
                           "propagate": False},
        # Отказы защиты от подделки запросов: если их много, что-то
        # настроено неверно — или кто-то пробует
        "django.security": {"handlers": ["console", "file"], "level": "WARNING", "propagate": False},
        # События безопасности сайта — только в logs/security.log (main/security_log.py)
        "main.security": {"handlers": ["security"], "level": "INFO", "propagate": False},
    },
}
