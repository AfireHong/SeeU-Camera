"""Use one UVC stream, independent of the viewer count. Imported only on start."""

import time

import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402

SOURCE = "v4l2src device=/dev/video0 do-timestamp=true ! image/jpeg,width=1920,height=1080,framerate=30/1"


def capture(stop, publish, source=SOURCE):
    Gst.init(None)
    pipeline = Gst.parse_launch(source + " ! appsink name=sink max-buffers=1 drop=true sync=false")
    sink = pipeline.get_by_name("sink")
    try:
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
