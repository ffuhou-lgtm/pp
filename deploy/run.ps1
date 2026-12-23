# -*- coding: utf-8 -*-
<#
Запуск сайта GOLDENTOMORROW (демо-копия) на локальном компьютере.

    powershell -NoProfile -ExecutionPolicy Bypass -File deploy\run.ps1
    powershell -NoProfile -ExecutionPolicy Bypass -File deploy\run.ps1 -Address 127.0.0.1:8080

После запуска откройте в браузере http://127.0.0.1:8000/
Остановить сервер — Ctrl+C в окне.
#>
param(
    [string]$Address = '127.0.0.1:8000'
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONUTF8 = '1'

$site = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$py = Join-Path $site 'venv\Scripts\python.exe'
if (-not (Test-Path $py)) { throw 'Нет venv. Сначала выполните deploy\install.ps1' }

Set-Location $site
& $py manage.py runserver $Address
