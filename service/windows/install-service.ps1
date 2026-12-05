#Requires -RunAsAdministrator
<#
    Устанавливает бота как настоящую службу Windows через NSSM.

    NSSM (Non-Sucking Service Manager) — бесплатная утилита, которая превращает
    обычный exe в службу. Скачать: https://nssm.cc/download
    Распакуйте nssm.exe (win64) в PATH или передайте путь:

        .\install-service.ps1 -Nssm "C:\tools\nssm\nssm.exe"

    Запускать из PowerShell от имени администратора.
#>
[CmdletBinding()]
param(
    [string]$ServiceName = "TelegramDeletedSaver",
    [string]$Nssm = "nssm.exe"
)

$ErrorActionPreference = "Stop"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Python = Join-Path $Root ".venv\Scripts\python.exe"
$RunPy = Join-Path $Root "run.py"
$DataDir = Join-Path $Root "data"

foreach ($path in @($Python, $RunPy)) {
    if (-not (Test-Path $path)) {
        throw "Не найдено: $path`nСначала создайте .venv и установите зависимости (см. README)."
    }
}

$nssmCmd = Get-Command $Nssm -ErrorAction SilentlyContinue
if (-not $nssmCmd) {
    throw "nssm.exe не найден. Скачайте с https://nssm.cc/download и укажите путь через -Nssm."
}

New-Item -ItemType Directory -Force -Path $DataDir | Out-Null

# Переустановка, если служба уже существует
& $nssmCmd.Source stop $ServiceName 2>$null | Out-Null
& $nssmCmd.Source remove $ServiceName confirm 2>$null | Out-Null

& $nssmCmd.Source install $ServiceName $Python "`"$RunPy`""
& $nssmCmd.Source set $ServiceName AppDirectory $Root
& $nssmCmd.Source set $ServiceName DisplayName "Telegram Deleted Saver"
& $nssmCmd.Source set $ServiceName Description "Следит за удалёнными сообщениями в Telegram и присылает их владельцу."
& $nssmCmd.Source set $ServiceName Start SERVICE_AUTO_START
& $nssmCmd.Source set $ServiceName AppStdout (Join-Path $DataDir "service-out.log")
& $nssmCmd.Source set $ServiceName AppStderr (Join-Path $DataDir "service-err.log")
& $nssmCmd.Source set $ServiceName AppRotateFiles 1
& $nssmCmd.Source set $ServiceName AppRotateBytes 10485760
& $nssmCmd.Source set $ServiceName AppExit Default Restart
& $nssmCmd.Source set $ServiceName AppRestartDelay 5000
& $nssmCmd.Source set $ServiceName AppEnvironmentExtra "PYTHONUTF8=1"
& $nssmCmd.Source start $ServiceName

Write-Host ""
Write-Host "Готово. Служба '$ServiceName' установлена и запущена."
Write-Host "Проверить: Get-Service $ServiceName"
Write-Host "Логи:      $DataDir\bot.log, service-out.log, service-err.log"
Write-Host "Удалить:   .\uninstall-service.ps1"
