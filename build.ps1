<#
.SYNOPSIS
    Build the portable MaintenanceTool (runs as a normal user; no administrator rights needed anywhere).
.PARAMETER Mode
    onefile = dist\onefile\MaintenanceTool.exe (single file)
    onedir  = dist\onedir\MaintenanceTool\MaintenanceTool.exe (folder; starts faster, fewer antivirus issues)
    both    = build both (default)
.PARAMETER SkipTests
    Do not run the unit tests before building.
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\build.ps1
#>
param(
    [ValidateSet("onefile", "onedir", "both")][string]$Mode = "both",
    [switch]$SkipTests
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$py = ".\.venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Write-Host "Creating virtual environment (.venv)..."
    py -3.14 -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "Python 3.14 not found: install it from python.org (per-user install needs no admin)" }
}
& $py -m pip install --disable-pip-version-check -q -r requirements.txt -r requirements-dev.txt
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

if (-not $SkipTests) {
    & $py -m pytest tests\unit -q
    if ($LASTEXITCODE -ne 0) { throw "unit tests failed - build aborted" }
}

& $py tools\make_icon.py assets\app.ico
if ($LASTEXITCODE -ne 0) { throw "icon generation failed" }

$modes = if ($Mode -eq "both") { @("onefile", "onedir") } else { @($Mode) }
foreach ($m in $modes) {
    Write-Host "=== PyInstaller: $m ==="
    if (Test-Path "dist\$m") { Remove-Item "dist\$m" -Recurse -Force }
    $env:MT_BUILD_MODE = $m
    & $py -m PyInstaller MaintenanceTool.spec --noconfirm --clean --log-level WARN --distpath "dist\$m" --workpath "build\pyinstaller\$m"
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller ($m) failed" }

    $target = if ($m -eq "onefile") { "dist\onefile" } else { "dist\onedir\MaintenanceTool" }
    Copy-Item README.md, BUILD.md -Destination $target -Force
    Copy-Item docs -Destination "$target\docs" -Recurse -Force
    Copy-Item examples -Destination "$target\examples" -Recurse -Force
    New-Item -ItemType Directory -Force "$target\drivers" | Out-Null
    Copy-Item src\maintenance_tool\drivers\_template -Destination "$target\drivers\_template" -Recurse -Force
    Get-ChildItem "$target\drivers\_template" -Recurse -Include __pycache__ | Remove-Item -Recurse -Force
    Copy-Item tools\drivers_README.txt -Destination "$target\drivers\README.txt" -Force
}
Remove-Item Env:MT_BUILD_MODE -ErrorAction SilentlyContinue
# build\pyinstaller only holds PyInstaller's intermediate files (including an exe that cannot run on its own).
Remove-Item "build\pyinstaller" -Recurse -Force -ErrorAction SilentlyContinue

Write-Host ""
Get-ChildItem dist -Recurse -Filter MaintenanceTool.exe | ForEach-Object {
    "{0}  ({1:N1} MB)" -f $_.FullName, ($_.Length / 1MB)
}
