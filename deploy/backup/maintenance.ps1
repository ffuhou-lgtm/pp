# -*- coding: utf-8 -*-
<#
Еженедельное обслуживание репозитория restic:
- forget --prune: оставить 7 дневных, 4 недельных и 6 месячных снимков;
- check --read-data-subset=5%: проверить структуру и часть данных репозитория;
- snapshots: показать список оставшихся снимков.

Запуск:
    powershell -NoProfile -ExecutionPolicy Bypass -File deploy\backup\maintenance.ps1
#>
param(
    [string]$RepoDir = 'C:\Users\GamePC\Backups\gt-restic',
    [string]$PassFile = 'C:\Users\GamePC\.restic\gt-pass.txt',
    [string]$Restic = 'restic'
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$site = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
if (-not $env:RESTIC_REPOSITORY) { $env:RESTIC_REPOSITORY = $RepoDir }
if (-not $env:RESTIC_PASSWORD_FILE) { $env:RESTIC_PASSWORD_FILE = $PassFile }

$logDir = Join-Path $site 'logs\backup'
New-Item -ItemType Directory -Force $logDir | Out-Null
$log = Join-Path $logDir 'maintenance.log'

function Write-Log([string]$text) {
    $line = "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')  $text"
    Write-Output $line
    Add-Content -Path $log -Value $line -Encoding UTF8
}

function Invoke-Restic([string[]]$resticArgs, [string]$title) {
    Write-Log "--- $title"
    $out = & $Restic @resticArgs 2>&1 | Out-String
    Add-Content -Path $log -Value $out.TrimEnd() -Encoding UTF8
    Write-Output $out.TrimEnd()
    if ($LASTEXITCODE -ne 0) { throw "restic $($resticArgs[0]) завершился с кодом $LASTEXITCODE" }
}

try {
    Write-Log "=== Обслуживание репозитория начато"
    Invoke-Restic @('forget', '--tag', 'daily', '--keep-daily', '7', '--keep-weekly', '4', '--keep-monthly', '6', '--prune') 'Ротация снимков'
    Invoke-Restic @('check', '--read-data-subset=5%') 'Проверка целостности'
    Invoke-Restic @('snapshots') 'Список снимков'
    Write-Log "=== Обслуживание завершено успешно"
    exit 0
}
catch {
    Write-Log ("!!! ОШИБКА: " + $_.Exception.Message)
    exit 1
}
