"""Coordinate capture, inference, privacy, activity and board health."""

import logging
import threading
import time
from collections import deque
from pathlib import Path

from . import __version__
from .metrics import Metrics
from .recording import Recorder
from .store import Journal, quiet_now
from .tracking import Tracker

MIB = 1024**2
GIB = 1024**3


def sample_interval(pace, active, temp):
    if temp >= 78:
        return 2.5
    if pace == "fast":
        return 0.48
    if pace == "eco":
        return 1.25 if active else 2.5
    return 0.67 if active else 1.65


class Hub:
    def __init__(self, directory, demo=False, source=None):
        self.demo = demo
        self.source = source
        self.db = Journal(":memory:" if demo else directory / "activity.sqlite")
        self.tracker = Tracker(self.db)
        self.metrics = Metrics(directory)
        self.recorder = Recorder(None if demo else directory / "recordings")
        self.lock = threading.Condition(threading.RLock())
        self.power_lock = threading.Lock()
        self.running = False
        self.capture_thread = None
        self.stop = threading.Event()
        self.exiting = threading.Event()
        self.threads = []
        self.sequence = 0
        self.stream_id = 0
        self.generation = 0
        self.deadline = 0
        self.viewers = 0
        self.started = time.monotonic()
        self.demo_frame = (Path(__file__).parent / "sample.jpg").read_bytes() if demo else None
        self.reset()
        if demo:
            self.seed()
            self.power(True, 0)

    def seed(self):
        now = time.time()
        self.db.configure(
            {
                "zones": [
                    {
                        "name": "沙发",
                        "rect": [0.01, 0.05, 0.49, 0.55],
                        "kind": "cat",
                        "dwell": 30,
                    }
                ]
            }
        )
        for ago, action, kind, zone, duration in [
            (21431, "enter", "person", "", 0),
            (21000, "leave", "person", "", 431),
            (13900, "enter", "cat", "", 0),
            (13890, "zone_in", "cat", "沙发", 0),
            (13854, "zone_stay", "cat", "沙发", 36),
            (13300, "zone_out", "cat", "沙发", 590),
            (13280, "leave", "cat", "", 620),
            (3820, "enter", "person", "", 0),
            (3690, "leave", "person", "", 130),
        ]:
            ident = self.db.add(
                now - ago,
                action,
                kind,
                "sample-cat-1" if kind == "cat" else "sample-person-2",
                "年糕" if kind == "cat" else "访客",
                None,
                zone,
                duration,
                0.68,
            )
            if action == "zone_stay":
                self.db.change(ident, True)

    def reset(self):
        self.stream_id += 1
        self.frame = None
        self.last = 0
        self.fps = 0
        self.stamps = deque(maxlen=120)
        self.inferences = deque(maxlen=8)
        self.infer_ms = 0
        self.error = ""
        self.vision_error = False
        self.tracker.reset()
        self.clear_buffer()

    def clear_buffer(self):
        self.previous = None
        self.pending = []

    def power(self, enabled, minutes):
        if (
            type(enabled) is not bool
            or minutes not in (0, 15, 30, 60, 120, 240, 480)
            or type(minutes) is not int
        ):
            raise ValueError("请选择有效时长")
        with self.power_lock:
            with self.lock:
                if enabled and self.exiting.is_set():
                    raise ValueError("服务关闭中")
                if enabled and quiet_now(self.db.settings["quiet"], time.time()):
                    raise ValueError("隐私时段内不可开启")
                if enabled and self.running:
                    return
                if enabled and self.capture_thread and self.capture_thread.is_alive():
                    raise ValueError("镜头释放中，请稍后再试")
                self.generation += 1
                self.reset()
                self.running = enabled
                self.deadline = time.monotonic() + minutes * 60 if minutes and enabled else 0
                self.lock.notify_all()
                if enabled:
                    self.stop = threading.Event()
                    if self.demo:
                        self.publish(self.demo_frame, self.stop)
                        self.demo_track()
                    else:
                        self.capture_thread = threading.Thread(
                            target=self.capture, args=(self.stop,), daemon=True
                        )
                        self.capture_thread.start()
                    return
                self.stop.set()
                self.recorder.cut()
            if self.capture_thread:
                self.capture_thread.join(timeout=2)
                if self.capture_thread.is_alive():
                    raise ValueError("已切断画面，镜头释放中")

    def demo_track(self):
        if (
            self.db.settings["pace"] == "view"
            or "cat" not in self.db.settings["kinds"]
            or self.db.settings["threshold"] > 0.681
        ):
            return
        now = time.time()
        item = ("cat", [0.536, 0.424, 0.674, 0.862], 0.681, [1.0] + [0.0] * 55)
        self.tracker.update([item], now - 2)
        self.tracker.update([item], now - 1)
        t = next(iter(self.tracker.tracks.values()))
        if not self.db.get("sample_named"):
            self.tracker.rename(t.key, "年糕")
            self.db.rename("sample-cat-1", "cat", t.label, t.features, t.profile)
            self.db.put("sample_named", True)
        t.began = now - 128
        t.next_mark = 2
        with self.db.db:
            self.db.db.execute("UPDATE events SET ts=? WHERE track=?", (t.began, t.key))
        self.tracker.emit(now - 117, "move", t)
        self.tracker.emit(now - 98, "rest", t)
        self.tracker.emit(now - 68, "stay", t, duration=60)
        self.tracker.series.clear()
        for ago in range(90, 0, -1):
            self.tracker.series.append([now - ago, 0, 1, 0])
        self.tracker.series = deque(sorted(self.tracker.series), maxlen=91)

    def capture(self, stop):
        def publish(data):
            self.publish(data, stop)

        while not stop.is_set():
            try:
                if self.source:
                    self.source(stop, publish)
                else:
                    from .camera import capture

                    capture(stop, publish)
                if not stop.is_set():
                    raise RuntimeError("Capture stopped")
            except Exception:
                logging.exception("Capture unavailable")
                with self.lock:
                    if stop.is_set():
                        break
                    self.error = "未收到画面，正在重连"
                    self.recorder.cut()
                    self.frame = None
                    self.stream_id += 1
                    self.generation += 1
                    self.tracker.reset()
                    self.clear_buffer()
                    self.lock.notify_all()
                stop.wait(3)

    def publish(self, data, stop):
        with self.lock:
            if stop.is_set() or not self.running:
                return
            now = time.monotonic()
            cfg = self.db.settings
            if (self.deadline and now >= self.deadline) or quiet_now(cfg["quiet"], time.time()):
                # A frame can race the once-a-second shutdown check.
                return
            if cfg["loop"]:
                self.recorder.submit(data, now, cfg)
            self.last = now
            self.frame = data
            self.error = ""
            self.sequence += 1
            self.stamps.append(now)
            while self.stamps and self.stamps[0] < now - 2:
                self.stamps.popleft()
            self.fps = rate(self.stamps)
            self.lock.notify_all()

    def current(self):
        return (
            self.running
            and self.frame is not None
            and (self.demo or time.monotonic() - self.last < 3)
        )

    def analyze(self):
        detector = None
        seq = -1
        next_at = 0
        last_motion = 0
        gray = None
        last_gen = -1
        while not self.exiting.is_set():
            with self.lock:
                self.lock.wait_for(
                    lambda seq=seq: (
                        self.exiting.is_set()
                        or (
                            self.current()
                            and self.db.settings["pace"] != "view"
                            and self.sequence != seq
                        )
                    )
                )
                if self.exiting.is_set():
                    return
                if last_gen == self.generation and time.monotonic() < next_at:
                    self.lock.wait(timeout=min(next_at - time.monotonic(), 0.5))
                    continue
                gen, frame, seq, cfg = (
                    self.generation,
                    self.frame,
                    self.sequence,
                    self.db.settings,
                )
                if gen != last_gen:
                    gray = None
                    last_gen = gen
            try:
                from . import vision

                if detector is None:
                    detector = vision.Detector()
                started = time.monotonic()
                img = vision.decode(frame)
                cv = vision.cv2
                latest = cv.cvtColor(
                    cv.resize(img, (64, 36), interpolation=cv.INTER_AREA),
                    cv.COLOR_BGR2GRAY,
                )
                if gray is None or (cv.absdiff(gray, latest) > 18).mean() > 0.015:
                    last_motion = started
                gray = latest
                objects, ms = detector.detect(img, cfg["threshold"], cfg["kinds"])
                now = time.time()
                with self.lock:
                    if self.generation != gen or not self.current():
                        continue
                    self.vision_error = False
                    self.inferences.append(time.monotonic())
                    self.infer_ms = ms
                    events = self.tracker.update(objects, now)
                    next_at = started + sample_interval(
                        cfg["pace"],
                        objects or started - last_motion < 8,
                        self.metrics.data.get("temp", 0),
                    )
                    need_shot = cfg["shots"] and (
                        events or not self.previous or now - self.previous[0] >= 1.5 or self.pending
                    )
                if need_shot:
                    jpg = vision.thumbnail(img)
                    with self.lock:
                        if gen == self.generation and self.current():
                            self.remember(now, jpg, events)
            except Exception:
                logging.exception("Analysis unavailable")
                with self.lock:
                    if gen == self.generation:
                        self.vision_error = True
                self.exiting.wait(3)
            finally:
                # The wait above can last overnight after the shutter closes.
                frame = img = objects = jpg = None
                if self.generation != gen:
                    gray = None

    def remember(self, now, jpg, events):
        if self.metrics.data.get("disk"):
            used, total = self.metrics.data["disk"]
            if total - used < 512 * 1024 * 1024:
                self.clear_buffer()
                return
        if events and self.previous and now - self.previous[0] < 5:
            self.db.attach(self.previous[1], [(e, -1) for e in events])
        ready = [(e, 1) for e, when in self.pending if when <= now]
        self.db.attach(jpg, ready + [(e, 0) for e in events])
        self.pending = [(e, t) for e, t in self.pending if t > now] + [
            (e, now + 1.5) for e in events
        ]
        if not self.previous or now - self.previous[0] >= 1.5:
            self.previous = now, jpg

    def configure(self, patch):
        with self.lock:
            old = self.db.settings
            self.db.configure(patch)
            new = self.db.settings
            if any(new[key] != old[key] for key in ("loop", "loopMinutes", "loopGiB")):
                self.recorder.cut()
            self.generation += 1
            if old["zones"] != new["zones"]:
                for t in self.tracker.tracks.values():
                    t.zones.clear()
            self.clear_buffer()
            if (
                old["pace"] != new["pace"]
                or old["kinds"] != new["kinds"]
                or old["threshold"] != new["threshold"]
            ):
                self.inferences.clear()
                self.infer_ms = 0
                self.vision_error = False
                if new["pace"] == "view" or self.demo:
                    self.tracker.reset()
                    if self.running and self.demo:
                        self.demo_track()
            self.lock.notify_all()
            shut = self.running and quiet_now(new["quiet"], time.time())
        if shut:
            self.power(False, 0)

    def tick(self):
        now = time.time()
        with self.lock:
            shut = self.running and (
                (self.deadline and time.monotonic() >= self.deadline)
                or quiet_now(self.db.settings["quiet"], now)
            )
            if self.demo and self.running and not shut and self.db.settings["loop"]:
                self.recorder.submit(self.demo_frame, time.monotonic(), self.db.settings)
            if self.demo and self.running and self.tracker.tracks:
                t = next(iter(self.tracker.tracks.values()))
                self.tracker.update([(t.kind, t.box, t.score, t.features)], now)
        if shut:
            self.power(False, 0)

    def monitor(self):
        prune = 0
        while not self.exiting.is_set():
            try:
                self.tick()
                if not self.demo:
                    self.metrics.sample(self.recorder.pid)
                if time.monotonic() > prune:
                    with self.lock:
                        self.db.prune(time.time())
                    prune = time.monotonic() + 300
            except Exception:
                logging.exception("Monitor error")
            self.exiting.wait(1)

    def run(self):
        for task in [self.monitor] if self.demo else [self.monitor, self.analyze]:
            thread = threading.Thread(target=task, daemon=True)
            self.threads.append(thread)
            thread.start()

    def shutdown(self):
        # Do not exit mid-inference or send SIGTERM to a child finalizing an MP4.
        self.exiting.set()
        try:
            self.power(False, 0)
        finally:
            self.recorder.drain(6)
            for thread in self.threads:
                thread.join(timeout=1.5)

    def state(self):
        now = time.time()
        current = self.current()
        status = (
            "online"
            if current
            else ("error" if self.error else "starting")
            if self.running
            else "off"
        )
        if not self.running and self.capture_thread and self.capture_thread.is_alive():
            status = "closing"
        day = time.strftime("%Y-%m-%d")
        if not self.running and getattr(self, "_day_key", None) != (day, self.db.revision):
            self._day_key = (day, self.db.revision)
            self._counts = self.db.counts(day)
        stats = (
            self.metrics.data
            if not self.demo
            else dict(
                cpu=32.6,
                render=24.5,
                memory=[1472 * MIB, 4 * GIB],
                rss=91 * MIB,
                disk=[12 * GIB, 32 * GIB],
                temp=51.2,
                uptime=3 * 86400,
                load=1.15,
                cores=4,
            )
        )
        return dict(
            now=now,
            version=__version__,
            stream=self.stream_id,
            demo=self.demo,
            settings=self.db.settings,
            recording=self.recorder.status(),
            status=status,
            quiet=quiet_now(self.db.settings["quiet"], now),
            error=self.error,
            visionError=self.vision_error,
            fps=self.fps if current else 0,
            infer=rate(self.inferences) if current else 0,
            ms=self.infer_ms if current else 0,
            tracks=self.tracker.public(now) if current else [],
            series=[p for p in self.tracker.series if now - p[0] <= 90],
            remaining=max(0, round(self.deadline - time.monotonic())) if self.deadline else None,
            profiles=[{k: v for k, v in p.items() if k != "features"} for p in self.db.profiles],
            metrics=stats,
            viewers=self.viewers,
            revision=self.db.revision,
            day=day,
            today=self._counts if not self.running else {},
            offset=int(time.localtime().tm_gmtoff / 60),
            events=self.db.query(limit=12),
        )


def rate(stamps):
    if len(stamps) < 2 or time.monotonic() - stamps[-1] > 4:
        return 0
    return round((len(stamps) - 1) / max(stamps[-1] - stamps[0], 0.001), 1)
