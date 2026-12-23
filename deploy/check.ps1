# -*- coding: utf-8 -*-
<#
Проверки сайта GOLDENTOMORROW после установки, обновления или восстановления:
1. manage.py check — ошибки конфигурации;
2. manage.py makemigrations --check --dry-run — нет ли моделей без миграций;
3. manage.py build_assets --check — собранные стили и скрипты соответствуют исходникам;
4. manage.py test main — все автотесты (435 тестов, 1 пропуск на SQLite).

Код возврата 0 — все проверки пройдены, 1 — хотя бы одна упала.

Запуск:
    powershell -NoProfile -ExecutionPolicy Bypass -File deploy\check.ps1
#>
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONUTF8 = '1'

$site = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$py = Join-Path $site 'venv\Scripts\python.exe'
if (-not (Test-Path $py)) { throw 'Нет venv. Сначала выполните deploy\install.ps1' }

Set-Location $site
$failed = @()

function Run-Step([string]$title, [string[]]$arguments) {
    Write-Output "--- $title"
    & $py @arguments
    if ($LASTEXITCODE -ne 0) {
        Write-Output "!!! Шаг не пройден: $title (код $LASTEXITCODE)"
        $script:failed += $title
    }
}

Run-Step 'manage.py check' @('manage.py', 'check')
Run-Step 'makemigrations --check' @('manage.py', 'makemigrations', '--check', '--dry-run')
Run-Step 'build_assets --check' @('manage.py', 'build_assets', '--check')
Run-Step 'manage.py test main' @('manage.py', 'test', 'main')

if ($failed.Count -gt 0) {
    Write-Output ''
    Write-Output ('ПРОВЕРКИ НЕ ПРОЙДЕНЫ: ' + ($failed -join '; '))
    exit 1
}
Write-Output ''
Write-Output 'Все проверки пройдены.'
exit 0
