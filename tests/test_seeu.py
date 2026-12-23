"""Offline regression suite. Never opens /dev/video* or touches production data."""

import http.client
import json
import math
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from seeu.access import pair_code
from seeu.hub import Hub, sample_interval
from seeu.server import ASSETS, ROOT, WEB, Server
from seeu.store import Journal, quiet_now, validate
from seeu.tracking import Tracker

FEATURE = [1.0] + [0.0] * 55
PERSON = ("person", [0.3, 0.1, 0.5, 0.8], 0.61, FEATURE)
CAT = ("cat", [0.52, 0.4, 0.72, 0.8], 0.72, FEATURE)
ZONE = dict(name="猫碗", kind="cat", rect=[0.5, 0.7, 0.65, 0.91], dwell=5)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.path = Path(self.root.name) / "db"
        self.db = Journal(self.path)
        self.addCleanup(self.db.db.close)
        self.now = time.time()

    def test_validation(self):
        for settings in (
            {"threshold": math.nan},
            {"zones": [dict(ZONE, rect=[0, 0, 1, 1.2])]},
            {"zones": [ZONE, ZONE]},
            {"quiet": ["00:00", "24:00"]},
            {"kinds": []},
            {"shots": 1},
            {"x": 1},
            {"days": True},
            {"pace": "invalid"},
        ):
            with self.assertRaises(ValueError):
                validate(settings)

    def test_hours_across_midnight(self):
        for a, b, at, expected in [
            ("22:30", "07:00", "22:30", True),
            ("22:30", "07:00", "06:59", True),
            ("22:30", "07:00", "07:00", False),
            ("15:00", "16:00", "12:00", False),
            ("15:00", "16:00", "15:59", True),
        ]:
            with patch("seeu.store.time.strftime", return_value=at):
                self.assertEqual(quiet_now([a, b], 0), expected)

    def test_migration_idempotent_even_after_forgetting(self):
        legacy = self.path.parent / "old.json"
        legacy.write_text(json.dumps([dict(cls="person", name="示例", desc=FEATURE)]))
        self.db.import_profiles(legacy)
        self.assertEqual(self.db.profiles[0]["features"], FEATURE)
        self.db.forget(1)
        self.db.import_profiles(legacy)
        self.assertEqual(self.db.profiles, [])

    def test_retention_and_shared_images(self):
        a = self.db.add(self.now - 90000, "enter")
        b = self.db.add(self.now, "rest")
        self.db.attach(b"jpg", [(a, 0), (b, -1)])
        self.db.change(a, True)
        self.db.configure({"days": 1})
        self.assertEqual([r["id"] for r in self.db.query()], [b])
        self.assertIsNone(self.db.photo(a, 0))
        self.assertEqual(self.db.photo(b, -1), b"jpg")
        self.db.change(b)
        self.assertEqual(self.db.db.execute("SELECT count(*) FROM photos").fetchone()[0], 0)

    def test_filter_search_pagination_and_persistence(self):
        for _ in range(5):
            self.db.add(self.now, "zone_in", "cat", "key", "团子", zone="窗台")
        new = self.db.add(self.now, "enter", "person", "other", "访客")
        self.db.change(new, True)
        day = time.strftime("%Y-%m-%d", time.localtime(self.now))
        check = Journal(self.path)
        self.addCleanup(check.db.close)
        self.assertEqual(len(check.query(day, "zone", search="窗")), 5)
        self.assertEqual(check.query(day, "star")[0]["id"], new)
        self.assertEqual(len(check.query(day, "cat", before=5, limit=3)), 3)
        self.assertEqual(sum(check.hours(day)), 6)
        check.clear()
        self.assertEqual(self.db.query(), [])

    def test_tracker_debounce_and_reappearance(self):
        t = Tracker(self.db)
        for i, objects in enumerate(([CAT], [], [], [], [], [], [], [CAT])):
            t.update(objects, self.now + i)
        self.assertFalse(self.db.query())
        t.update([CAT], self.now + 8)
        key = next(iter(t.tracks))
        t.rename(key, "团子")
        t.update([], self.now + 14)
        self.assertEqual([e["action"] for e in self.db.query()], ["leave", "enter"])
        other = Tracker(self.db)
        for i in range(2):
            other.update([CAT], self.now + 15 + i)
        self.assertEqual(other.public(self.now + 16)[0]["label"], "团子")
        self.assertNotIn(key, other.tracks)
        other.rename(next(iter(other.tracks)), "")
        self.assertFalse(self.db.profiles)
        self.assertTrue(all(not e["label"] for e in self.db.query()))

    def test_rename_covers_all_actions_and_preserves_other_subjects(self):
        t = Tracker(self.db)
        for i in range(23):
            x = 0.3 if i < 4 else 0.39
            t.update([("person", [x, 0.1, x + 0.2, 0.8], 0.56, FEATURE), CAT], self.now + i)
        actions = [e["action"] for e in self.db.query()]
        self.assertEqual(actions.count("together"), 1)
        self.assertTrue({"stay", "move", "rest", "enter"}.issubset(actions))
        t.rename(next(iter(t.tracks)), "新名字")
        self.assertTrue(all(e["label"] == "新名字" for e in self.db.query(kind="person")))
        self.assertTrue(all(not e["label"] for e in self.db.query(kind="cat")))

    def test_zone_is_stable_and_filtered(self):
        self.db.configure({"zones": [ZONE]})
        t = Tracker(self.db)
        for i in range(14):
            cat = CAT if i < 11 else ("cat", [0.59, 0.4, 0.79, 0.8], 0.8, FEATURE)
            t.update([cat, PERSON], self.now + i)
        self.assertEqual(
            [e["action"] for e in self.db.query(kind="zone")], ["zone_out", "zone_stay", "zone_in"]
        )

    def test_count_caps_include_favorites(self):
        with patch("seeu.store.MAX_EVENTS", 2), patch("seeu.store.MAX_FRAMES", 1):
            first = self.db.add(self.now, "enter", "cat")
            self.db.change(first, True)
            second = self.db.add(self.now, "move", "cat")
            self.db.attach(b"before", [(second, -1)])
            self.db.attach(b"now", [(second, 0)])
            self.db.add(self.now, "rest", "cat")
            self.assertEqual(len(self.db.query()), 2)
            self.assertEqual(self.db.query(kind="star"), [])
            self.assertEqual(self.db.query()[-1]["frames"], [0])

    def test_unlink_wrong_match_preserves_historic_profile(self):
        t = Tracker(self.db)
        t.update([CAT], self.now)
        t.update([CAT], self.now + 1)
        t.rename(next(iter(t.tracks)), "团子")
        t.reset()
        t.update([CAT], self.now + 2)
        t.update([CAT], self.now + 3)
        t.detach(next(iter(t.tracks)))
        self.assertEqual([e["label"] for e in self.db.query()], ["", "团子"])
        self.assertEqual(len(self.db.profiles), 1)

    def test_daily_counts_are_entries_not_event_totals(self):
        for action in ("enter", "rest", "move", "enter", "zone_in"):
            self.db.add(
                self.now, action, "cat", "id", "阿黄", zone="窗台" if action == "zone_in" else ""
            )
        day = time.strftime("%Y-%m-%d", time.localtime(self.now))
        self.assertEqual(self.db.counts(day), {"cat": 2, "zone": 1})
        self.assertEqual(sorted(row["visits"] for row in self.db.highlights(day)), [1, 2])


class ServiceTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.started = threading.Event()

        def source(stop, publish):
            publish(b"\xff\xd8sample\xff\xd9")
            self.started.set()
            stop.wait(10)
            publish(b"stale")

        self.hub = Hub(Path(root.name), source=source)
        self.addCleanup(self.hub.db.db.close)
        server = Server(("127.0.0.1", 0), self.hub)
        self.addCleanup(server.server_close)
        threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
        ).start()
        self.addCleanup(server.shutdown)
        self.addCleanup(self.hub.power, False, 0)
        self.address = server.server_address
        self.headers = {"X-SeeU": "1", "Content-Type": "application/json"}
        self.cookie = ""

    def request(self, path, data=None, status=200, headers=None):
        c = http.client.HTTPConnection(*self.address, timeout=3)
        self.addCleanup(c.close)
        c.request(
            "POST" if data is not None else "GET",
            ROOT + path,
            json.dumps(data) if data is not None else None,
            {**self.headers, "Cookie": self.cookie, **(headers or {})},
        )
        response = c.getresponse()
        self.assertEqual(response.status, status, path)
        if cookie := response.getheader("Set-Cookie"):
            self.cookie = cookie.split(";")[0]
        value = response.read()
        return value if response.getheader("Content-Type") == "image/jpeg" else json.loads(value)

    def pair(self):
        code = pair_code(self.hub.db)
        self.request("pair", {"code": code.lower()})
        return code

    def test_local_interface_assets(self):
        # The pair form must work before a session exists, without a CDN.
        types = {
            ".js": ("text/javascript", "application/javascript"),
            ".woff2": ("font/woff2",),
            ".css": ("text/css",),
            ".txt": ("text/plain",),
        }
        self.assertEqual(
            set(ASSETS),
            {
                path.name
                for path in WEB.iterdir()
                if path.is_file() and not path.name.startswith(".")
            },
        )
        for name in (*ASSETS, "server.py", "../models/nanodet.onnx", "activity.sqlite"):
            with self.subTest(asset=name):
                conn = http.client.HTTPConnection(*self.address, timeout=3)
                self.addCleanup(conn.close)
                conn.request("GET", "/" + name)
                response = conn.getresponse()
                if name not in ASSETS:
                    self.assertEqual(response.status, 404)
                    continue
                self.assertEqual(response.status, 200)
                self.assertIn("default-src 'self'", response.getheader("Content-Security-Policy"))
                if (ext := Path(name).suffix) in types:
                    self.assertIn(response.getheader("Content-Type").split(";")[0], types[ext])
                self.assertEqual(response.read(), (WEB / name).read_bytes())
        for name in ("AFK-surf contributors", "Lucide", "Cole Bemis", "Inter Project Authors"):
            self.assertIn(name, (WEB / "notices.txt").read_text())
        self.assertFalse(self.started.is_set())

    def test_offline_licenses(self):
        # The device and the source checkout should show the same license texts.
        self.assertIn('href="/licenses.html"', (WEB / "index.html").read_text())
        page = (WEB / "licenses.html").read_text()
        self.assertIn("GPL-3.0-only", page)
        for url, path in [
            ("/license.txt", WEB.parents[1] / "LICENSE"),
            ("/model-license.txt", WEB.parent / "models" / "LICENSE"),
            ("/notices.txt", WEB / "notices.txt"),
        ]:
            with self.subTest(url=url):
                self.assertIn(f'href="{url}"', page)
                conn = http.client.HTTPConnection(*self.address, timeout=3)
                self.addCleanup(conn.close)
                conn.request("GET", url)
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                self.assertEqual(response.getheader("Content-Type"), "text/plain; charset=utf-8")
                self.assertEqual(response.read(), path.read_bytes())
        self.assertFalse(self.started.is_set())

    def test_require_session_and_same_origin(self):
        for path in ("state", "events", "snapshot.jpg", "live", "frame.jpg?id=1"):
            self.request(path, status=401)
        self.request("power", {"on": True}, 401)
        self.assertFalse(self.started.is_set())
        code = self.pair()
        self.request("pair", {"code": code}, 400)
        self.request("power", {"on": True}, 403, headers={"Origin": "https://other.invalid"})
        self.request("power", {"on": True}, 403, headers={"X-SeeU": ""})
        self.assertFalse(self.started.is_set())

    def test_revoke_and_logout(self):
        self.pair()
        old = self.cookie
        self.pair()
        self.request("access/revoke", {})
        self.request("state", status=401, headers={"Cookie": old})
        self.request("state")
        self.request("logout", {})
        self.request("state", status=401)

    def test_read_only_counts(self):
        self.pair()
        token = self.request("integration", {"active": True})["token"]
        headers = {"Cookie": "", "Authorization": "Bearer " + token}
        result = self.request("summary", headers=headers)
        self.assertEqual(set(result), {"status", "person", "cat", "dog", "zones"})
        self.request("state", status=401, headers=headers)
        self.request("power", {"on": True}, 401, headers=headers)
        self.request("integration", {"active": False})
        self.request("summary", status=401, headers=headers)

    def test_camera_switch_and_expiry(self):
        self.pair()
        self.assertEqual(self.request("state")["status"], "off")
        self.request("snapshot.jpg", status=404)
        self.request("power", {"on": True, "minutes": 60})
        self.assertTrue(self.started.wait(1))
        self.assertIn(b"sample", self.request("snapshot.jpg"))
        self.hub.deadline = time.monotonic() - 1
        self.hub.tick()
        self.assertFalse(self.hub.capture_thread.is_alive())
        self.assertIsNone(self.hub.frame)
        self.request("snapshot.jpg", status=404)
        self.request("live", status=503)
        self.assertEqual(self.request("state")["status"], "off")

    def test_private_hours_force_off_without_auto_resume(self):
        self.pair()
        self.request("power", {"on": True})
        with patch("seeu.hub.quiet_now", return_value=True):
            self.request("settings", {"quiet": ["03:00", "04:00"]})
            self.assertFalse(self.hub.running)
            self.request("power", {"on": True}, 400)
        self.hub.tick()
        self.assertFalse(self.hub.running)

    def test_clear_is_explicit_and_all_frames_removed(self):
        self.pair()
        now = time.time()
        e = self.hub.db.add(now, "enter")
        self.hub.previous = (now - 2, b"before")
        self.hub.remember(now, b"now", [e])
        self.hub.remember(now + 3, b"after", [])
        self.assertEqual(self.request("events")["items"][0]["frames"], [-1, 0, 1])
        self.request("events/clear", {}, 400)
        self.request("events/clear", {"confirm": True})
        self.assertFalse(self.request("events")["items"])
        self.assertIsNone(self.hub.previous)
        self.assertFalse(self.hub.pending)
        self.request(f"frame.jpg?id={e}", status=404)

    def test_sampling_slows_on_heat_or_idle(self):
        self.assertLess(sample_interval("auto", True, 50), sample_interval("auto", False, 50))
        self.assertGreater(sample_interval("fast", True, 81), sample_interval("fast", True, 60))

    def test_demo_never_calls_capture(self):
        app = Hub(None, True, source=lambda *_: self.fail("demo accessed hardware"))
        self.addCleanup(app.db.db.close)
        app.power(False, 0)
        app.power(True, 0)
        self.assertIsNone(app.capture_thread)
        self.assertTrue(app.state()["demo"])
        self.assertEqual(len(self.hub.db.query()), 0)
