# -*- coding: utf-8 -*-
"""
robots.txt и значок сайта.

Адрес админки в robots.txt не пишем: этот файл читают и боты, которые
ищут, куда постучаться паролями. Закрываем только то, чему в поиске не
место, — корзину, оформление, кабинет, поиск и избранное.

Host и Crawl-delay не пишем: Яндекс перестал их читать в 2018 году (главное
зеркало он берёт из переадресации, скорость обхода — из Вебмастера), Google
не читал никогда, а проверки robots.txt показывают на них предупреждения.
"""

from django.shortcuts import redirect, render
from django.templatetags.static import static
from django.urls import reverse


def robots(request):
    return render(request, "robots.txt", {
        "sitemap": request.build_absolute_uri(reverse("django.contrib.sitemaps.views.sitemap")),
    }, content_type="text/plain; charset=utf-8")


def favicon(request):
    """Браузеры и поисковики сами просят /favicon.ico — отдаём файл из статики."""
    return redirect(static("favicon.ico"), permanent=True)
