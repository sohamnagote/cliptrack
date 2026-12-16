$ErrorActionPreference = "Stop"
$sdk = $env:ANDROID_HOME
if (-not $sdk) { $sdk = "$env:LOCALAPPDATA\Android\Sdk" }
$adb = "$sdk\platform-tools\adb.exe"
$emu = "$sdk\emulator\emulator.exe"

$existing = & $adb devices | Select-String "emulator-"
if (-not $existing) {
    Start-Process -FilePath $emu -ArgumentList @("-avd", "ClipTrack_S23", "-no-snapshot-load", "-gpu", "auto") -WindowStyle Normal
}

& $adb wait-for-device
for ($i = 0; $i -lt 90; $i++) {
    $boot = (& $adb shell getprop sys.boot_completed 2>$null).Trim()
    if ($boot -eq "1") {
        Write-Host "ClipTrack_S23 emulator booted cleanly."
        exit 0
    }
    Start-Sleep -Seconds 2
}
throw "Emulator did not finish booting in time."
