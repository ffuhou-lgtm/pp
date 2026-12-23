# -*- coding: utf-8 -*-
<#
Восстановление сайта из резервной копии restic в указанную папку.

Запуск:
    powershell -NoProfile -ExecutionPolicy Bypass -File deploy\backup\restore.ps1 -Target D:\restore-test
    powershell -NoProfile -ExecutionPolicy Bypass -File deploy\backup\restore.ps1 -Target D:\restore-test -Snapshot latest

Файлы восстанавливаются в целевую папку с сохранением структуры путей:
    <Target>\D\proizvod\site\...                     — код, шаблоны, статика, media;
    <Target>\C\Users\...\gt-restic-stage\db-....sqlite3 — снимок базы.

Как вернуть сайт на этом же компьютере:
1. Остановить сервер (Ctrl+C в окне runserver) и закрыть редактор.
2. Из восстановленной папки скопировать содержимое site с заменой в D:\proizvod\site,
   но НЕ трогать venv.
3. Снимок базы скопировать на место D:\proizvod\site\db.sqlite3 (переименовать в db.sqlite3).
4. Если venv нет: python -m venv venv; venv\Scripts\python.exe -m pip install -r requirements.txt
5. venv\Scripts\python.exe manage.py check
   venv\Scripts\python.exe manage.py test main
6. Запустить сайт: deploy\run.ps1
#>
param(
    [Parameter(Mandatory = $true)][string]$Target,
    [string]$Snapshot = 'latest',
    [string]$RepoDir = 'C:\Users\GamePC\Backups\gt-restic',
    [string]$PassFile = 'C:\Users\GamePC\.restic\gt-pass.txt',
    [string]$Restic = 'restic'
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

if (-not $env:RESTIC_REPOSITORY) { $env:RESTIC_REPOSITORY = $RepoDir }
if (-not $env:RESTIC_PASSWORD_FILE) { $env:RESTIC_PASSWORD_FILE = $PassFile }

if (Test-Path $Target) {
    if (Get-ChildItem $Target -Force | Select-Object -First 1) {
        throw "Папка $Target не пуста. Укажите новую пустую папку, чтобы не испортить её содержимое."
    }
} else {
    New-Item -ItemType Directory -Force $Target | Out-Null
}

& $Restic restore $Snapshot --target $Target
if ($LASTEXITCODE -ne 0) { throw "restic restore завершился с кодом $LASTEXITCODE" }

Write-Output ""
Write-Output "Восстановление завершено. Что дальше — в комментарии в начале restore.ps1 и в deploy\backup\README.md."
