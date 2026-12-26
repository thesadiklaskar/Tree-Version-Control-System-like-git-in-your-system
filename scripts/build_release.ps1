<#
.SYNOPSIS
    Build TreeVCS standalone executable (tree.exe) and Windows Setup Installer.
.DESCRIPTION
    Built and licensed by Sadik Laskar.
#>
param(
    [string]$Version = "2.0.0"
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$DistDir = Join-Path $RepoRoot "releases\v$Version"

Write-Host "==> Generating TreeVCS & .treeignore icons..." -ForegroundColor Cyan
python (Join-Path $PSScriptRoot "generate_icons.py")

Write-Host "==> Running automated test suite..." -ForegroundColor Cyan
python -m unittest discover -s (Join-Path $RepoRoot "tests") -v
if ($LASTEXITCODE -ne 0) { throw "Unit tests failed!" }

Write-Host "==> Building standalone tree.exe with PyInstaller..." -ForegroundColor Cyan
$SrcDir = Join-Path $RepoRoot "src"
$IconFile = Join-Path $PSScriptRoot "app_icon.ico"
$VersionFile = Join-Path $RepoRoot "version.txt"
$WorkDir = Join-Path $RepoRoot "build"
$EntryScript = Join-Path $SrcDir "tree.py"

New-Item -ItemType Directory -Force -Path $DistDir | Out-Null
python -m PyInstaller `
    --onefile `
    --noconfirm `
    --clean `
    --paths $SrcDir `
    --name tree `
    --icon $IconFile `
    --version-file $VersionFile `
    --distpath $DistDir `
    --workpath $WorkDir `
    --specpath $WorkDir `
    $EntryScript

if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed!" }

$IsccCandidates = @(
    "${env:ProgramFiles(x86)}\Inno Setup 7\ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles}\Inno Setup 7\ISCC.exe",
    "${env:ProgramFiles}\Inno Setup 6\ISCC.exe"
)
$Iscc = $IsccCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1

if ($Iscc) {
    Write-Host "==> Compiling Windows Setup Installer via Inno Setup..." -ForegroundColor Cyan
    & $Iscc (Join-Path $PSScriptRoot "installer_script.iss")
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup compilation failed!" }
    Write-Host "==> Build complete! Artifacts in $DistDir" -ForegroundColor Green
} else {
    Write-Warning "Inno Setup (ISCC.exe) not found. tree.exe built in $DistDir; install Inno Setup 6+ to compile tree_installer_v$Version.exe."
}
