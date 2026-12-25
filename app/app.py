"""The tracker page: map, sightings and beep button.

On the PC it answers that PC only and stops when the page is closed. On the Pi (--service) it also answers only the Pi
itself, and Tailscale passes on visits from the owner's own devices.
"""
import argparse
import base64
import gzip
import json
import math
import os
import random
import socket
import statistics
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import distance
import places
import reports
from history import History, PiHistory
from notify import Notifier

HERE = Path(__file__).parent
PORT = 8765
IDLE_MINUTES = 15
CHECK_MINUTES = 30  # how often the Pi looks for new sightings by itself. Apple gives no limit, so stay gentle
FEET = 3.281  # in one meter
LAST_ADDRESS = HERE / ".pi-address"
TYPES = {".png": "image/png", ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".json": "application/manifest+json"}
# These never change under the same name, so phones keep them. The rest of the page is built on each visit.
FILES = {"/icon.png": "icon.png", "/leaflet-1.9.4/leaflet.js": "leaflet/leaflet.js", "/leaflet-1.9.4/leaflet.css": "leaflet/leaflet.css"}


class PiError(Exception):
    pass


class Pi:
    """Talks to the tracker server and the beep button on the Raspberry Pi."""

    def __init__(self, host):
        self.host, self.address = host, None

    def find(self):
        """The Pi's address. Home routers sometimes miss the name lookup, so the last good answer is kept."""
        try:
            address = socket.getaddrinfo(self.host, None, socket.AF_INET)[0][4][0]
        except OSError:
            if self.host != "tracker.local" or not LAST_ADDRESS.exists():
                raise
            return LAST_ADDRESS.read_text().strip()
        if self.host == "tracker.local":
            LAST_ADDRESS.write_text(address)
        return address

    def call(self, port, path, body=None, headers=None, timeout=30, method=None):
        last = None
        for attempt in range(3):
            try:
                if not self.address:
                    self.address = self.find()
                request = urllib.request.Request(f"http://{self.address}:{port}{path}", data=body, headers=headers or {}, method=method)
                with urllib.request.urlopen(request, timeout=timeout) as reply:
                    return json.loads(reply.read())
            except urllib.error.HTTPError as e:
                raise PiError(f"The Pi answered with an error ({e.code}).") from e
            except (OSError, ValueError) as e:
                last, self.address = e, None
                if isinstance(e, TimeoutError):
                    break
                time.sleep(0.4)
        raise PiError("The tracker is still starting. Try again in a minute." if self.host == "127.0.0.1" else
                      "Can't reach the Pi. Check that it's plugged in and on your Wi-Fi.") from last

    def reports(self, ids):
        body = json.dumps({"ids": ids, "days": 7}).encode()
        return self.call(6176, "/", body, {"Content-Type": "application/json"}, timeout=60)["results"]

    def beep(self, path):
        post = path != "/status"
        return self.call(8080, path, b"" if post else None, {"X-Tracker": "1"} if post else {}, timeout=6)

    def signal(self, addresses):
        """How strongly the Pi has heard these Bluetooth addresses in the past minute, and the measured distances."""
        return self.call(8080, "/signal?address=" + ",".join(addresses), headers={"X-Tracker": "1"}, timeout=6)

    def save_points(self, points):
        self.call(8080, "/points", json.dumps(points).encode(), {"X-Tracker": "1"}, timeout=6)


class DemoPi:
    """Made-up reports around a public park, for trying the page without a tag."""

    def __init__(self, tags):
        self.tags, self.kind, self.at, self.points, self.asked = tags, None, 0, [], 0

    def reports(self, ids):
        rng, now, out = random.Random(4), int(time.time()), []
        day, home = 86400, (40.7681, -73.9819)
        stops = [(40.7736, -73.9712, 11000, 5), (*home, 30000, 6), (40.7794, -73.9632, day + 9000, 6), (*home, day + 30000, 6),
                 (40.7794, -73.9632, 2 * day + 9000, 6), (*home, 2 * day + 30000, 6), (40.7794, -73.9632, 3 * day + 9000, 6),
                 (*home, 3 * day + 30000, 6), (*home, 4 * day + 30000, 6), (*home, 5 * day + 30000, 6)]
        for tag in self.tags:
            for lat, lon, age, count in stops:
                for i in range(count):
                    out.append({"id": next(iter(tag.keys)), "payload": base64.b64encode(reports.encrypt(
                        next(iter(tag.keys.values())), now - age + i * 290, lat + rng.gauss(0, 2e-4), lon + rng.gauss(0, 2e-4), rng.randint(8, 60))).decode()})
        return out

    def beep(self, path):
        if path != "/status":
            self.kind, self.at = path[1:], time.time()
        age = time.time() - self.at
        if not self.kind or age > 15:
            return {"state": "idle"}
        return {"state": "sending" if age < 1.5 else "heard", "command": self.kind}

    def signal(self, addresses):
        """Pretends the tag is where the page last asked it to be put."""
        self.asked = self.asked or time.time()
        rng = random.Random(int(time.time() / 2))
        meters = [1, 2, 4, 8][int((time.time() - self.asked) / 5) % 4]
        return {"readings": [[i * 2, round(-58 - 22 * math.log10(meters) + rng.gauss(0, 2))] for i in range(10)], "points": self.points, "problem": None}

    def save_points(self, points):
        self.points = points


class Tracker:
    """Answers at once with the last known places, and checks for newer ones behind the scenes."""

    def __init__(self, tags, pi, history=None, notifier=None):
        self.tags, self.pi, self.history, self.notifier, self.lock = tags, pi, history, notifier, threading.Lock()
        self.cache, self.at, self.tried, self.error, self.checking = None, 0, 0, None, False

    def read(self, results, now=time.time):
        found = []
        for t in self.tags:
            seen = reports.sightings(t, results)
            stops = places.stops(seen)
            found.append({"id": t.id, "name": t.name, "canBeep": t.can_beep, "sightings": seen, "stops": stops,
                          "habits": places.habits(seen, stops, now())})
        return found

    def nearby(self, tag_id, seconds):
        """How strong the tag's signal is, and how far from the Pi that probably is, in feet."""
        tag = next((t for t in self.tags if t.id == tag_id), None)
        if not tag:
            raise PiError("That tag isn't set up here.")
        heard = self.pi.signal([k.address for k in tag.keys.values()])
        if heard["problem"]:
            raise PiError(heard["problem"])
        recent = [strength for age, strength in heard["readings"] if age <= seconds]
        answer = {"count": len(recent), "ready": len(heard["points"]) >= 3}
        if len(recent) >= 3:  # the middle one, because single readings jump around
            answer["strength"] = statistics.median(recent)
            if answer["ready"]:
                answer["feet"] = [m * FEET for m in distance.distance(answer["strength"], *distance.fit(heard["points"]))]
        return answer

    def set_up_distance(self, body):
        try:
            points = [[float(feet) / FEET, float(strength)] for feet, strength in json.loads(body)]
            distance.fit(points)
        except (ValueError, TypeError) as e:
            raise PiError(str(e) if type(e) is ValueError else "Those readings can't be used. Try again.") from e
        self.pi.save_points(points)
        return {}

    def known(self):
        """The last known places without waiting, or None if there are none yet."""
        with self.lock:
            if self.cache is None:
                return None
            return {"tags": self.cache, "checked": int(self.at), "checking": self.checking, "error": self.error}

    def check(self, now=time.time):
        """Asks Apple, which takes a few seconds. One check at a time, at most once a minute."""
        with self.lock:
            if self.checking or (self.cache is not None and now() - self.tried <= 60):
                return
            self.checking, self.tried = True, now()
        found, error = None, None
        try:
            results = self.pi.reports([i for t in self.tags for i in t.keys])
            found = self.read(self.history.add(results) if self.history else results, now)
        except PiError as e:
            error = str(e)
        except Exception as e:  # never leave the page stuck on "checking"
            print("check failed:", repr(e), flush=True)
            error = "Couldn't check for new sightings. Try again in a minute."
        with self.lock:
            self.checking, self.error = False, error
            if found is not None:
                self.cache, self.at = found, now()
        if found is not None and self.notifier:
            try:
                self.notifier.warn(found)
            except Exception as e:  # a failed warning must not stop the checks
                print("could not warn:", repr(e), flush=True)

    def locations(self, now=time.time):
        if self.known() is None:
            self.check(now)
            deadline = time.monotonic() + 60
            while self.checking and time.monotonic() < deadline:  # another visit is already asking
                time.sleep(0.1)
            if self.known() is None:
                raise PiError(self.error or "The tracker is still starting. Try again in a minute.")
        elif now() - self.tried > 60 and not self.checking:
            threading.Thread(target=self.check, args=(now,), daemon=True).start()
            return {**self.known(), "checking": True}
        return self.known()


def build_page(tracker):
    """The whole page in one download, with the last known places already in it."""
    read = lambda name: (HERE / "static" / name).read_text(encoding="utf-8")
    known = json.dumps(tracker.known()).replace("<", "\\u003c")
    page = read("index.html").replace('<link rel="stylesheet" href="/style.css">', "<style>\n" + read("style.css") + "</style>")
    return page.replace('<script src="/app.js"></script>', f"<script>const KNOWN = {known};\n" + read("app.js") + "</script>").encode()


def make_handler(tracker, touch=lambda: None):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"  # keeps the connection open, which saves time on mobile data
        timeout = 60

        def reply(self, code, body, kind="application/json", keep=False):
            self.send_response(code)
            if len(body) > 1000 and kind != "image/png" and "gzip" in self.headers.get("Accept-Encoding", ""):
                body = gzip.compress(body, 6)
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "max-age=31536000, immutable" if keep else "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(body)

        def allowed(self):
            # Only this page's own names, so another website can't pose as it.
            host = self.headers.get("Host", "").rsplit(":", 1)[0].lower()
            if host in ("localhost", "127.0.0.1", "tracker") or host.endswith(".ts.net"):
                touch()
                return True
            self.reply(403, b"{}")
            return False

        def answer(self, work):
            try:
                self.reply(200, json.dumps(work()).encode())
            except PiError as e:
                self.reply(502, json.dumps({"error": str(e)}).encode())

        def do_GET(self):
            if not self.allowed():
                return
            path = self.path.split("?")[0]
            if path == "/":
                self.reply(200, build_page(tracker), TYPES[".html"])
                threading.Thread(target=tracker.check, daemon=True).start()
            elif path in FILES:
                file = HERE / "static" / FILES[path]
                self.reply(200, file.read_bytes(), TYPES[file.suffix], keep=True)
            elif path in ("/sw.js", "/manifest.json"):
                file = HERE / "static" / path[1:]
                self.reply(200, file.read_bytes(), TYPES[file.suffix])
            elif path == "/api/push" and tracker.notifier:
                self.answer(lambda: {"key": tracker.notifier.public_key()})
            elif path == "/api/locations":
                self.answer(tracker.locations)
            elif path == "/api/saved" and isinstance(tracker.history, History):  # still encrypted
                self.answer(lambda: {"results": tracker.history.reports()})
            elif path == "/api/beep":
                self.answer(lambda: tracker.pi.beep("/status"))
            elif path == "/api/nearby":
                query = parse_qs(urlsplit(self.path).query)
                seconds = query.get("seconds", ["20"])[0]
                self.answer(lambda: tracker.nearby(query.get("tag", [""])[0], int(seconds) if seconds.isdecimal() else 20))
            elif path == "/api/alive":
                self.reply(200, b'{"app":"tracker"}')
            else:
                self.reply(404, b"{}")

        def do_POST(self):
            body = self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 10000))
            if not self.allowed():
                return
            if self.headers.get("X-Tracker") != "1" or self.path not in ("/api/ring", "/api/stop", "/api/distance", "/api/push", "/api/push/off"):
                return self.reply(403, b"{}")
            if self.path.startswith("/api/push"):
                return self.answer(lambda: self.push(body)) if tracker.notifier else self.reply(404, b"{}")
            if self.path == "/api/distance":
                return self.answer(lambda: tracker.set_up_distance(body))
            self.answer(lambda: tracker.pi.beep(self.path[4:]))

        def push(self, body):
            try:
                asked = json.loads(body)
                if self.path == "/api/push":
                    tracker.notifier.add(asked)
                else:
                    tracker.notifier.remove(asked["endpoint"])
            except (ValueError, KeyError, TypeError) as e:
                raise PiError(str(e) if type(e) is ValueError else "Something went wrong. Try again.") from e
            except OSError as e:
                print("could not save the notification settings:", repr(e), flush=True)
                raise PiError("The Pi couldn't save that. Try again.") from e
            return {}

        def log_message(self, *args):
            pass

    return Handler


def already_running(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/alive", timeout=2) as r:
            return json.loads(r.read()).get("app") == "tracker"
    except (OSError, ValueError):
        return False


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=PORT)
    p.add_argument("--pi", default="tracker.local")
    p.add_argument("--keys", default=HERE.parent / "keys")
    p.add_argument("--demo", action="store_true", help="show made-up places instead of real ones")
    p.add_argument("--no-browser", action="store_true")
    p.add_argument("--service", metavar="DEVICES_FILE", help="run on the Pi: keep going, and read tags from this file")
    args = p.parse_args()
    url = f"http://localhost:{args.port}/"
    if not args.service and already_running(args.port):
        webbrowser.open(url)
        return

    history = notifier = None
    if args.demo:
        fake = base64.b64encode(bytes([7] * 28)).decode()
        tags = [reports.Tag({"id": 1, "name": "Demo keys", "privateKey": fake}, True)]
        pi = DemoPi(tags)
    elif args.service:
        tags = [reports.Tag(entry, True) for entry in json.loads(Path(args.service).read_text(encoding="utf-8"))]
        pi = Pi("127.0.0.1")
        folder = Path(os.environ["STATE_DIRECTORY"])
        history, notifier = History(folder / "sightings.json"), Notifier(folder / "notify.json")
    else:
        tags, pi = reports.load_tags(args.keys), Pi(args.pi)
        history = PiHistory(pi)
    last = [time.monotonic()]
    tracker = Tracker(tags, pi, history, notifier)
    web = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(tracker, lambda: last.__setitem__(0, time.monotonic())))

    def stop_when_unused():
        while time.monotonic() - last[0] < IDLE_MINUTES * 60:
            time.sleep(20)
        os._exit(0)

    def keep_checking():
        while tracker.known() is None:  # after a power cut the other services may still be starting
            tracker.check()
            time.sleep(15)
        while args.service:
            time.sleep(CHECK_MINUTES * 60)
            tracker.check()

    threading.Thread(target=keep_checking, daemon=True).start()
    if not args.service:
        threading.Thread(target=stop_when_unused, daemon=True).start()
    if not (args.no_browser or args.service):
        webbrowser.open(url)
    web.serve_forever()


if __name__ == "__main__":
    main()
