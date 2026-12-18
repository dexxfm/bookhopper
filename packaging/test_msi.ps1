# Installs, upgrades, downgrades and uninstalls the MSI and checks each step (CI runs this
# on a throwaway Windows machine; it installs into Program Files for real).
#     packaging\test_msi.ps1 -Old dist\Bookhopper-0.1.0.msi -New dist\Bookhopper-99.0.0.msi
param([Parameter(Mandatory)][string]$Old, [Parameter(Mandatory)][string]$New)

$ErrorActionPreference = "Stop"
# msiexec wants full Windows paths
$Old = (Resolve-Path $Old).Path
$New = (Resolve-Path $New).Path
$folder = Join-Path $env:ProgramFiles "Bookhopper"
$exe = Join-Path $folder "Bookhopper.exe"
$shortcut = Join-Path $env:ProgramData "Microsoft\Windows\Start Menu\Programs\Bookhopper.lnk"

function Msi([string]$what, [string]$file, [switch]$ShouldFail) {
    $log = "$file.$what.log"
    $p = Start-Process msiexec.exe -ArgumentList "/$what `"$file`" /qn /norestart /l*v `"$log`"" -Wait -PassThru
    Write-Output "     msiexec /$what $(Split-Path -Leaf $file) -> exit code $($p.ExitCode)" | Out-Host
    if ($p.ExitCode -ne 0 -and -not $ShouldFail -and (Test-Path $log)) {
        # The lines around the failure ("return value 3"), or the end of the log
        $lines = Get-Content $log
        $at = ($lines | Select-String -Pattern "return value 3" | Select-Object -First 1).LineNumber
        if ($at) { $lines[[Math]::Max(0, $at - 30)..($at + 2)] | Out-Host } else { $lines | Select-Object -Last 30 | Out-Host }
    }
    return $p.ExitCode
}
function Entries {
    @(Get-ItemProperty HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\* -ErrorAction SilentlyContinue |
      Where-Object { $_.DisplayName -eq "Bookhopper" })
}
function Check([bool]$ok, [string]$what) {
    if ($ok) { Write-Output "ok   $what" } else { Write-Output "FAIL $what"; $script:failed = $true }
}
$failed = $false
$oldVersion = [regex]::Match($Old, '\d+\.\d+\.\d+').Value
$newVersion = [regex]::Match($New, '\d+\.\d+\.\d+').Value

Check ((Msi "i" $Old) -eq 0) "install $oldVersion"
Check (Test-Path $exe) "Bookhopper.exe in $folder"
Check (Test-Path (Join-Path $folder "_internal\bookhopper\calibre_lookup.py")) "bundled files installed"
Check (Test-Path $shortcut) "Start menu shortcut"
$e = Entries
Check ($e.Count -eq 1 -and $e[0].DisplayVersion -eq $oldVersion) "one Installed apps entry, version $oldVersion"
# Installed apps shows the icon Windows Installer keeps for the product (ARPPRODUCTICON)
$product = @(Get-ItemProperty HKLM:\SOFTWARE\Classes\Installer\Products\* -ErrorAction SilentlyContinue |
             Where-Object { $_.ProductName -eq "Bookhopper" })
Check ($product.Count -eq 1 -and $product[0].ProductIcon -and (Test-Path $product[0].ProductIcon)) "Installed apps entry has the icon"

$report = Join-Path $env:TEMP "bookhopper-smoke.txt"
$env:BOOKHOPPER_SMOKE = $report
$p = Start-Process $exe -Wait -PassThru
Remove-Item Env:BOOKHOPPER_SMOKE
if (Test-Path $report) { Get-Content $report }
Check ($p.ExitCode -eq 0) "installed program starts and finds its files"

Check ((Msi "i" $New) -eq 0) "upgrade to $newVersion"
$e = Entries
Check ($e.Count -eq 1 -and $e[0].DisplayVersion -eq $newVersion) "upgrade replaced $oldVersion (one entry, $newVersion)"
Check (Test-Path $exe) "Bookhopper.exe still there after the upgrade"

Check ((Msi "i" $Old -ShouldFail) -eq 1603) "installing $oldVersion over $newVersion is refused"
$e = Entries
Check ($e.Count -eq 1 -and $e[0].DisplayVersion -eq $newVersion) "$newVersion still installed"

Check ((Msi "x" $New) -eq 0) "uninstall"
Check (-not (Test-Path $folder)) "$folder removed"
Check (-not (Test-Path $shortcut)) "shortcut removed"
Check ((Entries).Count -eq 0) "Installed apps entry removed"

if ($failed) { exit 1 }
