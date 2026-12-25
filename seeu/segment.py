"""One encoder process per MP4. Bound driver resources and isolate encoder failures."""

import socket
import struct
import subprocess
import sys

HEADER = struct.Struct("!Id")  # JPEG size and presentation time in seconds


class Segment:
    def __init__(self, path, software):
        # Affected Rockchip plugins retain DMA handles even after a pipeline reaches NULL.
        # Pass a single private socket, never the camera, HTTP listener or journal descriptors.
        self.channel, child = socket.socketpair()
        self.channel.settimeout(3)
        try:
            with child:
                self.process = subprocess.Popen(
                    [
                        sys.executable,
                        "-B",
                        "-m",
                        "seeu.segment",
                        str(child.fileno()),
                        str(path),
                        "cpu" if software else "auto",
                    ],
                    pass_fds=(child.fileno(),),
                    stdin=subprocess.DEVNULL,
                )
            self.pid = self.process.pid
            ready = self.channel.recv(1)
            if ready == b"-":
                raise ImportError("Missing recording plugin")
            if ready not in (b"H", b"S"):
                raise RuntimeError("Encoder failed to start")
            self.hardware = ready == b"H"
            self.fps = 15 if self.hardware else 5
            self.channel.settimeout(1)
        except Exception:
            self.abort()
            raise

    def push(self, jpeg, elapsed):
        try:
            self.channel.sendall(HEADER.pack(len(jpeg), elapsed))
            self.channel.sendall(jpeg)
        except OSError as exc:
            raise RuntimeError("Recording process stopped responding") from exc

    def finish(self):
        try:
            self.channel.shutdown(socket.SHUT_WR)
            if self.process.wait(timeout=4) != 0:
                raise RuntimeError("Recording process failed")
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError("Recording process failed to finish") from exc
        finally:
            self.abort()

    def abort(self):
        self.channel.close()
        if hasattr(self, "process") and self.process.poll() is None:
            self.process.kill()
            self.process.wait(timeout=1)


def encode(channel, path, software):
    try:
        from .encoder import Encoder

        encoder = Encoder(path, software)
    except ImportError:
        channel.sendall(b"-")
        return
    try:
        channel.sendall(b"H" if encoder.hardware else b"S")
        with channel.makefile("rb") as frames:
            while packet := frames.read(HEADER.size):
                length, elapsed = HEADER.unpack(packet)
                jpeg = frames.read(length)
                if len(jpeg) != length:
                    raise RuntimeError("Incomplete JPEG")
                encoder.push(jpeg, elapsed)
        encoder.finish()
    finally:
        encoder.abort()


if __name__ == "__main__":
    with socket.socket(fileno=int(sys.argv[1])) as channel:
        encode(channel, sys.argv[2], sys.argv[3] == "cpu")
