"""Exercise the actual pipeline on Linux without touching a video device."""

import http.client
import json
import tempfile
import threading
import time
from pathlib import Path

from seeu.access import pair_code
from seeu.camera import capture
from seeu.hub import Hub
from seeu.server import ROOT, Server


def fixture(stop, publish):
    image = Path(__file__).resolve().parents[1] / "seeu" / "sample.jpg"
    source = f'filesrc location="{image}" ! jpegparse ! jpegdec ! imagefreeze is-live=true ! videoscale ! video/x-raw,width=1920,height=1080,framerate=15/1 ! jpegenc quality=82'
    capture(stop, publish, source)


def verify(root):
    hub = Hub(root, source=fixture)
    hub.configure(
        {
            "shots": True,
            "pace": "fast",
            "zones": [dict(name="测试区域", kind="cat", rect=[0.2, 0.4, 0.8, 0.98], dwell=5)],
        }
    )
    server = Server(("127.0.0.1", 0), hub)
    hub.run()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    headers = {"X-SeeU": "1", "Content-Type": "application/json"}

    def call(path, data=None, expected=200):
        c = http.client.HTTPConnection(*server.server_address, timeout=6)
        c.request(
            "POST" if data is not None else "GET",
            ROOT + path,
            json.dumps(data) if data is not None else None,
            headers,
        )
        response = c.getresponse()
        if response.getheader("Set-Cookie"):
            headers["Cookie"] = response.getheader("Set-Cookie").split(";")[0]
        assert response.status == expected, (path, response.status)
        if path == "live":
            return response
        payload = response.read()
        c.close()
        return payload if payload[:2] == b"\xff\xd8" else json.loads(payload)

    try:
        call("state", expected=401)
        with hub.lock:
            code = pair_code(hub.db)
        call("pair", {"code": code})
        assert call("state")["status"] == "off"
        call("power", {"on": True, "minutes": 15})
        limit = time.monotonic() + 45
        live = None
        key = None
        while time.monotonic() < limit:
            state = call("state")
            if state["status"] == "error" or state["visionError"]:
                raise RuntimeError("Failed to analyze synthetic source")
            if state["status"] == "online" and live is None:
                live = call("live")
                assert b"image/jpeg" in live.read(256)
                assert call("snapshot.jpg").startswith(b"\xff\xd8")
                live.close()
            if state["tracks"] and not key:
                t = state["tracks"][0]
                assert t["kind"] == "cat"
                key = t["key"]
                call("tracks/name", dict(key=key, name="样例"))
            if any(e["action"] == "zone_stay" and len(e["frames"]) == 3 for e in state["events"]):
                assert all(e["label"] == "样例" for e in state["events"])
                for e in state["events"]:
                    for i in e["frames"]:
                        assert call(f"frame.jpg?id={e['id']}&offset={i}").startswith(b"\xff\xd8")
                print(
                    "camera FPS",
                    state["fps"],
                    "detection FPS",
                    state["infer"],
                    "forward ms",
                    state["ms"],
                    "RSS",
                    state["metrics"].get("rss"),
                    "events",
                    [(e["action"], e["frames"]) for e in state["events"]],
                )
                break
            threading.Event().wait(0.25)
        else:
            raise RuntimeError("No complete zone event")
        call("power", {"on": False})
        assert not hub.capture_thread.is_alive()
        call("snapshot.jpg", expected=404)
        call("live", expected=503)
        assert call("state")["tracks"] == []
        call("events/clear", {"confirm": True})
        assert not call("events")["items"] and not hub.pending and not hub.previous
        assert not hub.db.db.execute("SELECT 1 FROM photos").fetchone()
        print(
            "PASS · pairing, UVC-free GStreamer, MJPEG, NanoDet, zone, rename, images, shutter, erase"
        )
    finally:
        hub.power(False, 0)
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        verify(Path(directory))
