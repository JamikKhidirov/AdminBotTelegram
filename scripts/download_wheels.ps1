#Requires -Version 5.1
<#
    Скачивает все колёса зависимостей в wheels/ для офлайн-установки.
    Колёса платформозависимые: на Windows скачиваются win_amd64,
    на Linux/macOS — свои. Для Docker они не нужны.
#>
$ErrorActionPreference = "Stop"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $Root

$VenvPython = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    throw "Сначала выполните scripts\bootstrap.ps1"
}

New-Item -ItemType Directory -Force -Path wheels | Out-Null
& $VenvPython -m pip download -r requirements.txt -d wheels
Write-Host "Готово. Колёса лежат в $Root\wheels"
