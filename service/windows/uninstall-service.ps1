#Requires -RunAsAdministrator
[CmdletBinding()]
param(
    [string]$ServiceName = "TelegramDeletedSaver",
    [string]$Nssm = "nssm.exe",
    [string]$TaskName = "TelegramDeletedSaver"
)

$ErrorActionPreference = "Continue"

$nssmCmd = Get-Command $Nssm -ErrorAction SilentlyContinue
if ($nssmCmd) {
    & $nssmCmd.Source stop $ServiceName 2>$null | Out-Null
    & $nssmCmd.Source remove $ServiceName confirm 2>$null | Out-Null
    Write-Host "Служба '$ServiceName' удалена (если существовала)."
}

$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($task) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Задача '$TaskName' удалена."
}

Write-Host "Готово."
