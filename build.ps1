param(
    [string]$DistPath = 'dist',
    [string]$PythonExe = (Join-Path $PSScriptRoot '.venv\Scripts\python.exe')
)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if (-not (Test-Path -LiteralPath $PythonExe)) {
    throw 'Create .venv and install requirements-build.txt before building.'
}
$env:PYTHONIOENCODING = 'utf-8'
$basePython = & $PythonExe -c 'import sys; print(sys.base_prefix)'
if ($LASTEXITCODE -ne 0) { throw 'Cannot find the base Python installation.' }
$buildOriginalPath = $env:PATH
try {
    $env:PATH = "$env:SystemRoot\System32;$env:SystemRoot;$basePython;$(Split-Path -Parent $PythonExe)"
    & $PythonExe -m PyInstaller --noconfirm --clean --windowed --onedir --name ZhiGeng --distpath $DistPath --icon assets\zhigeng.ico --add-data 'assets;assets' --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtWebEngineWidgets --exclude-module PySide6.QtWebEngineQuick app.py
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }
} finally {
    $env:PATH = $buildOriginalPath
}
Copy-Item -LiteralPath (Join-Path $PSScriptRoot '使用说明.txt') -Destination (Join-Path (Join-Path $PSScriptRoot $DistPath) 'ZhiGeng\使用说明.txt') -Force
Write-Output (Join-Path (Join-Path $PSScriptRoot $DistPath) 'ZhiGeng\ZhiGeng.exe')
