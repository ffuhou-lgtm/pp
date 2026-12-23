# -*- coding: utf-8 -*-
<#
Еженедельная проверка безопасности и состояния сайта GOLDENTOMORROW:
1. manage.py security_report — события безопасности за 7 дней;
2. manage.py healthcheck — база, бэкапы, проверка восстановления, диски;
3. pip-audit — известные уязвимости в зависимостях из requirements.txt.

Результат пишется в logs\security\weekly-ГГГГ-ММ-ДД.txt, ход — в weekly.log.
Код возврата 1 — healthcheck нашёл критичную проблему (например, давно не
было резервной копии). Найденные pip-audit уязвимости только записываются
в сводку: у части пакетов исправленной версии ещё нет.

Запуск:
    powershell -NoProfile -ExecutionPolicy Bypass -File deploy\security\weekly.ps1
#>
param(
    [int]$Days = 7
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONUTF8 = '1'

$site = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
Set-Location $site
$py = Join-Path $site 'venv\Scripts\python.exe'
if (-not (Test-Path $py)) { throw 'Нет venv. Сначала выполните deploy\install.ps1' }

$logs = Join-Path $site 'logs\security'
New-Item -ItemType Directory -Force -Path $logs | Out-Null
$out = Join-Path $logs ('weekly-' + (Get-Date -Format 'yyyy-MM-dd') + '.txt')
$log = Join-Path $logs 'weekly.log'

function Write-Log([string]$text) {
    $line = (Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + '  ' + $text
    Add-Content -Path $log -Value $line -Encoding UTF8
    Write-Output $line
}

Write-Log '=== Еженедельная проверка начата'

$lines = @()
$lines += 'Еженедельная проверка безопасности сайта GOLDENTOMORROW'
$lines += 'Дата: ' + (Get-Date -Format 'dd.MM.yyyy HH:mm')
$lines += ''

# У python-команд бывают предупреждения в stderr, а pip-audit пишет туда отчёт:
# при ErrorActionPreference=Stop PowerShell 5.1 принял бы stderr за сбой скрипта.
$строгий = $ErrorActionPreference
$ErrorActionPreference = 'Continue'

$lines += "--- 1. События безопасности за $Days дн. (manage.py security_report)"
$report = & $py manage.py security_report --days $Days 2>&1 | Out-String
$lines += $report.TrimEnd()
$lines += ''

$lines += '--- 2. Состояние сайта (manage.py healthcheck)'
$check = & $py manage.py healthcheck 2>&1 | Out-String
$healthCode = $LASTEXITCODE
$lines += $check.TrimEnd()
$lines += "Код healthcheck: $healthCode"
$lines += ''

$lines += '--- 3. Уязвимости зависимостей (pip-audit)'
# pip-audit пишет отчёт в stderr, а PowerShell 5.1 при 2>&1 превращает
# stderr в объекты ошибок с текстом исключения. Поэтому потоки пишем
# во временные файлы и склеиваем уже готовый текст.
$tmpOut = Join-Path $env:TEMP ('gt-audit-out-' + [guid]::NewGuid().ToString('N') + '.txt')
$tmpErr = Join-Path $env:TEMP ('gt-audit-err-' + [guid]::NewGuid().ToString('N') + '.txt')
$auditProc = Start-Process -FilePath $py -WorkingDirectory $site `
    -ArgumentList @('-m', 'pip_audit', '-r', 'requirements.txt', '--progress-spinner', 'off') `
    -NoNewWindow -Wait -PassThru -RedirectStandardOutput $tmpOut -RedirectStandardError $tmpErr
$auditCode = $auditProc.ExitCode
$audit = @(
    (Get-Content -Path $tmpOut -Raw -Encoding UTF8 -ErrorAction SilentlyContinue),
    (Get-Content -Path $tmpErr -Raw -Encoding UTF8 -ErrorAction SilentlyContinue)
) -join "`n"
Remove-Item -Path $tmpOut, $tmpErr -ErrorAction SilentlyContinue
$ErrorActionPreference = $строгий
$lines += $audit.TrimEnd()
$lines += "Код pip-audit: $auditCode"
$lines += ''
$lines += ('Принятый риск: на 23.12.2026 у Pillow 13.0.0 известна уязвимость CVE-2026-137940 ' +
           'без исправленной версии; загрузка фото закрыта проверкой формата и размера, ' +
           'фото загружают только сотрудники. См. docs\РЕГЛАМЕНТ_ЗАЩИТЫ_ИР.md.')

$lines | Set-Content -Path $out -Encoding UTF8
Write-Log "Сводка записана: $out"

if ($auditCode -ne 0) {
    Write-Log "pip-audit сообщил об уязвимостях (код $auditCode) — подробности в сводке"
}
if ($healthCode -ne 0) {
    Write-Log "=== Проверка завершена с замечанием: healthcheck вернул $healthCode"
    exit 1
}
Write-Log '=== Проверка завершена успешно'
exit 0
