"""Sends left-behind warnings to the owner's iPhone, straight from the Pi.

This is Web Push. The words are encrypted here for one phone, so Apple can deliver them but not read them. They never
include a place. RFC 8291 describes the encryption, and RFC 8292 how the Pi signs its requests.
"""
import base64
import json
import os
import struct
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

CURVE = ec.SECP256R1()
MOST_PHONES = 10


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def raw(public):
    return public.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)


def encrypt(text, phone_key, auth, mine=None, salt=None):
    """Locks text so only the phone with this key can read it. mine and salt are only given by the tests."""
    mine, salt = mine or ec.generate_private_key(CURVE), salt or os.urandom(16)
    shared = mine.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(CURVE, phone_key))
    derive = lambda secret, salt, info, size: HKDF(hashes.SHA256(), size, salt, info).derive(secret)
    secret = derive(shared, auth, b"WebPush: info\0" + phone_key + raw(mine.public_key()), 32)
    key = derive(secret, salt, b"Content-Encoding: aes128gcm\0", 16)
    nonce = derive(secret, salt, b"Content-Encoding: nonce\0", 12)
    head = salt + struct.pack(">IB", 4096, 65) + raw(mine.public_key())
    return head + AESGCM(key).encrypt(nonce, text + b"\2", None)


def is_apple(url):
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.port is None and (parts.hostname or "").endswith(".push.apple.com")


class Notifier:
    """Remembers which phones asked for warnings and what they were already told."""

    def __init__(self, file):
        self.file, self.lock = Path(file), threading.Lock()
        self.phones, self.told = [], {}
        saved = {}
        try:
            saved = json.loads(self.file.read_text(encoding="utf-8"))
            self.key = ec.derive_private_key(int(saved["key"], 16), CURVE)
            self.phones, self.told = list(saved["phones"]), dict(saved["told"])
        except (OSError, ValueError, KeyError, TypeError) as e:
            if not isinstance(e, FileNotFoundError):
                print("could not read the notification settings:", repr(e), flush=True)
            self.key = ec.generate_private_key(CURVE)
            self.phones, self.told = [], {}

    def write(self):
        new = self.file.with_suffix(".new")
        new.write_text(json.dumps({"key": hex(self.key.private_numbers().private_value), "phones": self.phones, "told": self.told}), encoding="utf-8")
        os.replace(new, self.file)

    def public_key(self):
        return b64(raw(self.key.public_key()))

    def signature(self, url):
        """Shows Apple that the sender is the same Pi the phone said yes to."""
        parts = urlsplit(url)
        # Apple wants a contact here. A made-up one keeps the owner's own address private.
        claims = {"aud": f"{parts.scheme}://{parts.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": "mailto:tracker@example.com"}
        body = ".".join(b64(json.dumps(part).encode()) for part in ({"typ": "JWT", "alg": "ES256"}, claims))
        r, s = decode_dss_signature(self.key.sign(body.encode(), ec.ECDSA(hashes.SHA256())))
        return f"vapid t={body}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={self.public_key()}"

    def send(self, phone, title, body):
        """True if Apple took it, None if the phone no longer wants them, False if it should be tried again."""
        try:
            data = encrypt(json.dumps({"title": title, "body": body}).encode(), unb64(phone["p256dh"]), unb64(phone["auth"]))
            request = urllib.request.Request(phone["endpoint"], data=data, method="POST", headers={
                "Authorization": self.signature(phone["endpoint"]), "Content-Encoding": "aes128gcm",
                "Content-Type": "application/octet-stream", "TTL": "43200", "Urgency": "high"})
            with urllib.request.urlopen(request, timeout=15):
                return True
        except urllib.error.HTTPError as e:
            print("notification refused:", e.code, e.read(200), flush=True)
            return None if e.code in (404, 410) else False
        except (OSError, ValueError) as e:
            print("could not send a notification:", type(e).__name__, flush=True)
            return False

    def add(self, subscription):
        """Remembers a phone and sends it a first notification, so its owner sees that it works."""
        try:
            phone = {"endpoint": subscription["endpoint"], **{k: subscription["keys"][k] for k in ("p256dh", "auth")}}
            ec.EllipticCurvePublicKey.from_encoded_point(CURVE, unb64(phone["p256dh"]))
            if not is_apple(phone["endpoint"]) or len(unb64(phone["auth"])) != 16:
                raise ValueError
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            raise ValueError("This device can't get warnings. It has to be an iPhone.") from e
        if not self.send(phone, "Warnings are on", "You'll hear from your tracker if a tag seems left behind."):
            raise ValueError("Apple didn't accept the test notification. Try again in a minute.")
        with self.lock:
            self.phones = ([p for p in self.phones if p["endpoint"] != phone["endpoint"]] + [phone])[-MOST_PHONES:]
            self.write()

    def remove(self, endpoint):
        with self.lock:
            self.phones = [p for p in self.phones if p["endpoint"] != endpoint]
            self.write()

    def warn(self, tags):
        """Sends one warning for each time a tag seems left behind. Called after every check."""
        for tag in tags:
            if not tag["habits"]["alert"]:
                continue
            stop = tag["stops"][0]
            with self.lock:
                phones = list(self.phones)
                # Late sightings can stretch a stop backwards, so only a stop that began after the last one told is new.
                if not phones or stop["from"] <= self.told.get(tag["id"], 0):
                    continue
            since = time.strftime("%A, %I:%M %p", time.localtime(stop["from"])).replace(" 0", " ")
            results = [(p, self.send(p, f"Did you leave {tag['name']} behind?", f"Somewhere unusual since {since}. Open your tracker to see where.")) for p in phones]
            gone = [p["endpoint"] for p, ok in results if ok is None]
            with self.lock:
                self.phones = [p for p in self.phones if p["endpoint"] not in gone]
                if any(ok for _, ok in results):
                    self.told[tag["id"]] = stop["to"]
                self.write()
