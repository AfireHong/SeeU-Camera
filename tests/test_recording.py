"""Loop recorder regression suite with a tiny fake encoder. No codecs or camera required."""

import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from seeu.hub import Hub
from seeu.recording import Archive, LowSpace, Recorder
from seeu.store import validate


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / "recordings"
        self.folder.mkdir()
        self.files = []
        for i in range(3):
            file = self.folder / f"seeu-{1700000000000 + i * 60000}-abc00def-60000.mp4"
            file.write_bytes(bytes([i]) * 100)
            self.files.append(file)
        self.archive = Archive(self.folder)

    def test_quota_removes_oldest_but_open_reader_can_finish(self):
        key = self.archive.page()["items"][-1]["id"]
        with self.archive.open(key) as reader, patch("seeu.recording.RESERVE", 0):
            self.archive.ensure_space(260, pending=45, margin=10)
            self.assertIsNone(self.archive.open(key))
            self.assertFalse(self.files[0].exists())
            self.assertEqual(reader.read(), bytes(100))
        self.assertEqual(self.archive.used, 200)
        self.assertEqual(self.archive.snapshot["seconds"], 120)
        self.assertEqual(Archive(self.folder).page()["items"], self.archive.page()["items"])
        self.assertTrue(all(path.exists() for path in self.files[1:]))

    def test_reserve_preserves_footage_if_pruning_cannot_help(self):
        with patch("seeu.recording.shutil.disk_usage", return_value=SimpleNamespace(free=1)):
            with self.assertRaises(LowSpace):
                self.archive.ensure_space(10**8)
        self.assertEqual(len(self.archive.clips), 3)
        with (
            patch("seeu.recording.RESERVE", 100),
            patch(
                "seeu.recording.shutil.disk_usage",
                side_effect=[SimpleNamespace(free=n) for n in (60, 160)],
            ),
        ):
            self.archive.ensure_space(1000, margin=10)
        self.assertFalse(self.files[0].exists())
        self.assertEqual(len(self.archive.clips), 2)
        with patch("seeu.recording.MAX_CLIPS", 2), patch("seeu.recording.RESERVE", 0):
            self.archive.ensure_space(1000, margin=10)
        self.assertEqual(self.archive.used, 100)
        with self.assertRaises(LowSpace):
            self.archive.ensure_space(200, pending=201, margin=0)
        self.assertTrue(self.files[-1].exists())

    def test_partial_cleanup_is_lazy_and_restricted(self):
        other = self.folder / "other.mp4"
        other.write_bytes(b"never delete")
        partial = self.folder / "seeu-1700000000000-abc00def.part"
        partial.touch()
        unrelated = self.folder / "other.part"
        unrelated.touch()
        link = self.folder / "seeu-1700000020000-deadbeef-1234.mp4"
        link.symlink_to(other)
        archive = Archive(self.folder)
        self.assertTrue(partial.exists())  # seeuctl may run while another process is writing
        self.assertEqual(len(archive.clips), 3)
        archive.prepare()
        self.assertFalse(partial.exists())
        partial.touch()
        archive.clear()
        self.assertTrue(partial.exists())
        self.assertTrue(unrelated.exists())
        self.assertTrue(link.is_symlink())
        self.assertEqual(other.read_bytes(), b"never delete")
        self.assertIsNone(archive.open("../../other"))

    def test_reject_symlinks_and_unexpected_replacements(self):
        target = self.files[0]
        key = self.archive.page()["items"][-1]["id"]
        target.unlink()
        target.symlink_to(self.files[1])
        self.assertIsNone(self.archive.open(key))
        target.unlink()
        target.write_bytes(b"wrong size")
        self.assertIsNone(self.archive.open(key))
        alias = self.folder.parent / "link"
        alias.symlink_to(self.folder, target_is_directory=True)
        archive = Archive(alias)
        self.assertFalse(archive.clips)
        with self.assertRaises(OSError):
            archive.prepare()

    def test_local_time_filters_pagination_and_event_lookup(self):
        with patch("seeu.recording.PAGE", 2):
            first = self.archive.page()
            self.assertTrue(first["more"])
            second = self.archive.page(before=first["items"][-1]["id"])
            self.assertFalse(second["more"])
            self.assertEqual(len(second["items"]), 1)
            self.assertEqual(second["items"][0], self.archive.at(1700000000))
        self.assertIsNone(self.archive.at(1699999999))
        self.assertIsNone(self.archive.at(1700000180))
        self.assertEqual(self.archive.at(1700000060)["start"], 1700000060)
        stamp = time.localtime(1700000000)
        local = self.archive.page(time.strftime("%Y-%m-%d", stamp), hour=str(stamp.tm_hour))
        self.assertIn(self.archive.at(1700000000), local["items"])
        self.assertFalse(self.archive.page("2000-01-01")["items"])


class FakeEncoder:
    fps = 15
    hardware = True

    def __init__(self, path, software):
        self.hardware = not software
        self.path = path
        self.frames = []
        self.path.touch()

    def push(self, data, elapsed):
        self.frames.append((data, elapsed))
        self.path.write_bytes(b"".join(f[0] for f in self.frames))

    def finish(self):
        pass

    def abort(self):
        pass


class RecorderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        space = patch("seeu.recording.shutil.disk_usage", return_value=SimpleNamespace(free=10**10))
        space.start()
        self.addCleanup(space.stop)
        self.cfg = validate({"loop": True})
        self.recorder = Recorder(self.root / "recordings", FakeEncoder)
        self.addCleanup(self.stop)

    def wait_until(self, predicate):
        end = time.monotonic() + 2
        while not predicate():
            if time.monotonic() > end:
                self.fail("Timed out waiting for encoder")
            time.sleep(0.005)

    def stop(self):
        self.recorder.cut()
        self.assertTrue(self.recorder.drain(2))

    def test_settings_are_strict_and_backward_compatible(self):
        self.assertFalse(validate({"shots": True})["loop"])
        self.assertEqual(self.cfg["loopGiB"], 4)
        self.assertEqual(self.cfg["loopMinutes"], 1)
        for bad in (
            {"loop": 1},
            {"loop": None},
            {"loopGiB": True},
            {"loopGiB": 0},
            {"loopGiB": 256},
            {"loopMinutes": 0},
            {"loopMinutes": "1"},
            {"loopMinutes": True},
            {"loopMinutes": 2},
        ):
            with self.assertRaises(ValueError):
                validate(bad)

    def test_segment_boundary_and_capture_is_not_blocked(self):
        rec = self.recorder
        gate = threading.Event()
        started = threading.Event()

        class SlowFinish(FakeEncoder):
            def finish(self):
                started.set()
                gate.wait(2)

        rec.factory = SlowFinish
        rec.submit(b"first", 1, self.cfg)
        self.wait_until(lambda: rec.active)
        self.assertFalse(rec.archive.clips)
        rec.submit(b"last", 60.933, self.cfg)
        rec.submit(b"next", 61, self.cfg)
        self.assertTrue(started.wait(1))
        for i in range(1, 6):
            rec.submit(bytes([i]), 61 + i / 15, self.cfg)
        self.assertFalse(rec.archive.clips)
        gate.set()
        self.wait_until(lambda: len(rec.archive.clips) == 1 and not rec.pending)
        self.stop()
        self.assertEqual(len(rec.archive.clips), 2)
        contents = set(path.read_bytes() for path in rec.archive.directory.glob("*.mp4"))
        self.assertEqual(contents, {b"firstlast", b"next" + bytes(range(1, 6))})
        self.assertFalse(list(rec.archive.directory.glob("*.part")))
        self.assertIsNone(rec.active)

    def test_cut_discards_backlog_during_encoder_startup(self):
        gate = threading.Event()
        starting = threading.Event()

        class SlowStart(FakeEncoder):
            def __init__(self, *args):
                super().__init__(*args)
                starting.set()
                gate.wait(2)

        rec = self.recorder
        rec.factory = SlowStart
        rec.submit(b"old", 1, self.cfg)
        self.assertTrue(starting.wait(1))
        for n in range(100):
            rec.submit(b"old", n + 2, self.cfg)
        self.assertLessEqual(len(rec.pending), 24)
        rec.cut()
        rec.submit(b"fresh", 103, self.cfg)
        gate.set()
        self.wait_until(lambda: rec.active)
        self.stop()
        (clip,) = rec.archive.page()["items"]
        with rec.archive.open(clip["id"]) as f:
            self.assertEqual(f.read(), b"fresh")

    def test_disk_pressure_pauses_and_recovers(self):
        rec = self.recorder
        with patch("seeu.recording.shutil.disk_usage", return_value=SimpleNamespace(free=0)):
            rec.submit(b"nothing", time.monotonic(), self.cfg)
            self.assertTrue(rec.drain(1))
        self.assertIn("空间不足", rec.status()["error"])
        rec.submit(b"wait", time.monotonic(), self.cfg)
        self.assertIsNone(rec.worker)
        rec.submit(b"recovered", rec.retry + 0.1, self.cfg)
        self.wait_until(lambda: rec.active and not rec.error)
        self.stop()
        self.assertEqual(rec.archive.used, len(b"recovered"))

    def test_encoder_failure_never_exposes_partial_and_retries_software(self):
        rec = self.recorder

        class FailingEncoder(FakeEncoder):
            def push(self, data, elapsed):
                super().push(data, elapsed)
                if self.hardware:
                    raise RuntimeError("Fake hardware failure")

        rec.factory = FailingEncoder
        with self.assertLogs(level="ERROR"):
            rec.submit(b"old", time.monotonic(), self.cfg)
            self.assertTrue(rec.drain(1))
        self.assertFalse(list(rec.archive.directory.iterdir()))
        self.assertTrue(rec.error)
        rec.submit(b"new", rec.retry + 0.1, self.cfg)
        self.wait_until(lambda: rec.active)
        self.assertEqual(rec.active["engine"], "cpu")
        self.stop()
        self.assertEqual(rec.archive.used, 3)

    def test_opt_in_shutter_private_hours_timer_disable_and_restart(self):
        started = threading.Event()

        def fixture(stop, publish):
            publish(b"sample")
            started.set()
            stop.wait(5)
            publish(b"stale")

        hub = Hub(self.root, source=fixture)
        self.addCleanup(hub.db.db.close)
        self.addCleanup(hub.power, False, 0)
        hub.recorder = self.recorder
        hub.power(True, 0)
        self.assertTrue(started.wait(1))
        hub.power(False, 0)
        self.assertFalse(hub.recorder.archive.directory.exists())
        hub.configure({"loop": True})
        self.assertFalse(hub.running)
        hub.power(True, 0)
        self.wait_until(lambda: self.recorder.active)
        hub.configure({"loop": False})
        self.assertTrue(hub.running)
        self.assertTrue(self.recorder.drain(1))
        hub.publish(b"excluded", hub.stop)
        hub.configure({"loop": True})
        hub.publish(b"again", hub.stop)
        self.wait_until(lambda: self.recorder.active)
        with patch("seeu.hub.quiet_now", return_value=True):
            hub.publish(b"excluded", hub.stop)
            hub.tick()
            self.assertFalse(hub.running)
            with self.assertRaises(ValueError):
                hub.power(True, 0)
        self.assertTrue(self.recorder.drain(1))
        hub.tick()
        self.assertFalse(hub.running)
        hub.power(True, 15)
        self.wait_until(lambda: self.recorder.active)
        hub.deadline = time.monotonic() - 1
        hub.publish(b"excluded", hub.stop)
        hub.tick()
        self.assertTrue(self.recorder.drain(1))
        reboot = Hub(self.root, source=fixture)
        self.addCleanup(reboot.db.db.close)
        self.assertTrue(reboot.db.settings["loop"])
        self.assertNotIn("loop", reboot.db.get("settings"))
        self.assertTrue(reboot.db.get("recording")["loop"])
        self.assertFalse(reboot.running)
        self.assertEqual(reboot.state()["recording"]["count"], 3)
        self.assertEqual(reboot.state()["recording"]["bytes"], len(b"sampleagainsample"))

    def test_demo_uses_packaged_silent_sample_and_in_memory_rollover(self):
        rec = Recorder(None)
        with patch("seeu.recording.time.time", return_value=1700000000) as now:
            for i in range(9):
                now.return_value = 1700000000 + 8 * i
                rec.submit(b"", i, self.cfg)
        rec.cut()
        self.assertIsNone(rec.active)
        self.assertEqual(len(rec.archive.clips), 6)
        self.assertIsNone(rec.archive.at(1700000000))
        with rec.archive.open(rec.archive.page()["items"][0]["id"]) as file:
            self.assertEqual(file.read(8)[4:], b"ftyp")
        rec.archive.clear()
        self.assertEqual(rec.status()["count"], 0)
