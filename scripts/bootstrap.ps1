#Requires -Version 5.1
<#
    Создаёт .venv внутри проекта и ставит зависимости.
    Если рядом есть папка wheels/ — установка идёт офлайн из неё.
#>
$ErrorActionPreference = "Stop"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $Root

if (-not (Test-Path ".venv")) {
    Write-Host "Создаю .venv..."
    python -m venv .venv
}

$VenvPython = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    throw "Не найден $VenvPython"
}

& $VenvPython -m pip install --upgrade pip

if (Test-Path "wheels") {
    Write-Host "Ставлю зависимости офлайн из wheels/..."
    & $VenvPython -m pip install --no-index --find-links wheels -r requirements.txt
} else {
    Write-Host "Ставлю зависимости из PyPI..."
    & $VenvPython -m pip install -r requirements.txt
}

& $VenvPython -m pip check
Write-Host ""
Write-Host "Готово. Запуск: .\run.bat  (или .\.venv\Scripts\python.exe run.py)"
