"""Switch synthetic MJPEG and raw inputs while recording. No physical camera access."""

import argparse
import tempfile
import time
from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import cv2

from seeu.camera import capture
from seeu.devices import DEMO, Catalog, Mode
from seeu.hub import Hub


class Fixtures:
    first = replace(DEMO.cameras[0], modes=(Mode("MJPG", 1280, 720, Fraction(15)),))
    second = replace(DEMO.cameras[1], modes=(Mode("YUYV", 640, 480, Fraction(15)),))

    def scan(self, refresh=False):
        return Catalog((self.first, self.second))


def verify(root, software):
    inputs = Fixtures()

    def fixture(stop, publish):
        camera, mode = inputs.scan().resolve(hub.choice["id"])
        source = (
            "videotestsrc is-live=true pattern=black ! "
            "video/x-raw,format=I420,width=1280,height=720,framerate=15/1 ! jpegenc"
            if camera == inputs.first
            else "videotestsrc is-live=true pattern=white"
        )
        capture(stop, publish, source + " ! " + mode.pipeline())

    hub = Hub(root, source=fixture, devices=inputs)
    hub.recorder.software = software
    hub.configure({"pace": "view", "loop": True, "loopGiB": 1})
    hub.run()
    try:
        hub.select_camera(inputs.first.key, "auto", hub.stream_id)
        assert not hub.running
        hub.power(True, 15)
        deadline = hub.deadline
        for camera in (inputs.first, inputs.second):
            if camera == inputs.second:
                hub.select_camera(camera.key, "auto", hub.stream_id)
            with hub.lock:
                assert hub.lock.wait_for(lambda: hub.current() or hub.error, timeout=10)
                assert hub.current() and hub.deadline == deadline
                assert hub.active_mode == camera.modes[0].public()
                seq = hub.sequence
                assert hub.lock.wait_for(lambda seq=seq: hub.sequence >= seq + 45, timeout=15)
                assert not hub.recorder.error and hub.recorder.active
                print(camera.modes[0].key, hub.recorder.active["engine"], hub.fps, flush=True)
        hub.power(False, 0)
        assert hub.recorder.drain(10)
        assert not hub.recorder.error and not hub.frame
        assert not list((root / "recordings").glob("*.part"))
        items = hub.recorder.archive.page()["items"]
        assert len(items) == 2
        for index, item in enumerate(reversed(items)):
            with hub.recorder.archive.open(item["id"]) as file:
                movie = cv2.VideoCapture(f"/proc/self/fd/{file.fileno()}", cv2.CAP_FFMPEG)
                try:
                    count = 0
                    while True:
                        ok, frame = movie.read()
                        if not ok:
                            break
                        height, width, _ = frame.shape
                        sample = frame[height // 4 : 3 * height // 4, width // 4 : 3 * width // 4]
                        # Every frame must belong to this input, including the edges of the cut.
                        assert sample.mean() < 30 if index == 0 else sample.mean() > 220
                        if index == 1 and width == 960:
                            assert frame[:, :40].mean() < 30  # 4:3 letterboxed inside 16:9
                        count += 1
                    assert count >= 3
                    print("Decoded", count, "frames", width, height, round(item["seconds"], 2), "s")
                finally:
                    movie.release()
        assert time.monotonic() < deadline
        print("PASS · two sources, MJPEG/raw conversion, retained deadline, isolated MP4 segments")
    finally:
        hub.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--software", action="store_true")
    with tempfile.TemporaryDirectory() as directory:
        verify(Path(directory), parser.parse_args().software)
