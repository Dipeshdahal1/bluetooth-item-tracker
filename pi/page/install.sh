#!/bin/bash
# Puts the tracker page on the Pi and shares it with the owner's own devices through Tailscale.
# Run as root from the folder that was copied over. Safe to run again.
set -euo pipefail
cd "$(dirname "$0")"

if [ -d beep ]; then
  echo "First: updating the beep and signal service"
  bash beep/install.sh
  echo
fi

echo "1 of 3: installing the page"
# Keeps the first version without best_guess, so it can be put back.
if [ -d /opt/tracker-page ] && [ ! -e /opt/tracker-page/places.py ] && [ ! -e /opt/tracker-page-before-best-guess ]; then
  cp -a /opt/tracker-page /opt/tracker-page-before-best-guess
fi
# The same for the version before the Kalman filter.
if [ -e /opt/tracker-page/places.py ] && [ ! -e /opt/tracker-page/follow.py ] && [ ! -e /opt/tracker-page-before-kalman ]; then
  cp -a /opt/tracker-page /opt/tracker-page-before-kalman
fi
# Keeps the version that works right now, to go back to by itself if the new one won't start.
last=/opt/tracker-page-last-working
if curl -fsS -m 5 http://127.0.0.1:8765/api/alive >/dev/null 2>&1; then
  rm -rf "$last"
  cp -a /opt/tracker-page "$last"
  cp /etc/systemd/system/tracker-page.service "$last/"
fi
rm -rf /opt/tracker-page/static
install -d -m 0755 /opt/tracker-page /opt/tracker-page/static /opt/tracker-page/static/leaflet
install -m 0644 app/app.py app/reports.py app/places.py app/best_guess.py app/to_meters.py app/kalman.py app/has_left.py app/follow.py app/history.py app/distance.py app/usual_places.py app/notify.py /opt/tracker-page/
install -m 0644 app/static/*.* /opt/tracker-page/static/
install -m 0644 app/static/leaflet/* /opt/tracker-page/static/leaflet/
install -d -m 0700 /etc/tracker-page
install -m 0600 devices.json /etc/tracker-page/devices.json
rm -f devices.json
install -m 0644 tracker-page.service /etc/systemd/system/tracker-page.service
systemctl daemon-reload
systemctl enable --quiet tracker-page
systemctl restart tracker-page
sleep 4
if ! curl -fsS http://127.0.0.1:8765/api/alive >/dev/null; then
  journalctl -u tracker-page -n 15 --no-pager -o cat
  if [ -d "$last" ]; then
    systemctl stop tracker-page
    rm -rf /opt/tracker-page
    cp -a "$last" /opt/tracker-page
    mv /opt/tracker-page/tracker-page.service /etc/systemd/system/tracker-page.service
    systemctl daemon-reload
    systemctl start tracker-page
    echo "The new version didn't start, so the last working one was put back."
  fi
  exit 1
fi

echo "2 of 3: installing Tailscale"
if ! command -v tailscale >/dev/null; then
  site=https://pkgs.tailscale.com/stable/debian/trixie
  curl -fsSL $site.noarmor.gpg -o /usr/share/keyrings/tailscale-archive-keyring.gpg
  curl -fsSL $site.tailscale-keyring.list -o /etc/apt/sources.list.d/tailscale.list
  apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq tailscale >/dev/null
fi
systemctl enable --quiet --now tailscaled

echo "3 of 3: connecting the Pi to your Tailscale account"
if tailscale status >/dev/null 2>&1; then
  echo "Already connected."
else
  echo "Your browser will open. Sign in there, or create a free account, then approve the Pi."
  tailscale up --hostname=tracker --accept-dns=false 2>&1 | tee login.txt
fi
tailscale serve --bg --http=80 localhost:8765 >/dev/null
# iPhones only allow notifications over HTTPS. The owner turns that on in Tailscale, because it makes the Pi's name public.
secure=$(tailscale status --json | python3 -c 'import json,sys; print((json.load(sys.stdin).get("CertDomains") or [""])[0])')
if [ -n "$secure" ]; then
  tailscale serve --bg --https=443 localhost:8765 >/dev/null
  echo "Getting the HTTPS certificate. This can take a minute."
  curl -fsS -m 90 --retry 3 --retry-all-errors --resolve "$secure:443:$(tailscale ip -4)" "https://$secure/api/alive" >/dev/null || echo "HTTPS isn't answering yet. Try again in a few minutes."
fi
name=$(tailscale status --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')
echo
echo "Your tracker page: http://$name"
if [ -n "$secure" ]; then echo "With notifications: https://$secure"; else echo "HTTPS is off in Tailscale, so notifications can't work yet."; fi
