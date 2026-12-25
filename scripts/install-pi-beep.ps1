# Installs the beep button on the Pi. Asks for the Pi password, because adding a service there needs it.
$root = Split-Path $PSScriptRoot
$user = if ($env:TRACKER_PI_USER) { $env:TRACKER_PI_USER } else { 'pi' }
$opt = @('-i', "$env:USERPROFILE\.ssh\tracker_pi", '-o', 'IdentitiesOnly=yes')
ssh @opt $user@tracker.local "rm -rf ~/tracker-beep; mkdir -m 700 ~/tracker-beep"
$b = "$root\pi\beep"
scp -q @opt "$b\frames.py" "$b\radio.py" "$b\server.py" "$b\strength.py" "$b\page.html" "$b\tracker-beep.service" "$b\install.sh" "$root\keys\tag1\beep_secret" ${user}@tracker.local:tracker-beep/
if ($LASTEXITCODE -ne 0) { Write-Host "Could not copy the files. See the message above."; return }
Write-Host "Type your Pi password when asked, then press Enter. Nothing shows while you type."
ssh -t @opt $user@tracker.local "sudo -p 'Pi password: ' bash ~/tracker-beep/install.sh"
if ($LASTEXITCODE -eq 0) { Write-Host "Done. You can close this window." } else { Write-Host "That didn't work. See the message above." }