"""A web page with a beep button. The Pi broadcasts a signed Bluetooth command and listens for the tag's answer."""
import argparse
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import frames
from strength import ADDRESS, Strength

SEND_SECONDS = 12
PAGE = (Path(__file__).parent / "page.html").read_bytes()


class State:
    """What the page shows. Shared between the web and Bluetooth threads."""

    def __init__(self, clock=time.time):
        self.lock = threading.Lock()
        self.clock = clock
        self.counter = 0
        self.kind = None
        self.sent_at = 0.0
        self.heard = False
        self.problem = "Bluetooth is starting"

    def new_command(self, kind):
        with self.lock:
            self.counter = max(int(self.clock()), self.counter + 1)
            self.kind, self.sent_at, self.heard = kind, self.clock(), False
            return self.counter

    def ack(self, counter):
        with self.lock:
            if self.kind and counter == self.counter:
                self.heard = True

    def view(self):
        with self.lock:
            if self.problem:
                return {"state": "problem", "detail": self.problem}
            if self.kind is None:
                return {"state": "idle"}
            name = "ring" if self.kind == frames.RING else "stop"
            age = self.clock() - self.sent_at
            if self.heard:
                return {"state": "idle" if age > 15 else "heard", "command": name}
            return {"state": "sending" if age < SEND_SECONDS else "no_answer", "command": name}


def make_handler(state, send, strength=None, want=lambda: None):
    class Handler(BaseHTTPRequestHandler):
        def reply(self, code, body, kind="application/json"):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/":
                self.reply(200, PAGE, "text/html; charset=utf-8")
            elif self.path == "/status":
                self.reply(200, json.dumps(state.view()).encode())
            elif strength and self.path.startswith("/signal?") and self.headers.get("X-Tracker") == "1":
                addresses = parse_qs(urlsplit(self.path).query).get("address", [""])[0].split(",")
                if len(addresses) > 100 or not all(map(ADDRESS.match, addresses)):
                    return self.reply(400, b"{}")
                want()
                self.reply(200, json.dumps({"readings": strength.readings(addresses), "points": strength.points,
                                            "problem": state.problem or strength.problem}).encode())
            else:
                self.reply(404, b"{}")

        def do_POST(self):
            # Other websites can't add this header without permission, so they can't press the button.
            if self.headers.get("X-Tracker") != "1":
                return self.reply(403, b"{}")
            if strength and self.path == "/points":
                try:
                    strength.save(json.loads(self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 5000))))
                except ValueError:
                    return self.reply(400, b"{}")
                except OSError as e:
                    print("could not save the distance setup:", repr(e), flush=True)
                    return self.reply(500, b"{}")
                return self.reply(200, b"{}")
            kind = {"/ring": frames.RING, "/stop": frames.STOP}.get(self.path)
            if kind is None:
                return self.reply(404, b"{}")
            send(kind)
            self.reply(202, json.dumps(state.view()).encode())

        def log_message(self, *args):
            pass

    return Handler


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--secret", required=True)
    p.add_argument("--port", type=int, default=8080)
    args = p.parse_args()

    from radio import Radio  # needs the Pi's Bluetooth libraries

    secret = frames.load_secret(args.secret)
    state = State()
    folder = os.environ.get("STATE_DIRECTORY")
    strength = Strength(Path(folder) / "distance.json" if folder else None)
    radio = Radio(secret, state, SEND_SECONDS)
    web = ThreadingHTTPServer(("0.0.0.0", args.port), make_handler(state, radio.send, strength, radio.want))
    threading.Thread(target=strength.run, daemon=True).start()
    threading.Thread(target=web.serve_forever, daemon=True).start()
    radio.run()


if __name__ == "__main__":
    main()
