"""Exercise loop recording with a synthetic JPEG stream and no viewers or camera."""

import tempfile
import time
from pathlib import Path

import cv2

from seeu.hub import Hub
from seeu.recording import Archive


def fixture(stop, publish):
    # Encode once. Match the shape and cadence of MJPEG without opening a video device.
    sample = cv2.imread(str(Path(__file__).resolve().parents[1] / "seeu" / "sample.jpg"))
    ok, image = cv2.imencode(
        ".jpg", cv2.resize(sample, (1920, 1080)), [cv2.IMWRITE_JPEG_QUALITY, 82]
    )
    assert ok
    jpeg = image.tobytes()
    next_frame = time.monotonic()
    while not stop.is_set():
        publish(jpeg)
        next_frame += 1 / 15
        stop.wait(max(0, next_frame - time.monotonic()))


def verify(root):
    hub = Hub(root, source=fixture)
    hub.run()
    try:
        assert not hub.db.settings["loop"]
        hub.configure({"loop": True, "loopMinutes": 1, "loopGiB": 1})
        assert not hub.running and not hub.recorder.active
        hub.power(True, 0)
        deadline = time.monotonic() + 67
        while time.monotonic() < deadline:
            time.sleep(1)
            with hub.lock:
                state = hub.state()
            assert not state["visionError"] and state["viewers"] == 0
            assert not state["recording"]["error"], state["recording"]["error"]
            if (round(deadline - time.monotonic()) % 15) == 0:
                print(
                    "FPS", state["fps"], "detection", state["infer"], state["recording"], flush=True
                )
        assert state["tracks"] and state["tracks"][0]["kind"] == "cat"
        assert state["recording"]["current"] and state["recording"]["count"] == 1
        hub.power(False, 0)
        assert hub.recorder.drain() and not hub.recorder.status()["error"]
        folder = root / "recordings"
        assert not list(folder.glob("*.part"))
        archive = Archive(folder)
        tail, first = archive.page()["items"]
        assert 59 <= first["seconds"] <= 61 and 2 <= tail["seconds"] <= 12
        for item in (first, tail):
            with archive.open(item["id"]) as file:
                assert file.read(8)[4:] == b"ftyp"
                assert item["size"] > 1000
        assert archive.at(first["start"] + 15) == first
        print("PASS · offline recording, detection, rotation, shutdown, reload", first, tail)
    finally:
        hub.shutdown()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        verify(Path(directory))
