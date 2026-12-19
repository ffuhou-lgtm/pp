# -*- coding: utf-8 -*-
"""
Адреса проекта.

Админка — по пути из ADMIN_URL в .env, а не по /admin/. Витрина — main/urls.py.
Карту сайта и robots.txt поисковики ищут в корне, поэтому они здесь.
"""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.sitemaps.views import sitemap
from django.urls import include, path

from main import views_seo
from main.sitemaps import SITEMAPS

urlpatterns = [
    path(settings.ADMIN_URL, admin.site.urls),
    path("robots.txt", views_seo.robots, name="robots"),
    path("sitemap.xml", sitemap, {"sitemaps": SITEMAPS},
         name="django.contrib.sitemaps.views.sitemap"),
    path("favicon.ico", views_seo.favicon, name="favicon"),
    path("", include("main.urls")),
]

# Фотографии на рабочей машине отдаёт сам Django. На сервере это делает
# nginx: Django для раздачи файлов медленный и не предназначен.
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
