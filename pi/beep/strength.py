"""How strongly the Pi hears the tag's own beacon.

BlueZ drops the beacon because it isn't marked as discoverable, so this reads the Bluetooth chip's events directly.
It only reads, and it only keeps the strength of addresses the tracker page asked about, for a minute.
"""
import json
import os
import re
import socket
import struct
import threading
import time
from collections import deque
from pathlib import Path

KEEP_SECONDS = 60
ADDRESS = re.compile(r"[0-9a-f]{12}\Z")


def adverts(packet):
    """(address, strength) for each broadcast in one event from the Bluetooth chip."""
    if len(packet) < 5 or packet[0] != 0x04 or packet[1] != 0x3E or packet[3] != 0x02:
        return
    at = 5
    for _ in range(packet[4]):
        if len(packet) < at + 9:
            return
        size = packet[at + 8]
        end = at + 9 + size
        if len(packet) <= end:
            return
        strength = struct.unpack("b", packet[end:end + 1])[0]
        if strength != 127:  # 127 means the chip couldn't measure it
            yield packet[at + 2:at + 8][::-1].hex(), strength
        at = end + 1


class Strength:
    def __init__(self, file=None, clock=time.monotonic):
        self.file, self.clock, self.lock = Path(file) if file else None, clock, threading.Lock()
        self.heard, self.problem = {}, None
        self.points = []
        try:
            self.points = check_points(json.loads(self.file.read_text())) if self.file else []
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as e:
            print("could not read the distance setup:", repr(e), flush=True)

    def hear(self, packet):
        for address, strength in adverts(packet):
            with self.lock:
                if address in self.heard:
                    self.heard[address].append((self.clock(), strength))

    def readings(self, addresses):
        """[seconds ago, strength] for these addresses. Asking is also what starts keeping them."""
        with self.lock:
            now = self.clock()
            self.heard = {a: self.heard.get(a, deque(maxlen=1000)) for a in addresses}
            return sorted([round(now - t, 1), s] for kept in self.heard.values() for t, s in kept if now - t <= KEEP_SECONDS)

    def save(self, points):
        points = check_points(points)
        if self.file:
            new = self.file.with_suffix(".new")
            new.write_text(json.dumps(points))
            os.replace(new, self.file)
        self.points = points

    def run(self):
        """Reads events for as long as the service lives. A problem here must never stop the beep button."""
        while True:
            try:
                with socket.socket(socket.AF_BLUETOOTH, socket.SOCK_RAW, socket.BTPROTO_HCI) as s:
                    # Only events (packet type 4), and only Bluetooth LE ones (event 0x3E).
                    s.setsockopt(0, 2, struct.pack("<IIIH2x", 1 << 4, 0, 1 << (0x3E - 32), 0))
                    s.bind((0,))
                    self.problem = None
                    while True:
                        self.hear(s.recv(300))
            except Exception as e:
                if self.problem is None:
                    print("can't measure signal strength:", repr(e), flush=True)
                self.problem = "The Pi's Bluetooth can't measure signal strength right now."
                time.sleep(10)


def check_points(points):
    """The measured [meters, strength] pairs, or ValueError if they make no sense."""
    try:
        points = [[float(d), float(s)] for d, s in points]
    except (TypeError, ValueError) as e:
        raise ValueError("bad points") from e
    if not 3 <= len(points) <= 20 or not all(0.1 <= d <= 100 and -120 <= s <= 20 for d, s in points):
        raise ValueError("bad points")
    return points
