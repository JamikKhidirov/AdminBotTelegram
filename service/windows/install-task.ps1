#Requires -RunAsAdministrator
<#
    Альтернатива NSSM: задача в Планировщике Windows, запускается при входе
    пользователя в фоне (без окна консоли, через pythonw.exe).
#>
[CmdletBinding()]
param(
    [string]$TaskName = "TelegramDeletedSaver"
)

$ErrorActionPreference = "Stop"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Pythonw = Join-Path $Root ".venv\Scripts\pythonw.exe"
$RunPy = Join-Path $Root "run.py"

if (-not (Test-Path $Pythonw)) {
    throw "Не найдено: $Pythonw`nСначала создайте .venv и установите зависимости (см. README)."
}

$action = New-ScheduledTaskAction -Execute $Pythonw -Argument "`"$RunPy`"" -WorkingDirectory $Root
$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 5 `
    -RestartInterval (New-TimeSpan -Minutes 1)

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Description "Telegram Deleted Saver: уведомления об удалённых сообщениях" `
    -Force | Out-Null

Start-ScheduledTask -TaskName $TaskName

Write-Host "Готово. Задача '$TaskName' создана и запущена."
Write-Host "Логи: $Root\data\bot.log"
Write-Host "Удалить: Unregister-ScheduledTask -TaskName '$TaskName' -Confirm:`$false"
