# -*- coding: utf-8 -*-
<#
Проверка восстановления из резервной копии (безопасно, рабочую копию не трогает).

Что делает:
1. Восстанавливает последний снимок restic во временную папку.
2. Проверяет восстановленную базу и медиа скриптом verify_restore.py
   (integrity_check, 78 опубликованных товаров, наличие файлов фото).
3. Удаляет временную папку и ставит отметку logs\backup\last-restore-check.txt.

Запуск:
    powershell -NoProfile -ExecutionPolicy Bypass -File deploy\backup\restore_check.ps1
#>
param(
    [string]$RepoDir = 'C:\Users\GamePC\Backups\gt-restic',
    [string]$PassFile = 'C:\Users\GamePC\.restic\gt-pass.txt',
    [string]$Python = '',
    [string]$Restic = 'restic'
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$site = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
if (-not $Python) { $Python = Join-Path $site 'venv\Scripts\python.exe' }
if (-not $env:RESTIC_REPOSITORY) { $env:RESTIC_REPOSITORY = $RepoDir }
if (-not $env:RESTIC_PASSWORD_FILE) { $env:RESTIC_PASSWORD_FILE = $PassFile }

$logDir = Join-Path $site 'logs\backup'
New-Item -ItemType Directory -Force $logDir | Out-Null
$log = Join-Path $logDir 'restore-check.log'
$marker = Join-Path $logDir 'last-restore-check.txt'
$tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("gt-restore-check-" + (Get-Date -Format 'yyyyMMdd-HHmmss'))

function Write-Log([string]$text) {
    $line = "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')  $text"
    Write-Output $line
    Add-Content -Path $log -Value $line -Encoding UTF8
}

try {
    Write-Log "=== Проверка восстановления начата"
    New-Item -ItemType Directory -Force $tmp | Out-Null

    $out = & $Restic restore latest --target $tmp 2>&1 | Out-String
    Add-Content -Path $log -Value $out.TrimEnd() -Encoding UTF8
    if ($LASTEXITCODE -ne 0) { throw "restic restore завершился с кодом $LASTEXITCODE" }

    $dbFile = Get-ChildItem $tmp -Recurse -Filter 'db-*.sqlite3' |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 1
    if (-not $dbFile) { throw "В восстановленном снимке нет файла базы db-*.sqlite3" }

    $restoredSite = Get-ChildItem $tmp -Recurse -Directory -Filter 'site' |
        Where-Object { Test-Path (Join-Path $_.FullName 'manage.py') } |
        Select-Object -First 1
    if (-not $restoredSite) { throw "В восстановленном снимке нет папки сайта с manage.py" }
    $mediaDir = Join-Path $restoredSite.FullName 'media'

    $out = & $Python (Join-Path $PSScriptRoot 'verify_restore.py') $dbFile.FullName $mediaDir 2>&1 | Out-String
    Add-Content -Path $log -Value $out.TrimEnd() -Encoding UTF8
    Write-Output $out.TrimEnd()
    if ($LASTEXITCODE -ne 0) { throw "verify_restore.py завершился с кодом $LASTEXITCODE" }

    [System.IO.File]::WriteAllText($marker,
        (Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + "  OK  база: " + $dbFile.Name + "`n",
        (New-Object System.Text.UTF8Encoding($false)))
    Write-Log ("=== Проверка восстановления пройдена: база {0}, медиа восстановлено" -f $dbFile.Name)
    exit 0
}
catch {
    Write-Log ("!!! ОШИБКА проверки восстановления: " + $_.Exception.Message)
    exit 1
}
finally {
    # restic возвращает папкам атрибут «только чтение» — снимаем его перед удалением
    if (Test-Path $tmp) {
        Get-ChildItem $tmp -Recurse -Force -Directory -ErrorAction SilentlyContinue |
            ForEach-Object { $_.Attributes = [System.IO.FileAttributes]::Directory }
        Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
    }
}
