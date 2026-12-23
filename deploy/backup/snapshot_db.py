# -*- coding: utf-8 -*-
"""
Консистентный снимок базы SQLite для резервной копии.

    python snapshot_db.py ИСХОДНАЯ_БАЗА КУДА_СОХРАНИТЬ

Использует штатный backup API SQLite: копия снимается на ходу, при работающем
сайте, и получается целым файлом, даже если в этот момент идёт запись.
Простое копирование db.sqlite3 на работающем сайте может дать битый файл.
После копии проверяется целостность (PRAGMA integrity_check).

Код возврата 0 — снимок готов, 1 — ошибка.
"""

import os
import sqlite3
import sys


def main():
    if len(sys.argv) != 3:
        print("Использование: snapshot_db.py ИСХОДНАЯ_БАЗА КУДА_СОХРАНИТЬ", file=sys.stderr)
        return 2
    src_path, dst_path = sys.argv[1], sys.argv[2]
    if not os.path.isfile(src_path):
        print("Нет файла базы: %s" % src_path, file=sys.stderr)
        return 1
    os.makedirs(os.path.dirname(os.path.abspath(dst_path)), exist_ok=True)
    if os.path.exists(dst_path):
        os.remove(dst_path)

    src = sqlite3.connect(src_path)
    dst = sqlite3.connect(dst_path)
    try:
        src.backup(dst)
        dst.commit()
        result = dst.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            print("Снимок не прошёл проверку целостности: %s" % result, file=sys.stderr)
            return 1
        tables = dst.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
    finally:
        dst.close()
        src.close()

    size = os.path.getsize(dst_path)
    print("Снимок базы готов: %s (%d КБ, таблиц: %d, integrity_check: ok)"
          % (dst_path, round(size / 1024), tables))
    return 0


if __name__ == "__main__":
    sys.exit(main())
