# -*- coding: utf-8 -*-
"""
Проверки перед выкладкой на сервер.

    DEBUG=0 python manage.py check --deploy

Встроенная проверка Django про ключ только предупреждает — и боевой сайт
спокойно запустится с ключом, который сгенерировал startproject и который
лежит у всех, кто видел проект. Здесь это ошибка: с ошибкой --deploy не
пройдёт, и незамеченной она не останется.
"""

from django.conf import settings
from django.core.checks import Error, Tags, Warning, register


@register(Tags.security, deploy=True)
def check_production_settings(app_configs, **kwargs):
    problems = []

    key = settings.SECRET_KEY or ""
    if key.startswith("django-insecure-") or len(key) < 50 or len(set(key)) < 5:
        problems.append(Error(
            "SECRET_KEY взят из разработки или слишком простой.",
            hint="Для сервера сгенерируйте новый: python -c \"from "
                 "django.core.management.utils import get_random_secret_key as k; "
                 "print(k())\" — и впишите в .env на сервере. Этим ключом "
                 "подписываются сессии и сброс паролей.",
            id="main.E001",
        ))

    if settings.ADMIN_URL.strip("/") == "admin":
        problems.append(Error(
            "Админка открывается по стандартному адресу /admin/.",
            hint="Задайте в .env на сервере ADMIN_URL с неочевидным путём — "
                 "этот адрес боты перебирают первым делом.",
            id="main.E002",
        ))

    if settings.ONLINE_PAYMENT and not (settings.AVANGARD_SHOP_ID and settings.AVANGARD_PASSWORD
                                        and settings.AVANGARD_AV_SIGN):
        problems.append(Error(
            "ONLINE_PAYMENT включён, а доступов банка в .env нет.",
            hint="Впишите их: bash /srv/gd/deploy/set-payment.sh (см. PAYMENTS.md).",
            id="main.E003",
        ))

    if settings.ONLINE_PAYMENT and not settings.AVANGARD_FISCAL:
        problems.append(Warning(
            "Онлайн-оплата включена, а строки чека банку не передаются.",
            hint="По 54-ФЗ на каждую оплату нужен кассовый чек. Когда банк подключит "
                 "онлайн-кассу: bash /srv/gd/deploy/set-payment.sh fiscal-on",
            id="main.W002",
        ))

    if not getattr(settings, "TRUST_PROXY", False):
        problems.append(Warning(
            "TRUST_PROXY выключен.",
            hint="За nginx все запросы приходят с адреса 127.0.0.1, и "
                 "ограничение попыток входа станет общим на всех: восемь "
                 "чужих ошибок закроют вход и вам. Включите TRUST_PROXY=1, "
                 "когда перед Django стоит свой nginx.",
            id="main.W001",
        ))

    return problems
