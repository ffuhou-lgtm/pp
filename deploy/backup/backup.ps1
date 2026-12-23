# -*- coding: utf-8 -*-
<#
Резервная копия сайта GOLDENTOMORROW (демо-копия, SQLite).

Что делает:
1. Снимает консистентную копию базы db.sqlite3 (snapshot_db.py, backup API SQLite).
2. Сохраняет файлы сайта, медиа и снимок базы в репозиторий restic.
   Живой db.sqlite3, venv, logs, .git и __pycache__ в снимок не попадают.
3. Чистит старые промежуточные снимки базы в папке stage.

Запуск:
    powershell -NoProfile -ExecutionPolicy Bypass -File deploy\backup\backup.ps1

Настройки задаются параметрами; пути по умолчанию — для этого компьютера.
Подробности — deploy\backup\README.md.
#>
param(
    [string]$RepoDir = 'C:\Users\GamePC\Backups\gt-restic',
    [string]$PassFile = 'C:\Users\GamePC\.restic\gt-pass.txt',
    [string]$StageDir = 'D:\proizvod\backup\stage',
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
New-Item -ItemType Directory -Force $logDir, $StageDir | Out-Null
$log = Join-Path $logDir 'backup.log'
$stamp = Get-Date -Format 'yyyy-MM-dd_HHmm'

function Write-Log([string]$text) {
    $line = "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')  $text"
    Write-Output $line
    Add-Content -Path $log -Value $line -Encoding UTF8
}

try {
    Write-Log "=== Бэкап начат"
    $dbCopy = Join-Path $StageDir "db-$stamp.sqlite3"
    & $Python (Join-Path $PSScriptRoot 'snapshot_db.py') (Join-Path $site 'db.sqlite3') $dbCopy
    if ($LASTEXITCODE -ne 0) { throw "snapshot_db.py завершился с кодом $LASTEXITCODE" }
    Write-Log "Снимок базы готов: $dbCopy"

    $resticArgs = @(
        'backup', $site, $dbCopy,
        '--tag', 'daily',
        '--host', $env:COMPUTERNAME,
        '--exclude', (Join-Path $site 'venv'),
        '--exclude', (Join-Path $site 'logs'),
        '--exclude', (Join-Path $site '.git'),
        '--exclude', '__pycache__',
        '--exclude', '*.pyc',
        '--exclude', (Join-Path $site 'db.sqlite3'),
        '--exclude', (Join-Path $site 'db.sqlite3-wal'),
        '--exclude', (Join-Path $site 'db.sqlite3-shm')
    )
    $out = & $Restic @resticArgs 2>&1 | Out-String
    Add-Content -Path $log -Value $out.TrimEnd() -Encoding UTF8
    Write-Output $out.TrimEnd()
    if ($LASTEXITCODE -ne 0) { throw "restic backup завершился с кодом $LASTEXITCODE" }

    # В stage держим только два последних снимка базы
    Get-ChildItem $StageDir -Filter 'db-*.sqlite3' |
        Sort-Object LastWriteTime -Descending |
        Select-Object -Skip 2 |
        Remove-Item -Force

    $repoBytes = (Get-ChildItem $env:RESTIC_REPOSITORY -Recurse -File | Measure-Object Length -Sum).Sum
    Write-Log ("=== Бэкап завершён успешно: db-{0}.sqlite3, размер репозитория {1:N1} МБ" -f $stamp, ($repoBytes / 1MB))
    exit 0
}
catch {
    Write-Log ("!!! ОШИБКА: " + $_.Exception.Message)
    exit 1
}
