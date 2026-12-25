# Loads the beep version of the tracker firmware onto the ESP32. The tracking key stays the same.
# Build it first with: pio run -d firmware/tag
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$esptool = (Get-Command esptool -ErrorAction Stop).Source  # pip install esptool
$fw = "$root\firmware\tag\.pio\build\esp32dev"
$key = "$root\keys\tag1\output\tag1_keyfile"
$secret = "$root\keys\tag1\beep_secret"
foreach ($f in "$fw\bootloader.bin", "$fw\partitions.bin", "$fw\firmware.bin", $key, $secret) { if (-not (Test-Path $f)) { Write-Host "Missing file: $f"; exit 1 } }
$ports = @(Get-PnpDevice -Class Ports -PresentOnly -ErrorAction SilentlyContinue | Where-Object { $_.InstanceId -like 'USB*' -and $_.FriendlyName -match '\(COM\d+\)' })
if ($ports.Count -ne 1) { Write-Host "Expected exactly one USB board but found $($ports.Count)."; exit 1 }
$com = [regex]::Match($ports[0].FriendlyName, 'COM\d+').Value
& $esptool --chip esp32 --port $com write-flash 0x1000 "$fw\bootloader.bin" 0x8000 "$fw\partitions.bin" 0x10000 "$fw\firmware.bin" 0x110000 $key 0x111000 $secret
exit $LASTEXITCODE