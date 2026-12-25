"""Reads tag keys on this computer, asks the Pi for encrypted reports, and decrypts them here."""
import base64
import hashlib
import json
import struct
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

APPLE_EPOCH = 978307200  # 1 January 2001
CURVE = ec.SECP224R1()


class Key:
    def __init__(self, private_b64):
        self.private = ec.derive_private_key(int.from_bytes(base64.b64decode(private_b64), "big"), CURVE)
        x = self.private.public_key().public_numbers().x.to_bytes(28, "big")
        self.id = base64.b64encode(hashlib.sha256(x).digest()).decode()
        self.address = (bytes([x[0] | 0xC0]) + x[1:6]).hex()  # the Bluetooth address the tag uses with this key


class Tag:
    def __init__(self, entry, can_beep):
        self.id, self.name, self.can_beep = str(entry["id"]), entry["name"], can_beep
        self.keys = {k.id: k for k in map(Key, [entry["privateKey"], *entry.get("additionalKeys", [])])}


def load_tags(folder):
    tags = []
    for path in sorted(Path(folder).glob("*/output/*_devices.json")):
        can_beep = (path.parent.parent / "beep_secret").exists()
        tags += [Tag(entry, can_beep) for entry in json.loads(path.read_text(encoding="utf-8"))]
    return tags


def decrypt(payload, key):
    """One report as {time, lat, lon, accuracy}. Raises InvalidTag if it wasn't made for this key."""
    if len(payload) > 88:  # newer reports carry one extra byte
        payload = payload[:4] + payload[5:]
    seconds = struct.unpack(">I", payload[:4])[0]
    point = payload[5:62]
    shared = key.private.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(CURVE, point))
    derived = hashlib.sha256(shared + b"\x00\x00\x00\x01" + point).digest()
    plain = AESGCM(derived[:16]).decrypt(derived[16:], payload[62:], None)
    lat, lon, accuracy = struct.unpack(">iiB", plain[:9])
    return {"time": seconds + APPLE_EPOCH, "lat": lat / 1e7, "lon": lon / 1e7, "accuracy": accuracy}


def encrypt(key, when, lat, lon, accuracy):
    """Makes a report the way a passing phone does. Used by the tests."""
    phone = ec.generate_private_key(CURVE)
    point = phone.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    derived = hashlib.sha256(phone.exchange(ec.ECDH(), key.private.public_key()) + b"\x00\x00\x00\x01" + point).digest()
    plain = struct.pack(">iiBB", round(lat * 1e7), round(lon * 1e7), accuracy, 0)
    head = struct.pack(">IB", when - APPLE_EPOCH, 2)
    return head + point + AESGCM(derived[:16]).encrypt(derived[16:], plain, None)


def sightings(tag, results):
    """All readable reports for a tag, oldest first, without repeats."""
    found = {}
    for r in results:
        key = tag.keys.get(r.get("id"))
        if not key:
            continue
        try:
            s = decrypt(base64.b64decode(r["payload"]), key)
        except (InvalidTag, ValueError, KeyError, struct.error):
            continue
        if -90 <= s["lat"] <= 90 and -180 <= s["lon"] <= 180:
            found[(s["time"], s["lat"], s["lon"])] = s
    return sorted(found.values(), key=lambda s: s["time"])
