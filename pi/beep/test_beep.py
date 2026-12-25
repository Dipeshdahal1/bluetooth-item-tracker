import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import frames
import server
import strength

SECRET = bytes(range(16))


class Frames(unittest.TestCase):
    def test_ack_round_trip(self):
        self.assertEqual(frames.ack_counter(SECRET, frames.build(SECRET, frames.ACK, 1798078000)), 1798078000)

    def test_rejects_forged_or_wrong_kind(self):
        good = bytearray(frames.build(SECRET, frames.ACK, 7))
        good[-1] ^= 1
        self.assertIsNone(frames.ack_counter(SECRET, bytes(good)))
        self.assertIsNone(frames.ack_counter(b"x" * 16, frames.build(SECRET, frames.ACK, 7)))
        self.assertIsNone(frames.ack_counter(SECRET, frames.build(SECRET, frames.RING, 7)))
        self.assertIsNone(frames.ack_counter(SECRET, b""))


class States(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        self.s = server.State(clock=lambda: self.now)
        self.s.problem = None

    def test_counter_always_rises(self):
        a = self.s.new_command(frames.RING)
        b = self.s.new_command(frames.STOP)
        self.now = 500.0  # clock jumps back
        self.assertTrue(a < b < self.s.new_command(frames.RING))

    def test_heard_and_no_answer(self):
        c = self.s.new_command(frames.RING)
        self.s.ack(c - 1)
        self.assertEqual(self.s.view()["state"], "sending")
        self.now += server.SEND_SECONDS + 1
        self.assertEqual(self.s.view()["state"], "no_answer")
        self.s.ack(c)
        self.assertEqual(self.s.view(), {"state": "heard", "command": "ring"})


def advert(*found):
    """An event from the Bluetooth chip: [(address, data, strength), ...]."""
    body = b"".join(b"\x03\x01" + bytes.fromhex(a)[::-1] + bytes([len(d)]) + d + bytes([s & 0xFF]) for a, d, s in found)
    return bytes([0x04, 0x3E, len(body) + 2, 0x02, len(found)]) + body


class Strengths(unittest.TestCase):
    A, B = "c0ffee000001", "c0ffee000002"

    def test_reads_every_broadcast_in_an_event(self):
        packet = advert((self.A, bytes(31), -71), (self.B, b"", 5), (self.B, b"x", 127))
        self.assertEqual(list(strength.adverts(packet)), [(self.A, -71), (self.B, 5)])
        for cut in range(len(packet)):
            list(strength.adverts(packet[:cut]))  # must not crash
        self.assertEqual(list(strength.adverts(b"\x04\x0e" + packet[2:])), [])

    def test_keeps_only_what_was_asked_for_and_only_a_minute(self):
        now = [0.0]
        s = strength.Strength(clock=lambda: now[0])
        s.hear(advert((self.A, b"", -50)))
        self.assertEqual(s.readings([self.A]), [])
        s.hear(advert((self.A, b"", -60), (self.B, b"", -61)))
        now[0] = 10
        s.hear(advert((self.A, b"", -70)))
        self.assertEqual(s.readings([self.A]), [[0, -70], [10, -60]])
        now[0] = 65
        self.assertEqual(s.readings([self.A]), [[55, -70]])
        self.assertEqual(s.readings([self.B]), [])

    def test_the_measured_points_survive_a_restart(self):
        with tempfile.TemporaryDirectory() as d:
            file, points = Path(d) / "distance.json", [[1, -60], [2, -66], [4, -70]]
            strength.Strength(file).save(points)
            self.assertEqual(strength.Strength(file).points, points)
            for bad in ([], 5, [[1, 2]] * 2, [[0, -60]] * 3, [["a", 1]] * 3, None):
                self.assertRaises(ValueError, strength.Strength(file).save, bad)
            file.write_text("{")
            self.assertEqual(strength.Strength(file).points, [])


class Web(unittest.TestCase):
    def setUp(self):
        self.state, self.sent, self.wanted = server.State(), [], []
        self.strength = strength.Strength()
        self.state.problem = None

        def send(kind):
            self.sent.append(kind)
            self.state.new_command(kind)

        self.web = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(self.state, send, self.strength, lambda: self.wanted.append(1)))
        threading.Thread(target=self.web.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.web.server_port}"

    def tearDown(self):
        self.web.shutdown()
        self.web.server_close()

    def test_page_and_ring(self):
        self.assertIn(b"Make it beep", urllib.request.urlopen(self.url + "/").read())
        r = urllib.request.Request(self.url + "/ring", method="POST", headers={"X-Tracker": "1"})
        self.assertEqual(json.load(urllib.request.urlopen(r)), {"state": "sending", "command": "ring"})
        self.assertEqual(self.sent, [frames.RING])

    def ask(self, path, **kw):
        try:
            return json.load(urllib.request.urlopen(urllib.request.Request(self.url + path, **kw)))
        except urllib.error.HTTPError as e:
            return e.code

    def test_signal(self):
        ours, path = {"headers": {"X-Tracker": "1"}}, "/signal?address=" + Strengths.A
        self.assertEqual(self.ask(path, **ours), {"readings": [], "points": [], "problem": None})
        self.strength.hear(advert((Strengths.A, b"", -64)))
        self.assertEqual(self.ask(path, **ours)["readings"][0][1], -64)
        self.assertEqual(len(self.wanted), 2)
        self.assertEqual(self.ask(path), 404)
        self.assertEqual(self.ask("/signal?address=" + "Z" * 12, **ours), 400)
        self.assertEqual(self.ask("/points", data=b"[[1,-60],[2,-66],[4,-70]]", **ours), {})
        self.assertEqual(len(self.ask(path, **ours)["points"]), 3)
        self.assertEqual(self.ask("/points", data=b"[1]", **ours), 400)
        self.assertEqual(self.ask("/points", data=b"[[1,-60],[2,-66],[4,-70]]"), 403)

    def test_other_sites_cannot_ring(self):
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(urllib.request.Request(self.url + "/ring", method="POST"))
        self.assertEqual(e.exception.code, 403)
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()
