"""Keeps the reports Apple hands out, because it seems to give back only the newest few.

They are saved exactly as they arrive, still encrypted, so the file shows no places without the tag's private key.
"""
import base64
import binascii
import json
import os
import subprocess
import time
from pathlib import Path

from reports import APPLE_EPOCH

KEEP_SECONDS = 7 * 24 * 3600


def seen_at(report):
    """When the phone saw the tag. This part of a report isn't encrypted."""
    return int.from_bytes(base64.b64decode(report["payload"])[:4], "big") + APPLE_EPOCH


class History:
    """The saved reports on the Pi."""

    def __init__(self, file):
        self.file, self.saved = Path(file), {}
        try:
            self.add(json.loads(self.file.read_text(encoding="utf-8")), save=False)
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError) as e:  # a damaged file must not stop the tracker
            print("could not read the saved sightings:", repr(e), flush=True)

    def reports(self):
        return list(self.saved.values())

    def add(self, results, now=time.time, save=True):
        """Adds new reports, drops those older than 7 days, and returns everything that is left."""
        merged = dict(self.saved)
        for r in results:
            try:
                seen_at(r)
                merged[(r["id"], r["payload"])] = {"id": r["id"], "payload": r["payload"]}
            except (KeyError, TypeError, binascii.Error):
                continue
        merged = {k: r for k, r in merged.items() if seen_at(r) >= now() - KEEP_SECONDS}
        if merged.keys() != self.saved.keys():
            self.saved = merged
            if save:
                self.write()
        return self.reports()

    def write(self):
        # Written beside the old file and then swapped in, so a power cut can't leave half a file.
        new = self.file.with_suffix(".new")
        try:
            with open(new, "w", encoding="utf-8") as f:
                json.dump(self.reports(), f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(new, self.file)
        except OSError as e:
            print("could not save sightings:", repr(e), flush=True)


class PiHistory:
    """The PC's way to the reports saved on the Pi, through the same SSH key the install scripts use."""

    def __init__(self, pi):
        self.pi, self.key = pi, Path.home() / ".ssh" / "tracker_pi"

    def add(self, results):
        """These reports plus the ones saved on the Pi. The PC saves nothing itself."""
        command = ["ssh", "-i", str(self.key), "-o", "IdentitiesOnly=yes", "-o", "HostKeyAlias=tracker.local", "-o", "BatchMode=yes",
                   "-o", "ConnectTimeout=5", f"{os.environ.get('TRACKER_PI_USER', 'pi')}@{self.pi.address}", "curl -fsS -m 5 http://127.0.0.1:8765/api/saved"]
        try:
            done = subprocess.run(command, capture_output=True, timeout=15, stdin=subprocess.DEVNULL,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return results + json.loads(done.stdout)["results"]
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as e:
            print("could not reach the saved sightings:", type(e).__name__, flush=True)
            return results
