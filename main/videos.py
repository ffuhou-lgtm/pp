# -*- coding: utf-8 -*-
"""
Видео товара: что внутри файла MP4 и как убрать из него лишнее.

MP4 — это вложенные «коробки»: четыре байта длины, четыре байта типа,
дальше содержимое. Нам из них нужно немногое, поэтому разбираем сами, без
ffmpeg: на сервере его нет, а ставить его ради двух проверок — лишнее.

Кодек. Браузеры везде показывают только H.264 (в файле — avc1). HEVC с
айфона играет в Safari, но не в каждом Chrome и Firefox, поэтому такой
файл не принимаем, а просим пересохранить.

Метаданные. Телефон пишет в ролик координаты места съёмки — как и в фото
(см. images.normalize). Убираем их, не перекодируя ролик: коробки с
описанием (udta, meta) переименовываем в «пустое место» (free) и забиваем
нулями. Длина файла не меняется, поэтому ссылки внутри файла на кадры
остаются верными и ролик играет как раньше.
"""

import itertools

# Коробки, внутри которых ищем дорожки и их кодеки
_CONTAINERS = {b"moov", b"trak", b"mdia", b"minf", b"stbl"}
# Коробки с описанием ролика: название, автор, место съёмки
_DESCRIPTIONS = {b"udta", b"meta"}

H264 = {b"avc1", b"avc3"}
HEVC = {b"hvc1", b"hev1"}
AV1 = {b"av01"}


def _walk(f, start, end):
    """Коробки на участке файла: (тип, начало коробки, начало содержимого, конец)."""
    pos = start
    while pos + 8 <= end:
        f.seek(pos)
        head = f.read(8)
        if len(head) < 8:
            return
        size = int.from_bytes(head[:4], "big")
        kind = head[4:8]
        data = pos + 8
        if size == 1:                       # длина не влезла в 4 байта
            wide = f.read(8)
            if len(wide) < 8:
                return
            size = int.from_bytes(wide, "big")
            data = pos + 16
        elif size == 0:                     # коробка до конца файла
            size = end - pos
        if size < data - pos or pos + size > end:
            return                          # файл битый — дальше не верим
        yield kind, pos, data, pos + size
        pos += size


def boxes(f, start, end):
    """Коробки на участке файла: (тип, начало содержимого, конец коробки)."""
    for kind, _, data, stop in _walk(f, start, end):
        yield kind, data, stop


def brand(f):
    """Основной «бренд» из первой коробки ftyp или None, если это не MP4."""
    f.seek(0)
    head = f.read(12)
    if len(head) < 12 or head[4:8] != b"ftyp":
        return None
    return head[8:12]


def sample_entries(f, start, end, depth=0):
    """Типы всех дорожек: avc1 — видео H.264, mp4a — звук и так далее."""
    found = []
    for kind, data, stop in boxes(f, start, end):
        if kind in _CONTAINERS and depth < 6:
            found += sample_entries(f, data, stop, depth + 1)
        elif kind == b"stsd":
            f.seek(data + 4)                # версия и флаги
            count = int.from_bytes(f.read(4), "big")
            found += [entry for entry, _, _ in
                      itertools.islice(boxes(f, data + 8, stop), min(count, 16))]
    return found


def _descriptions(f, start, end, depth=0):
    """Коробки с описанием: (начало коробки, начало содержимого, конец)."""
    found = []
    for kind, pos, data, stop in _walk(f, start, end):
        if kind in _DESCRIPTIONS:
            found.append((pos, data, stop))
        elif kind in (b"moov", b"trak") and depth < 2:
            found += _descriptions(f, data, stop, depth + 1)
    return found


def strip_metadata(path):
    """Затирает описание ролика (в нём бывают координаты). True — что-то затёрто."""
    if not path:
        return False
    try:
        with open(path, "r+b") as f:
            f.seek(0, 2)
            spots = _descriptions(f, 0, f.tell())
            for pos, data, stop in spots:
                f.seek(pos + 4)
                f.write(b"free")
                f.seek(data)
                left = stop - data
                while left > 0:
                    chunk = min(left, 1 << 16)
                    f.write(b"\0" * chunk)
                    left -= chunk
            return bool(spots)
    except OSError:
        return False
