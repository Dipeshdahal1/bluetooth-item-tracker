# Puts the tracker page on the Pi, private to your own devices. Asks for the Pi password, because adding a service needs it.
$root = Split-Path $PSScriptRoot
$user = if ($env:TRACKER_PI_USER) { $env:TRACKER_PI_USER } else { 'pi' }
$pi = 'tracker.local'
if (-not (Test-NetConnection $pi -Port 22 -InformationLevel Quiet -WarningAction SilentlyContinue)) {
    $saved = "$root\app\.pi-address"
    if (Test-Path $saved) { $pi = (Get-Content $saved -Raw).Trim() }
}
$opt = @('-i', "$env:USERPROFILE\.ssh\tracker_pi", '-o', 'IdentitiesOnly=yes', '-o', 'HostKeyAlias=tracker.local')
$to = "$user@$pi"
ssh @opt $to "rm -rf ~/tracker-page; mkdir -m 700 ~/tracker-page"
scp -q -r @opt "$root\app" "$root\pi\page\install.sh" "$root\pi\page\tracker-page.service" "${to}:tracker-page/"
if ($LASTEXITCODE -eq 0) { scp -q -r @opt "$root\pi\beep" "${to}:tracker-page/" }
if ($LASTEXITCODE -eq 0) { scp -q @opt "$root\keys\tag1\output\tag1_devices.json" "${to}:tracker-page/devices.json" }
if ($LASTEXITCODE -ne 0) { Write-Host "Could not copy the files. See the message above."; return }

# Opens the Tailscale sign-in page in the browser as soon as the Pi asks for it.
$job = Start-Job -ArgumentList $opt, $to {
    param($opt, $to)
    1..200 | ForEach-Object {
        $m = [regex]::Match((ssh @opt -o BatchMode=yes $to "cat ~/tracker-page/login.txt 2>/dev/null" | Out-String), 'https://login\.tailscale\.com/[A-Za-z0-9/_-]+')
        if ($m.Success) { Start-Process $m.Value; break }
        Start-Sleep 3
    }
}
Write-Host "Type your Pi password when asked, then press Enter. Nothing shows while you type."
# The clean-up runs in the same connection, so a missed name lookup can't skip it.
ssh -t @opt $to "sudo -p 'Pi password: ' bash ~/tracker-page/install.sh; r=`$?; rm -rf ~/tracker-page; exit `$r"
$ok = $LASTEXITCODE -eq 0
Stop-Job $job; Remove-Job $job
if ($ok) { Write-Host "Done. You can close this window." } else { Write-Host "That didn't work. See the message above." }
