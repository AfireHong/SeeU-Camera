"""Metadata-only V4L2 discovery. No capture, driver installation or shell commands."""

import hashlib
import os
import re
import stat
import subprocess
import threading
import time
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

# V4L2 fourcc -> GStreamer raw format. Prefer native JPEG to avoid re-encoding.
RAW = {
    "YUYV": "YUY2",
    "UYVY": "UYVY",
    "NV12": "NV12",
    "NV21": "NV21",
    "YU12": "I420",
    "YV12": "YV12",
    "RGB3": "RGB",
    "BGR3": "BGR",
    "GREY": "GRAY8",
}
JPEG = ("MJPG", "JPEG")
VIDEO = re.compile(r"/dev/video[0-9]+\Z")


@dataclass(frozen=True)
class Mode:
    format: str
    width: int
    height: int
    fps: Fraction

    @property
    def key(self):
        return f"{self.format}-{self.width}x{self.height}-{self.fps}"

    def public(self):
        return dict(
            id=self.key,
            format=self.format,
            width=self.width,
            height=self.height,
            fps=round(float(self.fps), 3),
        )

    def priority(self):
        # Native 1080p30 if available. Keep CPU and USB load modest for raw frames.
        area = self.width * self.height
        preferred = self.format in JPEG
        return (
            preferred,
            self.fps >= 15,
            preferred or area <= 1280 * 720,
            area,
            min(self.fps, 30),
            -self.fps,
        )

    def pipeline(self):
        caps = f"width={self.width},height={self.height}"
        if self.fps:
            caps += f",framerate={self.fps.numerator}/{self.fps.denominator}"
        if self.format in JPEG:
            return f"image/jpeg,{caps}"
        return (
            f"video/x-raw,format={RAW[self.format]},{caps} ! "
            "videoconvert ! video/x-raw,format=I420 ! jpegenc quality=85"
        )


def frame_rate(text):
    value = Fraction(text)
    # v4l2-ctl reports a rounded decimal, but the caps need the exact fraction.
    for rate in (24000, 30000, 60000):
        if abs(value - Fraction(rate, 1001)) < Fraction(1, 2000):
            return Fraction(rate, 1001)
    return value.limit_denominator(1001)


def frame_sizes(line):
    if match := re.fullmatch(r"Size: Discrete (\d+)x(\d+)", line):
        return [(int(match[1]), int(match[2]))]
    match = re.fullmatch(
        r"Size: (?:Stepwise|Continuous) (\d+)x(\d+) - (\d+)x(\d+)(?: with step (\d+)/(\d+))?",
        line,
    )
    if not match:
        return []
    # A continuous range can describe millions of sizes. Offer common modes
    # only if they are in bounds and aligned to the driver's grid.
    left, top, right, bottom, dx, dy = (int(v or 1) for v in match.groups())
    if not dx or not dy:
        return []
    candidates = [
        (1920, 1080),
        (1280, 720),
        (960, 540),
        (800, 600),
        (640, 480),
        (640, 360),
        (320, 240),
    ]
    return [
        (w, h)
        for w, h in candidates + [(right, bottom)]
        if left <= w <= right
        and top <= h <= bottom
        and (w - left) % dx == 0
        and (h - top) % dy == 0
    ]


def modes_from(info):
    modes = set()
    fmt, sizes, rates = "", [], set()

    def finish():
        if fmt not in JPEG and fmt not in RAW:
            return
        for w, h in sizes:
            if 0 < w <= 1920 and 0 < h <= 1080:
                # Some drivers have no discrete frame interval table. In that
                # case negotiate the rate with the driver instead of inventing it.
                for fps in rates or {Fraction(0)}:
                    modes.add(Mode(fmt, w, h, fps))

    for line in info.splitlines():
        if match := re.match(r"\s*\[\d+\]: '(.{4})'", line):
            finish()
            fmt, sizes, rates = match[1], [], set()
        elif line.strip().startswith("Size:"):
            finish()
            sizes, rates = frame_sizes(line.strip()), set()
        elif sizes and (match := re.search(r"\((\d+(?:\.\d+)?) fps\)", line)):
            rates.add(frame_rate(match[1]))
    finish()
    return tuple(sorted(modes, key=lambda m: (m.priority(), m.key), reverse=True))


def field(info, title):
    match = re.search(rf"^\s*{title}\s*:[ \t]*(.*)$", info, re.MULTILINE)
    return match[1].strip() if match else ""


def is_capture(info):
    # 'Capabilities' is the union for the physical device. Its metadata-only
    # node often advertises Video Capture too. Device Caps is per node.
    local = field(info, "Device Caps")
    flags = local or field(info, "Capabilities")
    if not re.fullmatch(r"0x[\da-fA-F]+", flags):
        return False
    caps = int(flags, 16)
    if not local and caps & 0x80000000:
        return False  # The per-node flags should be present. Fail closed.
    return bool(caps & 0x1001) and not (caps & 0xC000)


def read_attr(path):
    try:
        return path.read_text(errors="replace").strip()
    except OSError:
        return ""


def identity(entry, name, driver):
    # Bind to a physical interface and its stream index, never the transient
    # videoN. Including the port disambiguates webcams with cloned serials.
    interface = (entry / "device").resolve(strict=True)
    parent = interface.parent
    serial = read_attr(parent / "serial")
    parts = (
        str(interface),
        read_attr(entry / "index"),
        read_attr(parent / "idVendor"),
        read_attr(parent / "idProduct"),
        serial,
        driver,
        name,
    )
    key = hashlib.sha256("\0".join(parts).encode()).hexdigest()[:24]
    if serial:
        name = name.replace(serial, "")
    label = " ".join(name.split(":")[0].split())[:64] or "视频设备"
    return key, label


def stamp(stats):
    if not stat.S_ISCHR(stats.st_mode):
        raise ValueError("摄像头节点不可用")
    return stats.st_dev, stats.st_ino, stats.st_rdev


@dataclass(frozen=True)
class Camera:
    key: str
    name: str
    node: str
    driver: str
    version: str
    modes: tuple
    device_stamp: tuple = ()

    def public(self):
        return dict(
            id=self.key,
            name=self.name,
            node=self.node,
            driver=self.driver,
            version=self.version,
            modes=[m.public() for m in self.modes],
        )

    def mode(self, key):
        if not self.modes:
            raise ValueError("没有兼容的画面模式")
        if key == "auto":
            return self.modes[0]
        for mode in self.modes:
            if key == mode.key:
                return mode
        raise ValueError("画面模式已不可用，请重新选择")

    def check(self, fd=None):
        stats = os.lstat(self.node) if fd is None else os.fstat(fd)
        if stamp(stats) != self.device_stamp:
            raise ValueError("摄像头连接已变化，请重新选择")


@dataclass(frozen=True)
class Catalog:
    cameras: tuple
    notes: tuple = ()

    def resolve(self, key=None, mode="auto"):
        if key is None:
            available = [c for c in self.cameras if c.modes]
            if len(available) > 1:
                raise ValueError("发现多个摄像头，请先选择一个")
            if not available:
                raise ValueError(self.notes[0] if self.notes else "没有兼容的画面模式")
            camera = available[0]
        else:
            matches = [c for c in self.cameras if c.key == key]
            if len(matches) != 1:
                raise ValueError("所选摄像头未连接，请接回原接口或重新选择")
            camera = matches[0]
        return camera, camera.mode(mode)


DEMO = Catalog(
    (
        Camera(
            "demo-front",
            "客厅 · 模拟",
            "/dev/video0",
            "uvcvideo",
            "",
            (
                Mode("MJPG", 1920, 1080, Fraction(30)),
                Mode("MJPG", 1280, 720, Fraction(30)),
            ),
        ),
        Camera(
            "demo-back",
            "书房 · 模拟",
            "/dev/video2",
            "uvcvideo",
            "",
            (
                Mode("YUYV", 1280, 720, Fraction(15)),
                Mode("YUYV", 640, 360, Fraction(30)),
            ),
        ),
    )
)


def probe(node):
    if not VIDEO.fullmatch(node):
        raise ValueError("摄像头节点不可用")
    result = subprocess.run(
        ["v4l2-ctl", "-d", node, "--info", "--list-formats-ext"],
        env={**os.environ, "LC_ALL": "C"},
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=2,
        text=True,
        errors="replace",
    )
    if result.returncode and not field(result.stdout, "Capabilities"):
        raise ValueError(f"{node} 无法读取，请检查 video 组权限、驱动和占用情况")
    return result.stdout


def unbound_usb():
    for entry in Path("/sys/bus/usb/devices").glob("*:*"):
        if read_attr(entry / "bInterfaceClass") == "0e" and not (entry / "driver").exists():
            return True
    return False


class Devices:
    def __init__(self, demo=False):
        self.demo = demo
        self.lock = threading.Lock()
        self.cached = {}

    def scan(self, refresh=False):
        if self.demo:
            return DEMO
        with self.lock:
            return self._scan(refresh)

    def _scan(self, refresh):
        cameras, notes, cache = [], [], {}
        if unbound_usb():
            notes.append("检测到未绑定驱动的 USB 视频接口，请检查系统的 UVC 驱动")
        entries = Path("/sys/class/video4linux").glob("video*")
        for entry in sorted(entries):
            node = f"/dev/{entry.name}"
            if not VIDEO.fullmatch(node):
                continue
            try:
                before = stamp(os.lstat(node))
                token = (entry.stat().st_ino, node, before)
                prior = self.cached.get(token)
                if not refresh and prior and time.monotonic() - prior[0] < 30:
                    cache[token] = prior
                    camera = prior[1]
                else:
                    info = probe(node)
                    camera = None
                    if is_capture(info):
                        driver = field(info, "Driver name")
                        name = field(info, "Card type") or read_attr(entry / "name")
                        key, label = identity(entry, name, driver)
                        camera = Camera(
                            key,
                            label,
                            node,
                            driver,
                            field(info, "Driver version"),
                            modes_from(info),
                            before,
                        )
                    if token != (entry.stat().st_ino, node, stamp(os.lstat(node))):
                        raise ValueError("摄像头连接已变化，请刷新")
                    cache[token] = time.monotonic(), camera
                if camera:
                    cameras.append(camera)
            except FileNotFoundError as exc:
                if exc.filename == "v4l2-ctl":
                    notes.append("缺少 v4l2-ctl，请安装 v4l-utils")
                    break
                notes.append(f"{node} 已断开或尚未就绪")
            except ValueError as exc:
                notes.append(str(exc))
            except (OSError, subprocess.TimeoutExpired):
                notes.append(f"{node} 未响应，请检查连接和权限")
        self.cached = cache
        if not cameras and not notes:
            notes.append("未发现视频输入，请检查连接和系统摄像头驱动")
        return Catalog(tuple(cameras), tuple(notes))


if __name__ == "__main__":
    result = Devices().scan()
    for camera in result.cameras:
        print(
            camera.node,
            camera.name,
            camera.driver,
            camera.version,
            camera.modes[0].key if camera.modes else "无兼容模式",
        )
    for note in result.notes:
        print(note)
