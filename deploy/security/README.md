# Мониторинг и еженедельная проверка безопасности

## Что смотреть

| Команда | Что показывает |
|---|---|
| `venv\Scripts\python.exe manage.py security_report --days 7` | сводка событий из `logs\security.log`: неудачные входы в панель, блокировки, неверные коды входа по коду, отказы CSRF, превышения пределов частых форм; адреса и логины |
| `venv\Scripts\python.exe manage.py healthcheck` | база данных (SQLite `quick_check`), свежесть резервной копии (`logs\backup\backup.log`), дата последней проверки восстановления, свободное место на дисках, режим DEBUG |
| `venv\Scripts\python.exe -m pip_audit -r requirements.txt` | известные уязвимости в пакетах из `requirements.txt` |

Код возврата `healthcheck`: `0` — критичных проблем нет (замечания WARN допустимы),
`1` — есть FAIL (например, последняя резервная копия старше 30 часов).

## Журнал событий безопасности

`logs\security.log` — отдельный файл (ротация 5 × 5 МБ). Пишутся события:

| Код | Когда |
|---|---|
| `LOGIN_FAILED` | неверный пароль при входе в панель |
| `LOGIN_BLOCKED` | вход в панель закрыт после 8 неудач с адреса или 20 по логину |
| `2FA_FAILED` | неверный код входа по коду |
| `2FA_BLOCKED` | блокировка после 5 неверных кодов |
| `CSRF_FAILED` | запрос отклонён защитой от подделки форм |
| `CSRF_RETRY` | форма с устаревшим токеном открыта заново |
| `RATE_LIMIT` | превышен предел частых отправок формы (контакты, корзина, оформление) |

Пароли и коды в журнал не записываются.

## Еженедельная задача

`weekly.ps1` выполняет три команды выше и пишет сводку в
`logs\security\weekly-ГГГГ-ММ-ДД.txt` и строку в `logs\security\weekly.log`.
Задача «GOLDENTOMORROW site security weekly» запускается каждый понедельник в 06:00
(пропущенный запуск — при первой возможности).

```powershell
# зарегистрировать задачу
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\security\register_task.ps1

# запустить проверку вручную
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\security\weekly.ps1

# посмотреть состояние задачи
Get-ScheduledTask -TaskName 'GOLDENTOMORROW site security weekly' | Get-ScheduledTaskInfo
```

## pip-audit

`pip-audit` ставится в `venv` отдельно от `requirements.txt`:

```powershell
venv\Scripts\python.exe -m pip install pip-audit
```

На 23.12.2026 зависимости обновлены до Django 6.1.4, sqlparse 0.6.1 и Pillow 13.0.0.
Остаётся одна известная уязвимость Pillow 13.0.0 (CVE-2026-137940), исправленной
версии пока нет — риск принят, меры компенсации описаны в
`docs\РЕГЛАМЕНТ_ЗАЩИТЫ_ИР.md`.

## Что делать при срабатывании

| Событие | Действия |
|---|---|
| `LOGIN_BLOCKED` или много `LOGIN_FAILED` | проверить, не перебор ли это; при необходимости сменить пароль сотрудника, проверить список активных сессий; при атаке на сервере — закрыть доступ в nginx/fail2ban |
| `2FA_BLOCKED` | связаться с сотрудником, убедиться, что это он; при необходимости сбросить ключ: `manage.py reset_2fa ЛОГИН` |
| `CSRF_FAILED` массово | проверить, не изменился ли адрес сайта/HTTPS, не сломан ли reverse-proxy; частые отказы с одного адреса — попытка атаки |
| `RATE_LIMIT` | разобрать, какая форма и какой адрес; если это не сбой, а скрипт — временно закрыть адрес в nginx |
| `healthcheck` вернул FAIL | поднять бэкап вручную: `deploy\backup\backup.ps1`, затем `deploy\backup\restore_check.ps1`; при проблеме диска — восстановить по `deploy\backup\README.md` |
