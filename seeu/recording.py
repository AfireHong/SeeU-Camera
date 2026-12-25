"""Bounded, silent loop recording. Only finalized segments are visible to viewers."""

import logging
import math
import os
import re
import secrets
import shutil
import stat
import threading
import time
from collections import deque
from datetime import date
from pathlib import Path

from .segment import Segment

GIB = 1024**3
RESERVE = GIB
HEADROOM = 4 * 1024**2
MAX_CLIPS = 10000
PAGE = 48
CLOSED = re.compile(r"seeu-([0-9]{13})-([0-9a-f]{8})-([0-9]{1,9})\.mp4")
PART = re.compile(r"seeu-[0-9]{13}-[0-9a-f]{8}\.part")
SAMPLE = Path(__file__).with_name("loop-sample.mp4")


class LowSpace(Exception):
    pass


class Archive:
    """Only manage files with our exact names inside the dedicated directory."""

    def __init__(self, directory):
        self.directory = directory
        self.lock = threading.RLock()
        self.clips = {}
        self.used = self.revision = self.duration_ms = 0
        self.snapshot = dict(count=0, bytes=0, seconds=0, revision=0)
        self.ready = False
        if directory is not None and directory.is_dir() and not directory.is_symlink():
            for path in sorted(directory.glob("seeu-*.mp4")):
                if not CLOSED.fullmatch(path.name):
                    continue
                try:
                    meta = path.lstat()
                except OSError:
                    continue  # Another process may be pruning while seeuctl starts.
                if stat.S_ISREG(meta.st_mode) and meta.st_size:
                    self._index(path, meta.st_size)

    def _index(self, path, size):
        key = path.stem[5:]
        start, _, ms = key.split("-")
        self.clips[key] = dict(id=key, start=int(start) / 1000, seconds=int(ms) / 1000, size=size)
        self.used += size
        self.duration_ms += int(ms)
        self._changed()

    def _changed(self):
        self.revision += 1
        # The live state poll must never wait for bulk deletes on slow storage.
        self.snapshot = dict(
            count=len(self.clips),
            bytes=self.used,
            seconds=self.duration_ms / 1000,
            revision=self.revision,
        )

    def page(self, day="", before="", hour=""):
        if day:
            day = date.fromisoformat(day).isoformat()
        if hour != "":
            hour = int(hour)
            if not 0 <= hour < 24:
                raise ValueError()
        with self.lock:
            rows = []
            for key in sorted(self.clips, reverse=True):
                if before and key >= before:
                    continue
                clip = self.clips[key]
                if day or hour != "":
                    local = time.localtime(clip["start"])
                    if (day and time.strftime("%Y-%m-%d", local) != day) or (
                        hour != "" and local.tm_hour != hour
                    ):
                        continue
                rows.append(clip)
                if len(rows) > PAGE:
                    break
            return dict(items=rows[:PAGE], more=len(rows) > PAGE, revision=self.revision)

    def at(self, stamp):
        if not math.isfinite(stamp):
            raise ValueError()
        with self.lock:
            for key in sorted(self.clips, reverse=True):
                clip = self.clips[key]
                if clip["start"] <= stamp < clip["start"] + clip["seconds"]:
                    return clip
        return None

    def _path(self, key):
        if self.directory.is_symlink():
            raise OSError("Invalid recording directory")
        return self.directory / f"seeu-{key}.mp4"

    def open(self, key):
        with self.lock:
            if key not in self.clips:
                return None
            path = self._path(key) if self.directory is not None else SAMPLE
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            except OSError:
                return None
            meta = os.fstat(fd)
            if not stat.S_ISREG(meta.st_mode) or meta.st_size != self.clips[key]["size"]:
                os.close(fd)
                return None
            return os.fdopen(fd, "rb")

    def delete(self, key):
        with self.lock:
            if not isinstance(key, str) or key not in self.clips:
                raise ValueError("录像已删除或已被覆盖")
            if self.directory is not None:
                self._path(key).unlink(missing_ok=True)
            self.used -= self.clips.pop(key)["size"]
            self.duration_ms -= int(key.rsplit("-", 1)[1])
            self._changed()

    def clear(self):
        with self.lock:
            for key in list(self.clips):
                self.delete(key)

    def prepare(self):
        # Never clean from the constructor: a second process may just be issuing a pairing code.
        if self.directory.is_symlink():
            raise OSError("Invalid recording directory")
        if not self.ready:
            self.directory.mkdir(mode=0o700, exist_ok=True)
            for path in self.directory.glob("seeu-*.part"):
                if PART.fullmatch(path.name) and path.is_file() and not path.is_symlink():
                    path.unlink(missing_ok=True)
            self.ready = True

    def ensure_space(self, limit, pending=0, margin=HEADROOM):
        """Pending bytes are already on disk. Preserve old footage if pruning cannot help."""
        with self.lock:
            free = shutil.disk_usage(self.directory).free
            if pending + margin > limit or free + self.used < RESERVE + margin:
                raise LowSpace
            oldest = None
            while (
                self.used + pending + margin > limit
                or free < RESERVE + margin
                or (len(self.clips) >= MAX_CLIPS)
            ):
                if not self.clips:
                    raise LowSpace
                if oldest is None:
                    oldest = iter(sorted(self.clips))
                self.delete(next(oldest))
                if free < RESERVE + margin:
                    free = shutil.disk_usage(self.directory).free

    def seal(self, partial, duration, limit):
        size = partial.stat().st_size
        if not size:
            raise OSError("Empty recording")
        path = partial.with_name(f"{partial.stem}-{duration}.mp4")
        with self.lock:
            self.ensure_space(limit, size, margin=0)
            partial.replace(path)
            self._index(path, size)

    def demo_clip(self, start):
        with self.lock:
            if len(self.clips) >= 6:
                self.delete(min(self.clips))
            path = Path(f"seeu-{round(start * 1000)}-{secrets.token_hex(4)}-8000.mp4")
            self._index(path, SAMPLE.stat().st_size)


class Recorder:
    """Keep a short, bounded queue of JPEGs across MP4 finalization and startup."""

    def __init__(self, directory, factory=Segment):
        self.archive = Archive(directory)
        self.factory = factory
        self.cv = threading.Condition()
        self.worker = None
        self.pid = None
        self.pending = deque(maxlen=24)
        self.epoch = 0
        self.software = False
        self.retry = 0
        self.error = ""
        self.active = None
        self.demo_start = None

    def status(self):
        return dict(**self.archive.snapshot, current=self.active, error=self.error)

    def submit(self, jpeg, now, cfg):
        if self.archive.directory is None:
            if self.demo_start is None:
                self.demo_start = time.time()
            if time.time() - self.demo_start >= 8:
                self.archive.demo_clip(self.demo_start)
                self.demo_start = time.time()
            self.active = dict(start=self.demo_start, size=0, engine="demo")
            return
        with self.cv:
            if now < self.retry:
                return
            self.pending.append(
                (jpeg, now, time.time(), cfg["loopMinutes"] * 60, cfg["loopGiB"] * GIB)
            )
            if self.worker is None:
                self.worker = threading.Thread(target=self._run, name="SeeU-record", daemon=True)
                self.worker.start()
            self.cv.notify()

    def cut(self):
        """Invalidate queued frames before privacy, reconnects or configuration changes."""
        with self.cv:
            self.epoch += 1
            self.pending.clear()
            self.error = ""
            self.retry = 0
            if self.archive.directory is None:
                self.active = self.demo_start = None
            self.cv.notify_all()

    def drain(self, timeout=5):
        with self.cv:
            return self.cv.wait_for(lambda: self.worker is None, timeout)

    def _run(self):
        # Only this thread interacts with the encoder. Never block capture on encoding or I/O.
        while True:
            with self.cv:
                if not self.pending:
                    self.worker = None
                    self.cv.notify_all()
                    return
                epoch = self.epoch
            try:
                self._segment(epoch)
            except Exception as exc:
                low = isinstance(exc, LowSpace)
                if not low and not self.error:
                    logging.exception("Loop recording suspended")
                with self.cv:
                    if epoch == self.epoch:
                        self.pending.clear()
                        if low:
                            self.error = "磁盘空间不足，录像已暂停"
                        elif isinstance(exc, ImportError):
                            self.error = "缺少录像组件，请检查 GStreamer"
                        else:
                            self.error = "录像失败，正在重试"
                        self.retry = time.monotonic() + (10 if low else 5)
            finally:
                self.active = None
                self.pid = None

    def _segment(self, epoch):
        with self.cv:
            if self.epoch != epoch:
                return
            first, start, wall, seconds, limit = self.pending.popleft()
        self.archive.prepare()
        self.archive.ensure_space(limit)
        name = f"seeu-{round(wall * 1000)}-{secrets.token_hex(4)}.part"
        partial = self.archive.directory / name
        encoder = None
        try:
            encoder = self.factory(partial, self.software)
            self.pid = getattr(encoder, "pid", None)
            interval = 1 / encoder.fps
            with self.cv:
                if self.epoch != epoch:
                    return
            encoder.push(first, 0)
            last = start
            next_frame = start + interval
            next_check = start + 1
            engine = "mpp" if encoder.hardware else "cpu"
            self.active = dict(start=wall, size=0, engine=engine)
            self.error = ""
            while True:
                with self.cv:
                    self.cv.wait_for(lambda: self.epoch != epoch or self.pending)
                    if epoch != self.epoch:
                        break
                    jpeg, stamp, *_ = self.pending[0]
                    if stamp >= start + seconds:
                        break  # Leave this frame queued for the next segment.
                    self.pending.popleft()
                if stamp + interval * 0.2 < next_frame:
                    continue
                encoder.push(jpeg, stamp - start)
                next_frame = max(stamp + interval / 2, next_frame + interval)
                last = stamp
                if stamp >= next_check:
                    size = partial.stat().st_size if partial.exists() else 0
                    self.archive.ensure_space(limit, size)
                    self.active = dict(start=wall, size=size, engine=engine)
                    next_check = stamp + 1
            encoder.finish()
            encoder = None
            self.archive.seal(partial, max(1, round((last - start + interval) * 1000)), limit)
        except RuntimeError:
            if encoder is not None and encoder.hardware:
                self.software = True
            raise
        finally:
            if encoder:
                encoder.abort()
            partial.unlink(missing_ok=True)
