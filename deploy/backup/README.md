# Резервное копирование сайта GOLDENTOMORROW

Резервная копия данных сайта `D:\proizvod\site` (демо-копия на SQLite) делается
программой **restic 0.20.0**: один исполняемый файл, который сам сжимает,
шифрует (AES-256) и хранит в репозитории только изменившиеся части файлов.

## Что копируется

| Объект | Размер | Как попадает в копию |
|---|---|---|
| `db.sqlite3` | ~0,6 МБ | консистентный снимок через `snapshot_db.py` (backup API SQLite), потому что простое копирование работающей базы может дать битый файл |
| `media/` | ~1,47 ГБ, 5377 файлов | целиком, restic хранит только изменения |
| `.env`, код, шаблоны, статика, `deploy/` | ~18 МБ | целиком |

Не копируются: `venv/` (ставится из `requirements.txt`), `logs/`, `.git/`
(есть на GitHub), `__pycache__/`, `*.pyc`, живой `db.sqlite3`.

## Где хранится

- **Репозиторий restic:** `C:\Users\GamePC\Backups\gt-restic` — отдельный
  физический диск (SSD), не тот, где сайт (HDD `D:`).
- **Пароль:** `C:\Users\GamePC\.restic\gt-pass.txt`, доступ только у
  пользователя GamePC. Без пароля репозиторий не расшифровать — копию пароля
  нужно держать отдельно от компьютера (менеджер паролей, бумага в сейфе).
- **Промежуточные снимки базы:** `D:\proizvod\backup\stage`, хранятся два последних.

Схема по правилу 3-2-1: рабочая копия на `D:`, резервная — на `C:`,
для третьей копии (вне компьютера) достаточно раз в месяц копировать папку
`gt-restic` на внешний диск.

## Расписание (Планировщик Windows)

| Задача | Когда | Что делает |
|---|---|---|
| `GOLDENTOMORROW site backup` | ежедневно 03:30 | снимок базы + `restic backup` |
| `GOLDENTOMORROW site maintenance` | воскресенье 04:30 | `forget --prune` (хранить 7 дневных, 4 недельных, 6 месячных), `check --read-data-subset=5%` |
| `GOLDENTOMORROW site restore check` | воскресенье 05:00 | восстановление последнего снимка во временную папку и проверка базы и медиа |

Пропущенный запуск (компьютер был выключен) выполняется при первой
возможности. Задачи идут от имени текущего пользователя, пока он вошёл в
Windows.

## Файлы

| Файл | Назначение |
|---|---|
| `snapshot_db.py` | консистентный снимок базы SQLite + `PRAGMA integrity_check` |
| `backup.ps1` | ежедневная резервная копия |
| `maintenance.ps1` | ротация снимков и проверка целостности репозитория |
| `restore_check.ps1` | тестовое восстановление и проверка (рабочий сайт не трогает) |
| `verify_restore.py` | проверка восстановленной базы и медиа (целостность, 78 товаров, файлы фото) |
| `restore.ps1` | восстановление снимка в отдельную папку |
| `register_tasks.ps1` | регистрация трёх задач в Планировщике |

Все скрипты написаны на PowerShell с кириллицей в UTF-8 (с BOM).

## Как запустить вручную

```powershell
cd D:\proizvod\site
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\backup\backup.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\backup\maintenance.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\backup\restore_check.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\backup\register_tasks.ps1
```

## Журналы и результаты

- `logs\backup\backup.log` — ход ежедневной копии (строка «Бэкап завершён успешно»);
- `logs\backup\maintenance.log` — ротация и проверка целостности;
- `logs\backup\restore-check.log` — результаты тестовых восстановлений;
- `logs\backup\last-restore-check.txt` — дата последней успешной проверки
  восстановления (её смотрит `manage.py healthcheck`).

## Восстановление

```powershell
# 1. Восстановить последний снимок в отдельную папку
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\backup\restore.ps1 -Target D:\restore-test

# 2. Посмотреть, какие снимки есть
$env:RESTIC_REPOSITORY = 'C:\Users\GamePC\Backups\gt-restic'
$env:RESTIC_PASSWORD_FILE = 'C:\Users\GamePC\.restic\gt-pass.txt'
restic snapshots
```

В `D:\restore-test` появятся `D\proizvod\site\...` (код, медиа) и
`D\proizvod\backup\stage\db-....sqlite3` (снимок базы). Чтобы вернуть сайт:

1. Остановить сервер и закрыть редактор.
2. Скопировать восстановленную папку `site` в `D:\proizvod\site` с заменой,
   не трогая `venv`.
3. Снимок базы скопировать в `D:\proizvod\site\db.sqlite3`.
4. Если `venv` нет: `python -m venv venv`, затем
   `venv\Scripts\python.exe -m pip install -r requirements.txt`.
5. Проверить: `venv\Scripts\python.exe manage.py check`, затем `manage.py test main`.
6. Запустить сайт: `deploy\run.ps1`.

## Проверено на практике (23.12.2026)

- Первый бэкап: 5815 файлов, 1,45 ГБ, 2 мин 12 с; инкрементальный — 54 с
  (в репозиторий добавилось 9 КБ).
- `restore_check.ps1`: восстановление и проверка за 28 с — `integrity_check: ok`,
  опубликованных товаров 78, фотографий 892, фото без файла на диске 0,
  файлов в media 5377.
- `maintenance.ps1`: проверка целостности — ошибок не найдено.
