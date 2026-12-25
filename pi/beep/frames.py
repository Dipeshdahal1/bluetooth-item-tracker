"""Signed Bluetooth frames shared with the tag. Must match firmware/tag/src/ring_frame.c."""
import hashlib
import hmac

COMPANY_ID = 0xFFFF  # reserved for tests, not a real company
RING, STOP, ACK = b"R", b"S", b"A"


def build(secret: bytes, kind: bytes, counter: int) -> bytes:
    head = b"T" + kind + counter.to_bytes(4, "big")
    return head + hmac.new(secret, head, hashlib.sha256).digest()[:8]


def ack_counter(secret: bytes, body: bytes):
    """The counter of the command the tag says it heard, or None if this isn't a genuine answer."""
    if len(body) != 14 or body[:2] != b"T" + ACK:
        return None
    counter = int.from_bytes(body[2:6], "big")
    return counter if hmac.compare_digest(body, build(secret, ACK, counter)) else None


def load_secret(path) -> bytes:
    with open(path, "rb") as f:
        raw = f.read()
    if len(raw) != 20 or raw[:4] != b"RNG1":
        raise ValueError("the beep secret file is damaged")
    return raw[4:]
