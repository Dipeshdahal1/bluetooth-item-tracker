#!/bin/bash
# Installs the beep button service on the Pi. Run as root from the folder that was copied over.
set -euo pipefail
cd "$(dirname "$0")"
# A real account, because the Pi's message bus refuses systemd's temporary ones.
id tracker-beep >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin tracker-beep
# Keeps the version that works right now, to go back to by itself if the new one won't start.
last=/opt/tracker-beep-last-working
if curl -fsS -m 5 http://localhost:8080/status >/dev/null 2>&1; then
  rm -rf "$last"
  cp -a /opt/tracker-beep "$last"
  cp /etc/systemd/system/tracker-beep.service "$last/"
fi
install -d -m 0755 /opt/tracker-beep
install -m 0644 frames.py radio.py server.py strength.py page.html /opt/tracker-beep/
install -d -m 0700 /etc/tracker-beep
# An update leaves the secret that is already there alone.
if [ -e beep_secret ]; then install -m 0600 beep_secret /etc/tracker-beep/secret; fi
install -m 0644 tracker-beep.service /etc/systemd/system/tracker-beep.service
rm -f beep_secret
systemctl daemon-reload
systemctl enable tracker-beep
systemctl reset-failed tracker-beep 2>/dev/null || true
systemctl restart tracker-beep
sleep 6
if ! curl -fsS http://localhost:8080/status; then
  journalctl -u tracker-beep -n 15 --no-pager -o cat
  if [ -d "$last" ]; then
    systemctl stop tracker-beep
    rm -rf /opt/tracker-beep
    cp -a "$last" /opt/tracker-beep
    mv /opt/tracker-beep/tracker-beep.service /etc/systemd/system/tracker-beep.service
    systemctl daemon-reload
    systemctl reset-failed tracker-beep 2>/dev/null || true
    systemctl start tracker-beep
    echo "The new beep service didn't start, so the last working one was put back."
  fi
  exit 1
fi
echo