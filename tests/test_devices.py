"""V4L2 fixtures and hot-plug tests. No camera nodes are opened."""

import json
import os
import stat
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from seeu.devices import DEMO, Catalog, Devices, identity, is_capture, modes_from, probe
from seeu.hub import Hub

INFO = """
Driver Info:
    Driver name      : uvcvideo
    Card type        : Test Cam: Test Cam
    Bus info         : private bus
    Driver version   : 6.1.1
    Capabilities     : 0x84a00001
        Video Capture
        Metadata Capture
    Device Caps      : 0x04200001
Media Driver Info:
    Driver name      : ignore
ioctl: VIDIOC_ENUM_FMT
    Type: Video Capture
    [0]: 'MJPG' (Motion-JPEG, compressed)
        Size: Discrete 3840x2160
            Interval: Discrete 0.033s (30.000 fps)
        Size: Discrete 1920x1080
            Interval: Discrete 0.033s (30.000 fps)
            Interval: Discrete 0.033s (30.000 fps)
            Interval: Discrete 0.033s (29.970 fps)
        Size: Discrete 1280x720
            Interval: Discrete 0.017s (60.000 fps)
            Interval: Discrete 0.033s (30.000 fps)
    [1]: 'YUYV' (YUYV 4:2:2)
        Size: Discrete 1920x1080
            Interval: Discrete 0.200s (5.000 fps)
        Size: Discrete 640x480
            Interval: Discrete 0.033s (30.000 fps)
    [2]: 'H264' (H.264)
        Size: Discrete 1280x720
"""
META = INFO.replace("0x04200001", "0x04a00000")
FIRST, SECOND = DEMO.cameras


class Discovery(unittest.TestCase):
    def test_per_node_capture_flags(self):
        self.assertTrue(is_capture(INFO))
        self.assertFalse(is_capture(META))
        self.assertTrue(is_capture("Capabilities : 0x04001000"))
        self.assertFalse(is_capture("Capabilities : 0x84a00001"))
        self.assertFalse(is_capture("Device Caps : 0x04008001"))
        self.assertFalse(is_capture("no device"))

    def test_supported_modes_and_exact_caps(self):
        modes = modes_from(INFO)
        self.assertEqual(len(modes), 6)
        self.assertEqual(modes[0].key, "MJPG-1920x1080-30")
        self.assertEqual(modes[0].pipeline(), "image/jpeg,width=1920,height=1080,framerate=30/1")
        self.assertIn("30000/1001", modes[1].pipeline())
        self.assertEqual(modes[2].key, "MJPG-1280x720-30")
        raw = modes_from(INFO.split("60.000 fps)")[-1])
        self.assertEqual(raw[0].key, "YUYV-640x480-30")
        self.assertIn("video/x-raw,format=YUY2", raw[0].pipeline())
        self.assertIn("jpegenc", raw[0].pipeline())
        flexible = modes_from("[0]: 'NV12'\n Size: Discrete 1280x720")
        self.assertNotIn("framerate=", flexible[0].pipeline())

    def test_stepwise_and_continuous_modes_respect_grid_and_limits(self):
        available = modes_from("[0]: 'YUYV'\n Size: Stepwise 320x240 - 1600x1200 with step 160/120")
        keys = {m.key for m in available}
        self.assertIn("YUYV-1280x720-0", keys)
        self.assertNotIn("YUYV-960x540-0", keys)
        self.assertNotIn("YUYV-1600x1200-0", keys)
        self.assertEqual(
            modes_from("[0]: 'MJPG'\n Size: Continuous 8x8 - 4096x4096")[0].width, 1920
        )
        self.assertFalse(modes_from("[0]: 'MJPG'\n Size: Stepwise 0x0 - 4096x4096 with step 0/0"))

    def test_port_and_stream_binding_survives_number_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            one, two = root / "socket-one" / "interface", root / "socket-two" / "interface"
            for port in (one, two):
                port.mkdir(parents=True)
                (port.parent / "serial").write_text("same-serial")

            def read(number, port, index):
                entry = root / f"video{number}"
                entry.mkdir()
                (entry / "device").symlink_to(port)
                (entry / "index").write_text(str(index))
                return identity(entry, "Cam same-serial: Cam", "uvcvideo")

            key, name = read(0, one, 0)
            self.assertEqual(name, "Cam")
            self.assertEqual(read(3, one, 0)[0], key)
            self.assertNotEqual(read(1, one, 1)[0], key)
            self.assertNotEqual(read(2, two, 0)[0], key)
            (one.parent / "serial").write_text("other")
            self.assertNotEqual(read(6, one, 0)[0], key)

    def test_probe_has_no_stream_flags(self):
        with patch("seeu.devices.subprocess.run") as run:
            run.return_value = SimpleNamespace(returncode=0, stdout=INFO)
            self.assertEqual(probe("/dev/video8"), INFO)
            self.assertEqual(
                run.call_args.args[0],
                ["v4l2-ctl", "-d", "/dev/video8", "--info", "--list-formats-ext"],
            )
            self.assertEqual(run.call_args.kwargs["env"]["LC_ALL"], "C")
            self.assertLessEqual(run.call_args.kwargs["timeout"], 2)
            for value in ("/etc/passwd", "/dev/video1 ! fakesink", "/dev/video3\n", "/dev/video-2"):
                with self.assertRaises(ValueError):
                    probe(value)
            run.assert_called_once()

    def test_scan_filters_metadata_and_invalidates_cache(self):
        entries = [
            SimpleNamespace(name=f"video{i}", stat=lambda: SimpleNamespace(st_ino=10))
            for i in (0, 1)
        ]
        dev = SimpleNamespace(st_mode=stat.S_IFCHR, st_dev=1, st_ino=1, st_rdev=1)
        with (
            patch("seeu.devices.unbound_usb", return_value=False),
            patch.object(Path, "glob", return_value=entries[:1]),
            patch.object(os, "lstat", return_value=dev),
            patch("seeu.devices.identity", return_value=("key", "Test Cam")),
            patch("seeu.devices.probe", return_value=INFO) as inspect,
        ):
            devices = Devices()
            result = devices.scan()
            self.assertEqual(devices.scan(), result)
            inspect.assert_called_once()
            camera, _ = result.resolve()
            self.assertEqual(camera.driver, "uvcvideo")
            self.assertEqual(camera.version, "6.1.1")
            self.assertNotIn("private", json.dumps(camera.public()))
            camera.check()
            dev.st_ino = 2
            with self.assertRaises(ValueError):
                camera.check()
            inspect.return_value = META
            self.assertFalse(devices.scan().cameras)
            inspect.side_effect = FileNotFoundError(2, "unknown", "v4l2-ctl")
            self.assertIn("v4l-utils", devices.scan(True).notes[0])

    def test_unbound_usb_hint_and_no_demo_probe(self):
        with (
            patch("seeu.devices.unbound_usb", return_value=True) as usb,
            patch.object(Path, "glob", return_value=[]),
        ):
            self.assertEqual(Devices(demo=True).scan(), DEMO)
            usb.assert_not_called()
            self.assertIn("UVC", Devices().scan().notes[0])

    def test_catalog_rejects_unusable_ambiguous_or_unknown_modes(self):
        unsupported = replace(FIRST, modes=())
        self.assertEqual(Catalog((unsupported, SECOND)).resolve()[0], SECOND)
        for listing, key, mode in [
            (DEMO, None, "auto"),
            (Catalog((unsupported,)), FIRST.key, "auto"),
            (Catalog((FIRST, FIRST)), FIRST.key, "auto"),
            (DEMO, FIRST.key, "YUYV-640x360-30"),
            (DEMO, "/dev/video0", "auto"),
        ]:
            with self.assertRaises(ValueError):
                listing.resolve(key, mode)


class Switch(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.catalog = DEMO
        self.started = []
        self.unplug = threading.Event()
        self.hub = self.start()

    def scan(self, refresh=False):
        return self.catalog

    def start(self):
        def fixture(stop, publish):
            key = self.hub.choice["id"]
            self.started.append(key)
            publish(key.encode())
            while not stop.wait(0.01):
                if self.unplug.is_set():
                    return
            publish(b"stale")

        hub = Hub(self.directory, source=fixture, devices=self)
        self.addCleanup(hub.db.db.close)
        self.addCleanup(hub.shutdown)
        return hub

    def wait(self, predicate, timeout=2):
        with self.hub.lock:
            self.assertTrue(self.hub.lock.wait_for(predicate, timeout))

    def test_one_camera_automatic_multiple_require_selection(self):
        with self.assertRaisesRegex(ValueError, "多个"):
            self.hub.power(True, 0)
        self.assertFalse(self.started)
        self.catalog = Catalog((SECOND,))
        self.hub.power(True, 0)
        self.wait(self.hub.current)
        self.assertEqual(self.started, [SECOND.key])
        self.assertEqual(self.hub.db.get("camera")["id"], SECOND.key)

    def test_off_selection_persists_across_reboot_and_renumber(self):
        self.hub.select_camera(SECOND.key, SECOND.modes[1].key, self.hub.stream_id)
        self.assertFalse(self.hub.running)
        self.hub.shutdown()
        self.catalog = Catalog((replace(SECOND, node="/dev/video8"),))
        self.hub = self.start()
        self.assertEqual(self.hub.state()["status"], "off")
        self.assertFalse(self.started)
        self.hub.power(True, 15)
        self.wait(self.hub.current)
        self.assertEqual(self.hub.state()["mode"]["width"], 640)
        self.assertEqual(self.started, [SECOND.key])

    def test_switch_ends_segment_discards_old_frames_and_keeps_deadline(self):
        hub = self.hub
        hub.select_camera(FIRST.key, "auto", hub.stream_id)
        hub.power(True, 15)
        self.wait(hub.current)
        old_stop, deadline, epoch = hub.stop, hub.deadline, hub.recorder.epoch
        hub.previous = (time.time(), b"old")
        hub.pending = [(1, time.time())]
        hub.select_camera(SECOND.key, "auto", hub.stream_id)
        self.wait(hub.current)
        self.assertEqual(hub.deadline, deadline)
        self.assertTrue(old_stop.is_set())
        self.assertGreater(hub.recorder.epoch, epoch)
        self.assertEqual(hub.frame, SECOND.key.encode())
        self.assertFalse(hub.pending or hub.previous)
        hub.publish(b"old", old_stop)
        self.assertEqual(hub.frame, SECOND.key.encode())
        self.assertEqual(self.started, [FIRST.key, SECOND.key])

    def test_disconnect_never_falls_back_to_another_camera(self):
        hub = self.hub
        hub.select_camera(FIRST.key, "auto", hub.stream_id)
        hub.power(True, 15)
        self.wait(hub.current)
        self.catalog = Catalog((replace(SECOND, node=FIRST.node),))
        with self.assertLogs(level="ERROR"):
            self.unplug.set()
            self.wait(lambda: bool(hub.error))
        self.unplug.clear()
        self.wait(lambda: "等待" in hub.error, 5)
        self.assertIsNone(hub.frame)
        self.assertFalse(hub.current())
        self.assertEqual(self.started, [FIRST.key])
        self.catalog = Catalog((SECOND, replace(FIRST, node="/dev/video6")))
        self.wait(hub.current, 5)
        self.assertEqual(self.started, [FIRST.key, FIRST.key])

    def test_stale_selection_and_open_cannot_override_shutter(self):
        hub = self.hub
        before = hub.stream_id
        hub.select_camera(FIRST.key, "auto", before)
        with self.assertRaises(ValueError):
            hub.power(True, 0, before)
        hub.power(True, 0)
        self.wait(hub.current)
        before = hub.stream_id
        hub.power(False, 0)
        with self.assertRaises(ValueError):
            hub.select_camera(SECOND.key, "auto", before)
        self.assertFalse(hub.running)
        self.assertEqual(hub.choice["id"], FIRST.key)

    def test_deadline_and_privacy_prevent_restart(self):
        hub = self.hub
        hub.select_camera(FIRST.key, "auto", hub.stream_id)
        hub.power(True, 15)
        self.wait(hub.current)
        hub.deadline = time.monotonic() - 1
        hub.select_camera(SECOND.key, "auto", hub.stream_id)
        self.assertFalse(hub.running)
        hub.power(True, 0)
        self.wait(hub.current)
        with patch("seeu.hub.quiet_now", return_value=True):
            hub.select_camera(FIRST.key, "auto", hub.stream_id)
            self.assertFalse(hub.running)
            with self.assertRaises(ValueError):
                hub.power(True, 0)
        self.assertEqual(self.started, [FIRST.key, SECOND.key])

    def test_no_change_or_invalid_mode_does_not_cut_live_stream(self):
        hub = self.hub
        hub.select_camera(FIRST.key, "auto", hub.stream_id)
        hub.power(True, 15)
        self.wait(hub.current)
        stream = hub.stream_id
        hub.select_camera(FIRST.key, "auto", stream)
        with self.assertRaises(ValueError):
            hub.select_camera(SECOND.key, "made-up", stream)
        self.assertEqual(hub.stream_id, stream)
        self.assertTrue(hub.current())
