# -*- coding: utf-8 -*-
"""
Закрытое хранилище файлов: то, что нельзя отдавать по прямой ссылке.

Фото и видео товаров лежат в media/, и nginx раздаёт их всем. Документы о
вручении заказа — другое дело: на подписанном листе курьера имя, адрес и
подпись покупателя. Поэтому они лежат в private/ (PRIVATE_ROOT), которую
nginx не знает, а открываются только через панель (admin_site.private_file)
сотруднику с правом смотреть заказы.

Папка private/ входит в резервную копию вместе с media/ (deploy/backup-db.sh).
"""

import os

from django.conf import settings
from django.core.exceptions import SuspiciousFileOperation
from django.core.files.storage import FileSystemStorage
from django.http import FileResponse, Http404
from django.utils.deconstruct import deconstructible

# Что можно открыть: картинки — прямо в браузере, PDF — скачиванием
ВИДЫ = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
        ".webp": "image/webp", ".pdf": "application/pdf"}
ПАПКИ = ("delivery/",)


@deconstructible
class PrivateStorage(FileSystemStorage):
    """Как обычное хранилище, но в PRIVATE_ROOT и со ссылками через панель.

    Папку и адрес берём из настроек при каждом обращении: тесты подменяют
    PRIVATE_ROOT, и файлы не должны попадать в настоящую папку сайта.
    """

    def __init__(self):
        super().__init__()

    @property
    def base_location(self):
        return str(settings.PRIVATE_ROOT)

    @property
    def location(self):
        return os.path.abspath(self.base_location)

    @property
    def base_url(self):
        return "/%sprivate/" % settings.ADMIN_URL


private_storage = PrivateStorage()


def serve(name):
    """Отдаёт закрытый файл. Проверку прав делает вызывающий (панель)."""
    if not name.startswith(ПАПКИ):
        raise Http404
    вид = ВИДЫ.get(os.path.splitext(name)[1].lower())
    if вид is None:
        raise Http404
    try:
        path = private_storage.path(name)        # «../» и прочее отсекает сам Django
        handle = open(path, "rb")
    except (SuspiciousFileOperation, FileNotFoundError, IsADirectoryError):
        raise Http404
    ответ = FileResponse(handle, content_type=вид,
                         as_attachment=not вид.startswith("image/"),
                         filename=os.path.basename(name))
    ответ["Cache-Control"] = "private, no-store"
    ответ["X-Content-Type-Options"] = "nosniff"
    return ответ
