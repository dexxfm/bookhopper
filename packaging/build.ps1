# Builds the Windows program and its installer, from the repository folder:
#
#     powershell -ExecutionPolicy Bypass -File packaging\build.ps1
#
# Needs Python with Bookhopper's requirements, and the .NET SDK (for WiX). Makes
# dist\Bookhopper\Bookhopper.exe and dist\Bookhopper-<version>.msi.
#   -SkipExe          use the dist\Bookhopper folder that's already there
#   -Version 1.2.3    give the installer another version (the build's own test uses this)
param([switch]$SkipExe, [string]$Version = "")

$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
$WixVersion = "5.0.2"

if (-not $Version) { $Version = (python -c "import bookhopper; print(bookhopper.__version__)").Trim() }
if ($Version -notmatch '^\d+\.\d+\.\d+$') { throw "An MSI version is three numbers, not '$Version'" }

if (-not $SkipExe) {
    pyinstaller --noconfirm packaging/bookhopper.spec
    if ($LASTEXITCODE) { throw "PyInstaller failed" }
}
if (-not (Test-Path dist\Bookhopper\Bookhopper.exe)) { throw "dist\Bookhopper\Bookhopper.exe is missing" }

$env:PATH += ";$env:USERPROFILE\.dotnet\tools"
if (-not (Get-Command wix -ErrorAction SilentlyContinue)) {
    dotnet tool install --global wix --version $WixVersion
    if ($LASTEXITCODE) { throw "Installing WiX failed" }
}
if (-not ((wix extension list -g) -match "WixToolset.UI.wixext $WixVersion")) {
    wix extension add -g "WixToolset.UI.wixext/$WixVersion"
    if ($LASTEXITCODE) { throw "Adding WiX's UI extension failed" }
}

$msi = "dist\Bookhopper-$Version.msi"
# A full path: WiX looks for relative ones next to the .wxs file
$app = (Resolve-Path dist\Bookhopper).Path
$ErrorActionPreference = "Continue"     # Windows PowerShell would stop at WiX's first warning
$out = wix build packaging\bookhopper.wxs -arch x64 -ext WixToolset.UI.wixext `
    -d "Version=$Version" -bindpath "app=$app" -o $msi 2>&1 | ForEach-Object { "$_" }
$code = $LASTEXITCODE
$ErrorActionPreference = "Stop"
$out | Write-Output
if ($code) { throw "wix build failed" }
# Not finding the program folder is only a warning to WiX, but it makes an empty installer
if ($out -match "WIX8601") { throw "WiX couldn't find the files in $app" }
Write-Output "Built $msi"
