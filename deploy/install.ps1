# -*- coding: utf-8 -*-
<#
Установка сайта GOLDENTOMORROW (демо-копия) на чистом компьютере Windows.

Что делает:
1. Проверяет, что установлен Python 3.12 и есть файл requirements.txt.
2. Создаёт виртуальное окружение venv (если его ещё нет).
3. Ставит пакеты из requirements.txt (Django 6.1.1, Pillow, python-dotenv, argon2-cffi).
4. Применяет миграции к db.sqlite3.
5. Запускает manage.py check.

Запуск из папки сайта:
    powershell -NoProfile -ExecutionPolicy Bypass -File deploy\install.ps1

Если .env нет, скопируйте .env.example в .env и впишите SECRET_KEY
(команда для генерации — в комментарии внутри .env.example).
#>
param(
    [string]$SiteDir = ''
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONUTF8 = '1'

if (-not $SiteDir) { $SiteDir = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path }
Set-Location $SiteDir

$py = Join-Path $SiteDir 'venv\Scripts\python.exe'
if (-not (Test-Path $py)) {
    $python = Get-Command python -ErrorAction SilentlyContinue
    if (-not $python) { throw 'Не найден Python. Установите Python 3.12 и повторите запуск.' }
    $version = & python -c "import sys; print('%d.%d' % sys.version_info[:2])"
    if ($version.Trim() -ne '3.12') {
        throw "Нужен Python 3.12, установлен $version. Установите Python 3.12 и повторите запуск."
    }
    Write-Output "Создаю виртуальное окружение venv (Python $version)..."
    & python -m venv venv
    if ($LASTEXITCODE -ne 0) { throw "Не удалось создать venv (код $LASTEXITCODE)" }
}

Write-Output 'Устанавливаю пакеты из requirements.txt...'
& $py -m pip install --disable-pip-version-check -q -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "pip install завершился с кодом $LASTEXITCODE" }

Write-Output 'Применяю миграции...'
& $py manage.py migrate --noinput
if ($LASTEXITCODE -ne 0) { throw "migrate завершился с кодом $LASTEXITCODE" }

Write-Output 'Проверяю проект...'
& $py manage.py check
if ($LASTEXITCODE -ne 0) { throw "manage.py check завершился с кодом $LASTEXITCODE" }

Write-Output ''
Write-Output 'Установка завершена. Запуск сайта: deploy\run.ps1'
Write-Output 'Проверки: deploy\check.ps1. Резервные копии: deploy\backup\README.md.'
