# -*- coding: utf-8 -*-
<#
Регистрирует в Планировщике Windows три задачи:
- «GOLDENTOMORROW site backup»       — ежедневно в 03:30, резервная копия;
- «GOLDENTOMORROW site maintenance»  — по воскресеньям в 04:30, ротация и проверка;
- «GOLDENTOMORROW site restore check» — по воскресеньям в 05:00, тестовое восстановление.

Задачи выполняются от имени текущего пользователя, когда он вошёл в Windows.
Пропущенный запуск (компьютер был выключен) выполняется при первой возможности.

Запуск:
    powershell -NoProfile -ExecutionPolicy Bypass -File deploy\backup\register_tasks.ps1
#>
$ErrorActionPreference = 'Stop'

function Register-GtTask {
    param(
        [string]$Name,
        [string]$Script,
        [object]$Trigger,
        [string]$Description
    )
    $action = New-ScheduledTaskAction -Execute 'powershell.exe' `
        -Argument ('-NoProfile -ExecutionPolicy Bypass -File "{0}"' -f $Script)
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable `
        -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 15)
    Register-ScheduledTask -TaskName $Name -Action $action -Trigger $Trigger `
        -Settings $settings -Description $Description -Force | Out-Null
    Write-Output "Задача зарегистрирована: $Name"
}

$backup = Join-Path $PSScriptRoot 'backup.ps1'
$maint = Join-Path $PSScriptRoot 'maintenance.ps1'
$check = Join-Path $PSScriptRoot 'restore_check.ps1'

Register-GtTask -Name 'GOLDENTOMORROW site backup' -Script $backup `
    -Trigger (New-ScheduledTaskTrigger -Daily -At '03:30') `
    -Description 'Резервная копия сайта GOLDENTOMORROW: снимок базы SQLite и media в restic'

Register-GtTask -Name 'GOLDENTOMORROW site maintenance' -Script $maint `
    -Trigger (New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At '04:30') `
    -Description 'Обслуживание репозитория restic: ротация снимков, проверка целостности'

Register-GtTask -Name 'GOLDENTOMORROW site restore check' -Script $check `
    -Trigger (New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At '05:00') `
    -Description 'Тестовое восстановление последней копии во временную папку и проверка базы и media'
