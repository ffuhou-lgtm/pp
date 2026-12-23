# -*- coding: utf-8 -*-
"""
Проверка восстановленной из резервной копии базы и медиа.

    python verify_restore.py ВОССТАНОВЛЕННАЯ_БАЗА ПАПКА_MEDIA

Что проверяет:
- целостность базы (PRAGMA integrity_check);
- число опубликованных товаров (в демо-каталоге их 78);
- что у каждого товара с фото есть файл на диске (по записям ProductPhoto);
- что папка media не пустая.

Код возврата 0 — всё в порядке, 1 — есть расхождения.
"""

import os
import sqlite3
import sys


def main():
    if len(sys.argv) != 3:
        print("Использование: verify_restore.py БАЗА ПАПКА_MEDIA", file=sys.stderr)
        return 2
    db_path, media_dir = sys.argv[1], sys.argv[2]
    if not os.path.isfile(db_path):
        print("Нет файла базы: %s" % db_path, file=sys.stderr)
        return 1
    if not os.path.isdir(media_dir):
        print("Нет папки media: %s" % media_dir, file=sys.stderr)
        return 1

    con = sqlite3.connect(db_path)
    try:
        integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
        published = con.execute(
            "SELECT count(*) FROM main_product WHERE is_published = 1"
        ).fetchone()[0]
        photos = con.execute("SELECT count(*) FROM main_productphoto").fetchone()[0]
        missing = 0
        for (image,) in con.execute("SELECT image FROM main_productphoto"):
            if image and not os.path.isfile(os.path.join(media_dir, image)):
                missing += 1
    finally:
        con.close()

    media_files = sum(len(files) for _, _, files in os.walk(media_dir))
    print("integrity_check: %s" % integrity)
    print("опубликованных товаров: %d" % published)
    print("фотографий товаров в базе: %d, файлов в media: %d" % (photos, media_files))
    print("фото без файла на диске: %d" % missing)

    problems = []
    if integrity != "ok":
        problems.append("база не прошла integrity_check")
    if published != 78:
        problems.append("опубликованных товаров %d, ожидалось 78" % published)
    if missing:
        problems.append("не хватает %d файлов фото" % missing)
    if media_files == 0:
        problems.append("папка media пуста")
    if problems:
        print("ОШИБКИ: " + "; ".join(problems), file=sys.stderr)
        return 1
    print("Проверка пройдена.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
