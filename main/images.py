# -*- coding: utf-8 -*-
"""
Обработка фотографий товара при загрузке.

Сначала исходник приводится в порядок (normalize), потом рядом с ним
собираются лёгкие варианты (build). Для media/products/kostyum/ab12.jpg:

    ab12.webp          ab12.avif
    ab12-560.jpg       ab12-560.webp       ab12-560.avif

Сайт отдаёт AVIF первым, WebP запасным, JPEG последним. Перенесено из
готового сайта (C:\\GoldenTomorrowMyDesign\\shop\\images.py), добавлена
только нормализация исходника.
"""

import logging
import os

from PIL import Image, ImageOps, features

log = logging.getLogger(__name__)

MAX_ORIGINAL_SIDE = 2000    # крупнее сайту не нужно, а AVIF собирается дольше
ORIGINAL_JPEG_QUALITY = 90
THUMB_WIDTH = 560
JPEG_QUALITY = 84
WEBP_QUALITY = 80
AVIF_QUALITY = 55
AVIF_SPEED = 6              # быстрее, чем в скриптах: здесь ждёт живой человек


def formats():
    """Форматы, которые кладём рядом. AVIF — только если Pillow умеет."""
    out = ["webp"]
    try:
        if features.check("avif"):
            out.append("avif")
    except Exception:
        pass
    return out


def variant_path(path, suffix="", ext=None):
    """media/products/x.jpg + ('-560', 'webp') -> media/products/x-560.webp"""
    root, old = os.path.splitext(path)
    return "%s%s.%s" % (root, suffix, ext or old.lstrip("."))


def normalize(path, max_side=MAX_ORIGINAL_SIDE):
    """Поворачивает по EXIF, ужимает до max_side и убирает метаданные.

    Метаданные убираем намеренно: в снимке с телефона записаны координаты
    места съёмки. Выложить их на сайт — выложить адрес, где снимали.

    Поворот нужен потому, что телефон хранит кадр «лёжа» и лишь пишет в
    EXIF, как его повернуть. Браузер это учитывает не всегда, и вещь на
    витрине оказалась бы на боку.
    """
    if not path or not os.path.exists(path):
        return False
    try:
        with Image.open(path) as source:
            fmt = (source.format or "").upper()
            source.load()
            image = ImageOps.exif_transpose(source)

        if max(image.size) > max_side:
            image.thumbnail((max_side, max_side), Image.LANCZOS)

        if fmt == "JPEG":
            if image.mode not in ("RGB", "L"):
                image = image.convert("RGB")
            image.save(path, "JPEG", quality=ORIGINAL_JPEG_QUALITY,
                       optimize=True, progressive=True)
        elif fmt == "PNG":
            image.save(path, "PNG", optimize=True)
        elif fmt == "WEBP":
            image.save(path, "WEBP", quality=90, method=4)
        else:
            return False
        return True
    except Exception as error:
        log.warning("не обработал исходник %s: %s", path, error)
        return False


def build(path):
    """Собирает варианты рядом с исходником.

    Ошибки наверх не поднимаем: не собрался AVIF — товар всё равно должен
    сохраниться. Браузер откатится на JPEG, который есть всегда.
    """
    if not path or not os.path.exists(path):
        return []

    made = []
    try:
        with Image.open(path) as source:
            source.load()
            if source.mode not in ("RGB", "RGBA"):
                source = source.convert("RGB")

            thumb = None
            if source.width > THUMB_WIDTH:
                height = round(source.height * THUMB_WIDTH / source.width)
                thumb = source.resize((THUMB_WIDTH, height), Image.LANCZOS)

            for image, suffix in ((source, ""), (thumb, "-560")):
                if image is None:
                    continue

                if suffix:                       # уменьшенная копия в JPEG
                    target = variant_path(path, suffix, "jpg")
                    image.convert("RGB").save(target, "JPEG", quality=JPEG_QUALITY,
                                              optimize=True, progressive=True)
                    made.append(target)

                for ext in formats():
                    target = variant_path(path, suffix, ext)
                    if ext == "webp":
                        image.save(target, "WEBP", quality=WEBP_QUALITY, method=6)
                    else:
                        image.save(target, "AVIF", quality=AVIF_QUALITY, speed=AVIF_SPEED)
                    made.append(target)

    except Exception as error:
        log.warning("не собрал варианты для %s: %s", path, error)

    return made


def drop(path):
    """Убирает варианты — при замене или удалении фотографии."""
    if not path:
        return
    for suffix in ("", "-560"):
        for ext in ["jpg"] + formats():
            target = variant_path(path, suffix, ext)
            if target != path and os.path.exists(target):
                try:
                    os.remove(target)
                except OSError:
                    pass


def urls(field_file):
    """Адреса вариантов для шаблона: чего нет на диске, то не подставляем."""
    if not field_file:
        return {}
    try:
        base_url = field_file.url
        base_path = field_file.path
    except (ValueError, NotImplementedError):
        return {}

    out = {"src": base_url}
    root_url, _ = os.path.splitext(base_url)

    for ext in formats():
        if os.path.exists(variant_path(base_path, "", ext)):
            out[ext] = "%s.%s" % (root_url, ext)

    if os.path.exists(variant_path(base_path, "-560", "jpg")):
        out["thumb"] = "%s-560.jpg" % root_url
        for ext in formats():
            if os.path.exists(variant_path(base_path, "-560", ext)):
                out["thumb_" + ext] = "%s-560.%s" % (root_url, ext)

    return out
