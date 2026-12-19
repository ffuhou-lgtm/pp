# -*- coding: utf-8 -*-
"""
Досборка вариантов фотографий и проверка, что файлы на месте.

    python manage.py build_variants          # только недостающие
    python manage.py build_variants --all    # пересобрать все

AVIF, WebP и копии на 560 px собираются в фоне после сохранения товара
(main/signals.py). Если сервер перезапустили посреди сборки, часть так и не
появится — эта команда их доделает. Заодно сообщает о фотографиях, чьих
файлов нет на диске: такие на сайте будут пустыми.

Запускать можно сколько угодно раз: готовое не пересобирается.
"""

import os

from django.core.management.base import BaseCommand

from main import images
from main.models import ProductPhoto


class Command(BaseCommand):
    help = "Собирает недостающие AVIF, WebP и копии 560 px для фотографий товаров"

    def add_arguments(self, parser):
        parser.add_argument("--all", action="store_true",
                            help="Пересобрать все варианты, а не только недостающие")

    def handle(self, *args, **options):
        built = skipped = missing = 0

        for photo in ProductPhoto.objects.select_related("product").iterator():
            try:
                path = photo.image.path
            except (ValueError, NotImplementedError):
                continue

            if not os.path.exists(path):
                missing += 1
                self.stderr.write("нет файла: %s — товар «%s»" % (photo.image.name, photo.product.name))
                continue

            if not options["all"] and os.path.exists(images.variant_path(path, "", "webp")):
                skipped += 1
                continue

            images.build(path)
            built += 1

        self.stdout.write(self.style.SUCCESS(
            "Собрано: %d, уже были: %d, файлов нет на диске: %d" % (built, skipped, missing)))
