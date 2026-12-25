"""Use one selected V4L2 stream, independent of viewer count. Imported only on start."""

import time

import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402


def capture(stop, publish, source=None, *, camera=None, mode=None):
    Gst.init(None)
    if camera is not None:
        camera.check()
        source = "v4l2src name=webcam do-timestamp=true ! " + mode.pipeline()
    pipeline = Gst.parse_launch(source + " ! appsink name=sink max-buffers=1 drop=true sync=false")
    sink = pipeline.get_by_name("sink")
    try:
        if camera is not None:
            webcam = pipeline.get_by_name("webcam")
            webcam.set_property("device", camera.node)
            # READY opens the node without streaming. Check the actual file
            # descriptor in case another camera took its number during setup.
            if pipeline.set_state(Gst.State.READY) == Gst.StateChangeReturn.FAILURE:
                raise RuntimeError("Cannot open camera")
            camera.check(webcam.get_property("device-fd"))
        if stop.is_set():
            return
        if pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            raise RuntimeError("Cannot open source")
        last = time.monotonic()
        while not stop.is_set():
            sample = sink.emit("try-pull-sample", 200 * Gst.MSECOND)
            if sample is None:
                if time.monotonic() - last > 4 or sink.get_property("eos"):
                    raise RuntimeError("No fresh frame")
                continue
            buf = sample.get_buffer()
            publish(buf.extract_dup(0, buf.get_size()))
            last = time.monotonic()
    finally:
        pipeline.set_state(Gst.State.NULL)
