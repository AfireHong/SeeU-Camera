"""Silent H.264 MP4 from the existing JPEG stream. Loaded only while recording."""

import os

import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402


class Encoder:
    def __init__(self, path, software=False):
        Gst.init(None)
        if not all(Gst.ElementFactory.find(e) for e in ("jpegparse", "h264parse", "mp4mux")):
            raise ImportError("Install the GStreamer JPEG, H.264 and MP4 plugins")
        self.hardware = (
            not software
            and os.access("/dev/mpp_service", os.R_OK | os.W_OK)
            and all(Gst.ElementFactory.find(e) for e in ("mppjpegdec", "mpph264enc"))
        )
        if self.hardware:
            self.fps = 15
            try:
                # Avoid passing DMA buffers directly between these two vendor elements.
                # Some builds leak a file descriptor per frame on the zero-copy path.
                self.start(
                    path,
                    "mppjpegdec format=NV12 ! videoconvert ! video/x-raw,format=I420 ! "
                    "mpph264enc rc-mode=vbr bps=1600000 bps-max=2400000 gop=30",
                )
                return
            except Exception:
                self.hardware = False
        if not Gst.ElementFactory.find("x264enc"):
            raise ImportError("Install the x264 GStreamer plugin")
        self.fps = 5
        self.start(
            path,
            "jpegdec ! videoscale add-borders=true ! videoconvert ! "
            "video/x-raw,format=I420,width=960,height=540,pixel-aspect-ratio=1/1 ! "
            "x264enc speed-preset=ultrafast tune=zerolatency threads=1 "
            "bitrate=900 key-int-max=10",
        )

    def start(self, path, codec):
        self.pipeline = Gst.parse_launch(
            "appsrc name=frames is-live=true format=time block=true max-buffers=4 "
            f"max-bytes=0 caps=image/jpeg,framerate={self.fps}/1 ! "
            f"jpegparse ! {codec} ! h264parse ! video/x-h264,stream-format=avc,alignment=au ! "
            "mp4mux ! filesink name=output sync=false"
        )
        self.src = self.pipeline.get_by_name("frames")
        self.pipeline.get_by_name("output").set_property("location", str(path))
        self.bus = self.pipeline.get_bus()
        self.pending = Gst.MessageType.ERROR | Gst.MessageType.EOS
        if self.pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            self.abort()
            raise RuntimeError("Cannot start MP4 pipeline")

    def push(self, jpeg, elapsed):
        message = self.bus.pop_filtered(self.pending)
        if message:
            raise RuntimeError("Recording pipeline stopped")
        buf = Gst.Buffer.new_wrapped(jpeg)
        buf.pts = buf.dts = round(elapsed * Gst.SECOND)
        buf.duration = Gst.SECOND // self.fps
        if self.src.emit("push-buffer", buf) != Gst.FlowReturn.OK:
            raise RuntimeError("Recording pipeline refused a frame")

    def finish(self):
        try:
            self.src.emit("end-of-stream")
            msg = self.bus.timed_pop_filtered(3 * Gst.SECOND, self.pending)
            if not msg or msg.type != Gst.MessageType.EOS:
                raise RuntimeError("MP4 was not finalized")
        finally:
            self.abort()

    def abort(self):
        self.pipeline.set_state(Gst.State.NULL)
