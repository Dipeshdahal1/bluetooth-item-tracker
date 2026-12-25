import base64
import gzip
import io
import json
import runpy
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

import app
import history
import notify
import places
import reports
from best_guess import best_guess
from to_meters import to_meters

PRIVATE = base64.b64encode(bytes([7] * 28)).decode()


def tag(can_beep=True):
    return reports.Tag({"id": 1, "name": "Keys", "privateKey": PRIVATE}, can_beep)


class Decrypting(unittest.TestCase):
    def test_round_trip_both_lengths(self):
        t = tag()
        (kid, key), = t.keys.items()
        raw = reports.encrypt(key, 1798080000, 40.7681, -73.9719, 23)
        for payload in (raw, raw[:4] + b"\x00" + raw[4:]):
            s, = reports.sightings(t, [{"id": kid, "payload": base64.b64encode(payload).decode()}])
            self.assertEqual((s["time"], s["accuracy"]), (1798080000, 23))
            self.assertAlmostEqual(s["lat"], 40.7681, 6)
            self.assertAlmostEqual(s["lon"], -73.9719, 6)

    def test_bad_reports_are_skipped_and_repeats_removed(self):
        t = tag()
        (kid, key), = t.keys.items()
        good = base64.b64encode(reports.encrypt(key, 1798080000, 1, 2, 9)).decode()
        damaged = base64.b64encode(base64.b64decode(good)[:-1] + b"\x00").decode()
        results = [{"id": kid, "payload": p} for p in (good, good, damaged, "AAAA")] + [{"id": "someone else", "payload": good}]
        self.assertEqual(len(reports.sightings(t, results)), 1)


class Places(unittest.TestCase):
    def see(self, time, lat, lon, accuracy):
        return {"time": time, "lat": lat, "lon": lon, "accuracy": accuracy}

    def test_there_and_back(self):
        lat, lon = places.from_meters(*to_meters(50.002, 9.997, 50, 10), 50, 10)
        self.assertAlmostEqual(lat, 50.002, 9)
        self.assertAlmostEqual(lon, 9.997, 9)

    def test_a_stop_is_the_best_guess_of_all_its_sightings(self):
        seen = [self.see(1, 50, 10, 20), self.see(1, 50.0005, 10.0008, 60), self.see(1, 50.0001, 10.0002, 30)]
        stop, = places.stops(seen)
        east, north, _ = best_guess([(*to_meters(s["lat"], s["lon"], 50, 10), s["accuracy"]) for s in seen])
        lat, lon = places.from_meters(east, north, 50, 10)
        self.assertAlmostEqual(stop["lat"], lat, 9)
        self.assertAlmostEqual(stop["lon"], lon, 9)
        self.assertEqual((stop["from"], stop["to"], stop["count"], stop["accuracy"]), (1, 1, 3, 20))

    def test_later_sightings_count_more(self):
        near = [self.see(0, 50, 10, 30), self.see(60, 50.0005, 10, 30)]
        late = [self.see(0, 50, 10, 30), self.see(8 * 3600, 50.0005, 10, 30)]
        self.assertAlmostEqual(places.stops(near)[0]["lat"], 50.00025, 5)
        self.assertGreater(places.stops(late)[0]["lat"], 50.0004)

    def test_the_circle_grows_when_an_old_place_is_only_roughly_confirmed(self):
        stop, = places.stops([self.see(0, 50, 10, 10), self.see(100 * 3600, 50, 10, 200)])
        self.assertGreater(stop["accuracy"], 100)

    def test_long_trips_measure_from_the_new_place(self):
        seen = [self.see(0, 0, 10, 20), self.see(9e4, 60, 10, 20), self.see(9e4, 60, 10.001, 20)]
        self.assertEqual([s["count"] for s in places.stops(seen)], [2, 1])
        self.assertAlmostEqual(places.stops(seen)[0]["lon"], 10.0005, 9)

    def test_far_apart_places_stay_apart_and_newest_is_first(self):
        seen = [self.see(1, 50, 10, 20), self.see(2, 50.01, 10, 20), self.see(3, 50.01, 10, 0), self.see(4, 50, 10, 20)]
        self.assertEqual([(s["first"], s["count"], s["accuracy"]) for s in places.stops(seen)], [(3, 1, 20), (1, 2, 10), (0, 1, 20)])
        self.assertEqual(places.stops([]), [])

    def test_the_math_is_the_same_as_in_my_code(self):
        for name in ("best_guess.py", "to_meters.py", "kalman.py", "has_left.py", "follow.py", "distance.py", "usual_places.py"):
            mine = Path(app.__file__).parent.parent / "my-code" / name
            if mine.exists():
                self.assertEqual(mine.read_text(encoding="utf-8"), (Path(app.__file__).parent / name).read_text(encoding="utf-8"), name)


class Habits(unittest.TestCase):
    HOME, WORK, CAFE = (50, 10), (50.02, 10), (50, 10.03)
    NOON = int(datetime(2026, 12, 14, 12).timestamp())

    def habits(self, *stays, now=0):
        """stays are (day, hour, spot, sightings). Returns the stops, newest first, and the habits."""
        seen = [{"time": self.NOON + day * 86400 + hour * 3600 + i * 60, "lat": spot[0], "lon": spot[1], "accuracy": 20}
                for day, hour, spot, count in stays for i in range(count)]
        stops = places.stops(seen)
        return stops, places.habits(seen, stops, seen[-1]["time"] + now * 3600 if seen else 0)

    WEEK = [(d, h, spot, 3) for d in range(5) for h, spot in ((-3, (50, 10)), (2, (50.02, 10)))]

    def test_alerts_only_after_a_while_somewhere_unusual(self):
        stops, habits = self.habits(*self.WEEK, (4, 5, self.CAFE, 3), now=3)
        self.assertEqual([s["usual"] for s in stops[:3]], [False, True, True])
        self.assertEqual(habits, {"days": 5, "needed": 5, "alert": True})
        self.assertFalse(self.habits(*self.WEEK, (4, 5, self.CAFE, 3), now=1)[1]["alert"])
        self.assertFalse(self.habits(*self.WEEK, (4, 5, self.CAFE, 1), now=3)[1]["alert"])
        self.assertFalse(self.habits(*self.WEEK, now=30)[1]["alert"])

    def test_says_nothing_while_learning(self):
        stops, habits = self.habits(*self.WEEK[:6], (3, 5, self.CAFE, 3), now=9)
        self.assertEqual({s["usual"] for s in stops}, {None})
        self.assertEqual(habits, {"days": 4, "needed": 5, "alert": False})
        self.assertEqual(self.habits()[1], {"days": 0, "needed": 5, "alert": False})

    def test_one_long_stay_counts_every_day(self):
        stops, habits = self.habits(*[(d, 0, self.HOME, 2) for d in range(5)], now=50)
        self.assertEqual((len(stops), stops[0]["usual"], habits["days"], habits["alert"]), (1, True, 5, False))


class Nearby(unittest.TestCase):
    def setUp(self):
        self.pi = mock.Mock()
        self.tracker = app.Tracker([tag()], self.pi)
        self.points = [[1, -60], [10, -80], [100, -100]]

    def hears(self, *readings, points=(), problem=None):
        self.pi.signal.return_value = {"readings": list(readings), "points": list(points), "problem": problem}

    def test_the_address_is_the_start_of_the_public_key(self):
        (key,), x = tag().keys.values(), None
        x = key.private.public_key().public_numbers().x.to_bytes(28, "big")
        self.assertEqual(int(key.address, 16), int.from_bytes(x[:6], "big") | 0xC0 << 40)
        self.hears()
        self.tracker.nearby("1", 20)
        self.pi.signal.assert_called_with([key.address])

    def test_uses_the_middle_of_the_recent_readings(self):
        self.hears([1, -80], [2, -30], [3, -81], [25, -20], points=self.points)
        near = self.tracker.nearby("1", 20)
        self.assertEqual((near["count"], near["strength"], near["ready"]), (3, -80, True))
        self.assertAlmostEqual(near["feet"][1], 32.81, 2)
        self.assertTrue(near["feet"][0] < near["feet"][1] < near["feet"][2])

    def test_says_no_distance_without_enough_to_go_on(self):
        self.hears([1, -80], [2, -80], points=self.points)
        self.assertEqual(self.tracker.nearby("1", 20), {"count": 2, "ready": True})
        self.hears([1, -80], [2, -80], [3, -80])
        self.assertNotIn("feet", self.tracker.nearby("1", 20))
        self.hears(problem="Bluetooth is off")
        for tag_id in ("1", "nobody"):
            self.assertRaises(app.PiError, self.tracker.nearby, tag_id, 20)

    def test_only_sensible_measurements_are_saved(self):
        for bad in (b"", b"[]", b"7", b"[[3]]", b"[[3,-60],[6,-60],[0,-60]]", b"[[3,-60],[6,-60],[12,-60]]", b'[["a",1]]'):
            self.assertRaises(app.PiError, self.tracker.set_up_distance, bad)
        self.pi.save_points.assert_not_called()
        self.tracker.set_up_distance(b"[[3.281,-60],[32.81,-80],[328.1,-100]]")
        (saved,), _ = self.pi.save_points.call_args
        for got, want in zip(saved, self.points):
            self.assertAlmostEqual(got[0], want[0], 6)
            self.assertEqual(got[1], want[1])


class Notifying(unittest.TestCase):
    PHONE = "q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94"  # the example phone in RFC 8291
    PHONE_KEY = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
    AUTH = "BTBZMqHH6r4Tts7J_aSIgg"
    ENDPOINT = "https://web.push.apple.com/abc"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "notify.json"
        self.pi = notify.Notifier(self.file)
        self.sent = []
        self.answer = None  # an error code from Apple, or None if it accepts
        patch = mock.patch("urllib.request.urlopen", self.deliver)
        patch.start()
        self.addCleanup(patch.stop)

    def deliver(self, request, timeout):
        if self.answer:
            raise urllib.error.HTTPError(request.full_url, self.answer, "no", {}, io.BytesIO(b"{}"))
        self.sent.append(request)
        return mock.MagicMock()

    def subscription(self, endpoint=ENDPOINT):
        return {"endpoint": endpoint, "keys": {"p256dh": self.PHONE_KEY, "auth": self.AUTH}}

    def tags(self, start, end=None, alert=True):
        return [{"id": "1", "name": "Keys", "habits": {"alert": alert}, "stops": [{"from": start, "to": end or start + 60, "lat": 40.5, "lon": -73.5}]}]

    def test_encrypts_like_the_example_in_the_standard(self):
        mine = notify.ec.derive_private_key(int.from_bytes(notify.unb64("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"), notify.CURVE)
        got = notify.encrypt(b"When I grow up, I want to be a watermelon", notify.unb64(self.PHONE_KEY), notify.unb64(self.AUTH), mine, notify.unb64("DGv6ra1nlYgDCS1FRnbzlw"))
        self.assertEqual(notify.b64(got), "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_"
                         "yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")

    def test_the_signature_is_genuine(self):
        token, key = self.pi.signature(self.ENDPOINT)[8:].split(", k=")
        body, _, signature = token.rpartition(".")
        r, s = (int.from_bytes(notify.unb64(signature)[i:i + 32], "big") for i in (0, 32))
        public = notify.ec.EllipticCurvePublicKey.from_encoded_point(notify.CURVE, notify.unb64(key))
        public.verify(encode_dss_signature(r, s), body.encode(), notify.ec.ECDSA(notify.hashes.SHA256()))
        self.assertEqual(json.loads(notify.unb64(body.split(".")[1]))["aud"], "https://web.push.apple.com")

    def test_one_warning_for_each_time_it_is_left_behind(self):
        self.pi.warn(self.tags(1000))
        self.assertEqual(self.sent, [])  # nobody asked yet
        self.pi.add(self.subscription())
        self.assertEqual(len(self.sent), 1)  # the "Warnings are on" one
        self.pi.warn(self.tags(1000, alert=False))
        self.assertEqual(len(self.sent), 1)
        for start, end, total in ((1000, 2000, 2), (1000, 3000, 2), (900, 3000, 2), (5000, 5060, 3)):
            self.pi.warn(self.tags(start, end))
            self.assertEqual(len(self.sent), total, start)
        again = notify.Notifier(self.file)  # a restart must not repeat it, and must keep the same key
        again.warn(self.tags(5000))
        self.assertEqual((len(self.sent), again.public_key()), (3, self.pi.public_key()))

    def test_a_failed_warning_is_tried_again_and_a_gone_phone_is_forgotten(self):
        self.pi.add(self.subscription())
        self.answer = 500
        self.pi.warn(self.tags(1000))
        self.answer = None
        self.pi.warn(self.tags(1000))
        self.assertEqual(len(self.sent), 2)
        self.answer = 410
        self.pi.warn(self.tags(9000))
        self.assertEqual(notify.Notifier(self.file).phones, [])

    def test_the_words_never_hold_a_place(self):
        with mock.patch.object(notify, "encrypt", side_effect=lambda text, *a: text):
            self.pi.add(self.subscription())
            self.pi.warn(self.tags(1000))
        for request in self.sent:
            self.assertNotRegex(request.data.decode(), r"40\.5|73\.5|lat|lon")

    def test_only_apple_gets_requests(self):
        for bad in ("http://web.push.apple.com/a", "https://evil.example/a", "https://web.push.apple.com.evil.example/a", "https://web.push.apple.com:8080/a", "http://127.0.0.1:8080/ring", 5):
            self.assertRaises(ValueError, self.pi.add, self.subscription(bad))
        for bad in ({}, None, {"endpoint": self.ENDPOINT, "keys": {"p256dh": "AA", "auth": self.AUTH}}):
            self.assertRaises(ValueError, self.pi.add, bad)
        self.assertEqual(self.sent, [])

    def test_a_damaged_file_starts_over(self):
        self.file.write_text('{"key": 5}')
        self.assertEqual(notify.Notifier(self.file).phones, [])


class Saving(unittest.TestCase):
    DAY = 24 * 3600
    NOW = 1798080000

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "sightings.json"
        self.tag = tag()

    def report(self, when, lat=40.5):
        (kid, key), = self.tag.keys.items()
        return {"id": kid, "payload": base64.b64encode(reports.encrypt(key, when, lat, -73.5, 20)).decode(), "extra": 1}

    def times(self, saved):
        return [s["time"] - self.NOW for s in reports.sightings(self.tag, saved)]

    def test_keeps_what_apple_forgets_for_seven_days(self):
        kept, now = history.History(self.file), lambda: self.NOW
        first, second = self.report(self.NOW - 100), self.report(self.NOW - 50)
        kept.add([first], now)
        self.assertEqual(self.times(kept.add([second, second], now)), [-100, -50])
        self.assertEqual(self.times(kept.add([], lambda: self.NOW + 7 * self.DAY - 75)), [-50])
        self.assertEqual(kept.add([], lambda: self.NOW + 8 * self.DAY), [])

    def test_survives_a_restart_and_a_damaged_file(self):
        recent = int(time.time()) - 60
        history.History(self.file).add([self.report(recent)])
        self.assertEqual(len(history.History(self.file).reports()), 1)
        self.assertEqual([p.name for p in self.file.parent.iterdir()], ["sightings.json"])
        for damaged in ("[{", "7", '{"a": 1}'):
            self.file.write_text(damaged)
            self.assertEqual(history.History(self.file).reports(), [])

    def test_loads_without_a_home_folder(self):  # the Pi runs the page as a user that has none
        with mock.patch.object(Path, "home", side_effect=RuntimeError):
            runpy.run_path(history.__file__)

    def test_bad_reports_are_ignored(self):
        self.assertEqual(history.History(self.file).add([{}, {"id": "a"}, {"id": "a", "payload": "x"}, None]), [])

    def test_a_full_disk_does_not_stop_the_tracker(self):
        kept = history.History(self.file)
        with mock.patch("os.replace", side_effect=OSError("full")):
            self.assertEqual(len(kept.add([self.report(self.NOW)], lambda: self.NOW)), 1)

    def test_the_file_shows_no_place(self):
        history.History(self.file).add([self.report(self.NOW)], lambda: self.NOW)
        text = self.file.read_text()
        for secret in ("40.5", "73.5", "lat", PRIVATE):
            self.assertNotIn(secret, text)

    def test_the_pc_adds_what_the_pi_saved_and_works_without_it(self):
        old, new = self.report(self.NOW - 9), self.report(self.NOW)
        pc = history.PiHistory(mock.Mock(address="10.0.0.5"))
        with mock.patch("subprocess.run", return_value=mock.Mock(stdout=json.dumps({"results": [old, new]}))):
            self.assertEqual(self.times(pc.add([new])), [-9, 0])
        for problem in ({"side_effect": OSError}, {"side_effect": history.subprocess.TimeoutExpired("ssh", 15)}, {"return_value": mock.Mock(stdout=b"")}):
            with mock.patch("subprocess.run", **problem):
                self.assertEqual(pc.add([new]), [new])


class Web(unittest.TestCase):
    def setUp(self):
        self.tracker = app.Tracker([tag()], app.DemoPi([tag()]))
        self.web = ThreadingHTTPServer(("127.0.0.1", 0), app.make_handler(self.tracker))
        threading.Thread(target=self.web.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.web.server_port}"

    def tearDown(self):
        self.web.shutdown()
        self.web.server_close()

    def get(self, path, **kw):
        with urllib.request.urlopen(urllib.request.Request(self.url + path, **kw)) as r:
            return r.read()

    def test_every_file_and_no_private_key(self):
        for path in app.FILES:
            self.assertTrue(self.get(path), path)
        self.assertIn(b"KNOWN = null", self.get("/"))
        body = self.get("/api/locations")
        self.assertEqual(len(json.loads(body)["tags"][0]["sightings"]), 59)
        page = self.get("/")
        self.assertIn(b'"canBeep": true', page)
        self.assertNotIn(b"/app.js", page)
        self.assertEqual(gzip.decompress(self.get("/", headers={"Accept-Encoding": "gzip"}))[:15], b"<!doctype html>")
        self.assertNotIn(PRIVATE.encode(), body + page)

    def test_saved_reports_are_served_only_where_they_are_kept(self):
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.get("/api/saved")
        self.assertEqual(e.exception.code, 404)
        with tempfile.TemporaryDirectory() as d:
            self.tracker.history = history.History(Path(d) / "s.json")
            self.tracker.check()
            self.assertEqual(len(json.loads(self.get("/api/saved"))["results"]), 59)
            self.tracker.tried, self.tracker.pi.reports = 0, lambda ids: []
            self.tracker.check()
            self.assertEqual(len(self.tracker.known()["tags"][0]["sightings"]), 59)

    def test_blocks_other_sites(self):
        for host in ("tracker", "tracker.tail1234.ts.net", "localhost:8765"):
            self.get("/api/alive", headers={"Host": host})
        for kw in ({"headers": {"Host": "evil.example"}}, {"headers": {"Host": "ts.net.evil.example"}}, {"method": "POST"}):
            with self.assertRaises(urllib.error.HTTPError) as e:
                self.get("/api/ring" if "method" in kw else "/api/locations", **kw)
            self.assertEqual(e.exception.code, 403)

    def test_beep(self):
        self.assertEqual(json.loads(self.get("/api/ring", method="POST", headers={"X-Tracker": "1"}))["state"], "sending")

    def test_distance_set_up_and_read(self):
        post = {"method": "POST", "headers": {"X-Tracker": "1"}, "data": b"[[3,-58],[6,-65],[12,-71],[24,-78]]"}
        self.assertFalse(json.loads(self.get("/api/nearby?tag=1&seconds=20"))["ready"])
        self.assertEqual(self.get("/api/distance", **post), b"{}")
        self.assertEqual(len(json.loads(self.get("/api/nearby?tag=1&seconds=x"))["feet"]), 3)
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.get("/api/distance", method="POST", data=post["data"])
        self.assertEqual(e.exception.code, 403)

    def test_warnings_can_be_turned_on_and_off(self):
        def code(path, **kw):
            try:
                self.get(path, **kw)
                return 200
            except urllib.error.HTTPError as e:
                return e.code
        ours = {"method": "POST", "headers": {"X-Tracker": "1"}}
        self.assertIn(b"showNotification", self.get("/sw.js"))
        self.assertEqual(json.loads(self.get("/manifest.json"))["display"], "standalone")
        self.assertEqual((code("/api/push"), code("/api/push", data=b"{}", **ours)), (404, 404))
        self.tracker.notifier = mock.Mock(**{"public_key.return_value": "abc"})
        self.assertEqual(json.loads(self.get("/api/push")), {"key": "abc"})
        self.assertEqual(code("/api/push", data=b'{"endpoint": "x"}', **ours), 200)
        self.assertEqual(code("/api/push/off", data=b'{"endpoint": "x"}', **ours), 200)
        self.tracker.notifier.add.assert_called_once_with({"endpoint": "x"})
        self.tracker.notifier.remove.assert_called_once_with("x")
        self.assertEqual(code("/api/push/off", data=b"[]", **ours), 502)
        self.assertEqual(code("/api/push", data=b"{}", method="POST"), 403)
        self.tracker.notifier.warn.side_effect = KeyError("x")
        self.tracker.check()
        self.tracker.notifier.warn.assert_called_once()
        self.assertTrue(self.tracker.known()["tags"][0]["sightings"])

    def test_pi_unreachable_is_explained(self):
        self.tracker.pi = app.Pi("127.0.0.1")
        self.tracker.pi.call = lambda *a, **k: (_ for _ in ()).throw(app.PiError("Can't reach the Pi."))
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.get("/api/locations")
        self.assertIn("Can't reach the Pi", json.loads(e.exception.read())["error"])

    def test_remembers_the_pi_when_the_name_lookup_fails(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(app, "LAST_ADDRESS", Path(d) / "a"):
            pi = app.Pi("tracker.local")
            with mock.patch("socket.getaddrinfo", return_value=[(0, 0, 0, "", ("10.0.0.5", 0))]):
                self.assertEqual(pi.find(), "10.0.0.5")
            with mock.patch("socket.getaddrinfo", side_effect=OSError):
                self.assertEqual(pi.find(), "10.0.0.5")

    def test_asks_apple_at_most_once_a_minute(self):
        calls = []
        self.tracker.pi.reports = lambda ids: calls.append(1) or []
        for t in (1000, 1030, 1059, 1061):
            self.tracker.check(now=lambda: t)
        self.assertEqual(len(calls), 2)

    def test_known_places_come_at_once_while_a_slow_check_runs(self):
        self.tracker.locations(now=lambda: 1000)
        go = threading.Event()
        self.tracker.pi.reports = lambda ids: go.wait(5) and []
        started = time.monotonic()
        reply = self.tracker.locations(now=lambda: 2000)
        self.assertLess(time.monotonic() - started, 0.5)
        self.assertTrue(reply["checking"] and reply["tags"][0]["sightings"])
        go.set()
        self.wait()
        self.assertEqual(self.tracker.known()["tags"][0]["sightings"], [])

    def test_a_failed_check_keeps_the_known_places(self):
        self.tracker.locations(now=lambda: 1000)
        for error in (app.PiError("Can't reach the Pi."), KeyError("x")):
            self.tracker.tried = 0
            self.tracker.pi.reports = mock.Mock(side_effect=error)
            self.tracker.check(now=lambda: 2000)
            known = self.tracker.known()
            self.assertTrue(known["error"] and known["tags"][0]["sightings"] and not known["checking"])

    def wait(self):
        while self.tracker.checking:
            time.sleep(0.01)


if __name__ == "__main__":
    unittest.main()
