# -*- coding: utf-8 -*-
"""
Склейка стилей и скриптов витрины.

    python manage.py build_assets          # пересобрать
    python manage.py build_assets --check  # только проверить, что собрано свежее

Исходники лежат россыпью в static/css и static/js — так их удобно править.
Браузеру отдаём два файла: css/site.css и js/site.js. Имена постоянные:
версию в имя на сервере добавляет
collectstatic (ManifestStaticFilesStorage), поэтому после выкладки браузер
не держит в кеше старую вёрстку.

После правки в static/css или static/js пересоберите — иначе сайт покажет
старое. Если забыть, об этом скажет тест test_связки_собраны.
"""

import posixpath
import re

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

CSS_SITE = [
    "css/base/fonts.css",
    "css/base/reset.css",
    "css/base/tokens.css",
    "css/base/typography.css",
    "css/layout/shell.css",
    "css/layout/masthead.css",
    "css/layout/colophon.css",
    "css/components/button.css",
    "css/components/form.css",
    "css/components/lookcard.css",
    "css/components/drawer.css",
    "css/components/panel.css",
    "css/components/stage.css",
    "css/components/viewer.css",
    "css/components/paylogos.css",
    "css/pages/shop.css",
    "css/pages/editorial.css",
    "css/pages/checkout.css",
    # Последним: классы вместо атрибутов style, которые запрещает CSP
    "css/base/utilities.css",
]

JS_SITE = [
    "js/modules/drawer.js",
    "js/modules/search.js",
    "js/modules/lookcard.js",
    "js/modules/masthead.js",
    "js/modules/film.js",
    "js/modules/store.js",
    "js/main.js",
    "js/modules/catalog.js",
    "js/modules/accordion.js",
    "js/modules/dropdown.js",
    "js/modules/checkout.js",
    "js/modules/autosubmit.js",
    "js/modules/orderpicks.js",
    "js/modules/reveal.js",
    "js/modules/clip.js",
    "js/modules/product.js",
    "js/modules/viewer.js",
    "js/modules/freshtoken.js",
]

BUNDLES = {
    "css/site.css": CSS_SITE,
    "js/site.js": JS_SITE,
}

URL_IN_CSS = re.compile(r"url\(\s*([^)]+?)\s*\)")


def rebase_urls(css, src_rel, out_rel):
    """Переписывает относительные url() под новое место файла."""
    src_dir = posixpath.dirname(src_rel)
    out_dir = posixpath.dirname(out_rel)

    def fix(match):
        raw = match.group(1).strip().strip("\"'")
        if raw.startswith(("http:", "https:", "data:", "//", "/", "#")):
            return match.group(0)
        target = posixpath.normpath(posixpath.join(src_dir, raw))
        return "url(%s)" % posixpath.relpath(target, out_dir)

    return URL_IN_CSS.sub(fix, css)


def build(out_rel, sources):
    root = settings.BASE_DIR / "static"
    parts = []
    for rel in sources:
        text = (root / rel).read_text(encoding="utf-8")
        if out_rel.endswith(".css"):
            text = rebase_urls(text, rel, out_rel)
        parts.append("/* %s */\n%s" % (rel, text.strip()))
    return "\n\n".join(parts) + "\n"


class Command(BaseCommand):
    help = "Склеивает стили и скрипты витрины в static/css/site.css и static/js/site.js"

    def add_arguments(self, parser):
        parser.add_argument("--check", action="store_true",
                            help="ничего не записывать, только проверить, что связки свежие")

    def handle(self, *args, check=False, **options):
        устарели = []
        for out_rel, sources in BUNDLES.items():
            body = build(out_rel, sources)
            path = settings.BASE_DIR / "static" / out_rel
            if path.exists() and path.read_text(encoding="utf-8") == body:
                continue
            if check:
                устарели.append(out_rel)
                continue
            path.write_text(body, encoding="utf-8", newline="\n")
            self.stdout.write("собрано: %s" % out_rel)
        if устарели:
            raise CommandError("Связки устарели, запустите build_assets: " + ", ".join(устарели))
        if check:
            self.stdout.write("Связки свежие.")
