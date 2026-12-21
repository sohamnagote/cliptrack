$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

Write-Host "Step 1: Building frontend & icons..."
& "$PSScriptRoot\build.ps1"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Step 2: Running PyInstaller onedir (--noconsole)..."
& "$Root\.venv\Scripts\pyinstaller.exe" --noconfirm --clean "$Root\installer\ClipTrack.spec"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Step 3: Creating Portable folder build..."
$PortableDir = "$Root\dist\ClipTrack-Portable"
if (Test-Path $PortableDir) { Remove-Item -Recurse -Force $PortableDir }
Copy-Item -Recurse -Force "$Root\dist\ClipTrack" $PortableDir

Write-Host "Step 4: Building Inno Setup installer (ClipTrack-Setup.exe)..."
$IsccCandidates = @(
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
)
$Iscc = $IsccCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $Iscc) {
    throw "ISCC.exe (Inno Setup 6) not found. Please install JRSoftware.InnoSetup."
}

$Version = (Get-Content "$Root\VERSION" -Raw).Trim()
Write-Host "Packaging ClipTrack v$Version..."
New-Item -ItemType Directory -Force -Path "$Root\dist\installer" | Out-Null
& $Iscc "/DMyAppVersion=$Version" "$Root\installer\ClipTrack.iss"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Copy-Item -Force "$Root\dist\installer\ClipTrack-Setup.exe" "$Root\dist\installer\ClipTrack-Setup-$Version.exe"

Write-Host "Packaging finished!"
Write-Host "Installer: $Root\dist\installer\ClipTrack-Setup.exe"
Write-Host "Portable:  $PortableDir"
