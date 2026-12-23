# Эксплуатация демо-копии GOLDENTOMORROW

Папка `deploy` — рабочее окружение сайта `D:\proizvod\site`: установка,
запуск, проверки, резервное копирование, роли сотрудников и мониторинг.
Серверные файлы исходного боевого проекта (nginx, systemd, PostgreSQL) в
демо-копию не переносились: здесь всё работает на одном компьютере с Windows,
SQLite и сервером разработки Django.

## Состав рабочего места

| Компонент | Версия |
|---|---|
| Windows 10 | 22H2 |
| Python | 3.12 |
| Django | 6.1.1 |
| SQLite (встроена в Python) | 3.42.0 |
| Pillow | 12.3.0 |
| python-dotenv | 1.2.3 |
| argon2-cffi | 25.1.0 |
| restic (резервное копирование) | 0.20.0 |
| Git | 2.5x |
| Visual Studio Code | — |

Точные версии всех пакетов — в `requirements.txt` и в выводе
`venv\Scripts\python.exe -m pip freeze`.

## Установка с нуля

```powershell
cd D:\proizvod\site
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\install.ps1
```

Скрипт проверяет Python 3.12, создаёт `venv`, ставит пакеты из
`requirements.txt`, применяет миграции и запускает `manage.py check`.
Перед первым запуском нужен файл `.env` (образец — `.env.example`).

## Запуск

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\run.ps1
```

Сайт: <http://127.0.0.1:8000/>, панель управления: <http://127.0.0.1:8000/admin/>.
Остановка — `Ctrl+C` в окне сервера.

## Проверки

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\check.ps1
```

Выполняет `manage.py check`, `makemigrations --check`, `build_assets --check`
и все автотесты `manage.py test main` (405 тестов, 1 пропуск на SQLite —
проверка представления `site_users`, которое есть только в PostgreSQL).

## Резервное копирование

Скрипты и описание схемы — в [`backup/README.md`](backup/README.md):
restic-репозиторий `C:\Users\GamePC\Backups\gt-restic`, ежедневный снимок
базы и медиа, ротация 7/4/6, еженедельная проверка целостности и тестовое
восстановление, три задачи в Планировщике Windows.

## Безопасность и доступы

- Роли сотрудников, демо-учётные записи и порядок управления доступом —
  `docs/РЕГЛАМЕНТ_УПРАВЛЕНИЯ_ДОСТУПОМ.md`.
- Журнал событий безопасности и сводка — `manage.py security_report`,
  состояние сайта — `manage.py healthcheck` (подробности — в том же разделе
  документации и в `docs/РЕГЛАМЕНТ_ЗАЩИТЫ_ИР.md`).
- Обращения покупателей и база знаний технической поддержки — раздел
  «Поддержка» в панели управления (`docs/РЕГЛАМЕНТ_ТЕХПОДДЕРЖКИ.md`).
