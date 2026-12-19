# -*- coding: utf-8 -*-
"""
Что происходит с файлами фотографий при сохранении и удалении.

Загрузили фото — исходник сразу приводится в порядок: поворот, размер, без
координат в метаданных. Это доли секунды, и делается до того, как файл
где-то покажется.

Лёгкие варианты — AVIF, WebP, копия на 560 px — собираются уже после
сохранения, в фоне. Замер: около 2.4 секунды на фото, почти всё уходит на
AVIF. Пачка из двадцати фото держала бы запрос 48 секунд, а сервер
обрывает запрос через 30 — товар не сохранился бы вовсе. Пока варианты не
готовы, сайт отдаёт исходный JPEG: images.urls подставляет только то, что
уже лежит на диске.

Если сервер перезапустят посреди сборки, недостающее доделает команда
manage.py build_variants.

Удаление файлов откладывается до конца транзакции: если сохранение товара
сорвётся, запись в базе откатится, а файл с диска — уже нет.

Видео товара: из ролика сразу убирается описание с местом съёмки
(videos.strip_metadata), из его обложки — как из фото. Заменённые и
удалённые файлы стираются с диска так же, как фотографии.
"""

import logging
from concurrent.futures import ThreadPoolExecutor

from django.conf import settings
from django.db import transaction
from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver

from . import images, videos
from .models import ProductPhoto, ProductVideo

log = logging.getLogger(__name__)

# Один поток: сборка AVIF и так занимает ядро целиком, а на сервере их два —
# второе должно отвечать покупателям. Потоки создаются при первой задаче,
# а при выходе из процесса очередь дорабатывается до конца.
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="photo-variants")

# Какой файл был у фотографии или видео до сохранения — чтобы понять,
# заменили ли его, — храним на самом сохраняемом объекте. Общий словарь по
# номеру записи ломался бы, когда в одном процессе сайта несколько потоков
# (deploy/gunicorn-gd.service) и одну запись сохраняют одновременно.


def _build(path):
    try:
        images.build(path)
    except Exception as error:      # фоновый поток не должен умирать молча
        log.warning("варианты для %s не собраны: %s", path, error)


def _build_variants(path):
    if getattr(settings, "PHOTO_VARIANTS_IN_BACKGROUND", True):
        _pool.submit(_build, path)
    else:
        _build(path)


def _forget(storage, name):
    """Удаляет файл и его варианты, когда транзакция прошла."""
    def run():
        try:
            images.drop(storage.path(name))
            storage.delete(name)
        except Exception as error:
            log.warning("не удалил %s: %s", name, error)
    transaction.on_commit(run)


@receiver(pre_save, sender=ProductPhoto)
def photo_before(sender, instance, **kwargs):
    if instance.pk:
        instance._image_before = (
            sender.objects.filter(pk=instance.pk).values_list("image", flat=True).first()
        )


@receiver(post_save, sender=ProductPhoto)
def photo_after(sender, instance, **kwargs):
    field = instance.image
    was = instance.__dict__.pop("_image_before", None)

    if was and was != field.name:
        _forget(field.storage, was)

    # Файл не меняли — поменяли подпись или порядок. Варианты уже есть, и
    # собирать AVIF заново при каждом перетаскивании незачем.
    if not field or (was and was == field.name):
        return

    try:
        path = field.path
    except (ValueError, NotImplementedError):
        return
    images.normalize(path)
    transaction.on_commit(lambda: _build_variants(path))


@receiver(post_delete, sender=ProductPhoto)
def photo_gone(sender, instance, **kwargs):
    if instance.image:
        _forget(instance.image.storage, instance.image.name)


@receiver(pre_save, sender=ProductVideo)
def video_before(sender, instance, **kwargs):
    if instance.pk:
        instance._files_before = (
            sender.objects.filter(pk=instance.pk).values_list("file", "poster").first()
        )


def _path(field):
    try:
        return field.path
    except (ValueError, NotImplementedError):
        return None


@receiver(post_save, sender=ProductVideo)
def video_after(sender, instance, **kwargs):
    was_file, was_poster = instance.__dict__.pop("_files_before", None) or ("", "")

    for field, was in ((instance.file, was_file), (instance.poster, was_poster)):
        if was and was != field.name:
            _forget(field.storage, was)

    if instance.file and instance.file.name != was_file:
        videos.strip_metadata(_path(instance.file))
    if instance.poster and instance.poster.name != was_poster:
        images.normalize(_path(instance.poster))


@receiver(post_delete, sender=ProductVideo)
def video_gone(sender, instance, **kwargs):
    for field in (instance.file, instance.poster):
        if field:
            _forget(field.storage, field.name)
