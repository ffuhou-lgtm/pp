# -*- coding: utf-8 -*-
<#
Регистрирует в Планировщике Windows задачу
«GOLDENTOMORROW site security weekly» — каждый понедельник в 06:00.

Задача запускает deploy\security\weekly.ps1: сводку событий безопасности,
healthcheck и pip-audit. Пропущенный запуск выполняется при первой возможности.

Запуск:
    powershell -NoProfile -ExecutionPolicy Bypass -File deploy\security\register_task.ps1
#>
$ErrorActionPreference = 'Stop'

$script = Join-Path $PSScriptRoot 'weekly.ps1'
$name = 'GOLDENTOMORROW site security weekly'
$action = New-ScheduledTaskAction -Execute 'powershell.exe' `
    -Argument ('-NoProfile -ExecutionPolicy Bypass -File "{0}"' -f $script)
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday -At '06:00'
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -RestartCount 2 -RestartInterval (New-TimeSpan -Minutes 30)
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger `
    -Settings $settings `
    -Description 'Еженедельная сводка безопасности: журнал событий, healthcheck, pip-audit' `
    -Force | Out-Null
Write-Output "Задача зарегистрирована: $name"
