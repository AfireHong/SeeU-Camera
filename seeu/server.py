"""Small same-origin HTTP API. Static assets are explicitly allow-listed."""

import json
import logging
import mimetypes
import os
import re
import socket
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from .access import EXPIRY, Access, pair_code
from .store import KINDS, MAX_EVENTS

WEB = Path(__file__).parent / "web"
ROOT = "/api/seeu/"
COOKIE = "seeu_session"
ASSETS = (
    "index.html",
    "licenses.html",
    "app.js",
    "cameras.js",
    "recordings.js",
    "recordings.css",
    "style.css",
    "invar.css",
    "invar-icons.js",
    "invar.js",
    "theme.js",
    "InterVariable.woff2",
    "notices.txt",
    "icon.svg",
    "icons.js",
    "player.js",
    "manifest.webmanifest",
)
LICENSE_FILES = {
    "license.txt": WEB.parents[1] / "LICENSE",
    "model-license.txt": WEB.parent / "models" / "LICENSE",
}


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 24

    def __init__(self, address, hub):
        self.hub = hub
        self.access = Access(hub.db)
        self.slots = threading.BoundedSemaphore(32)
        super().__init__(address, Handler)

    def process_request(self, request, client_address):
        if not self.slots.acquire(False):
            self.shutdown_request(request)
            return
        request.settimeout(8)
        super().process_request(request, client_address)

    def process_request_thread(self, *args):
        try:
            super().process_request_thread(*args)
        finally:
            self.slots.release()


class Handler(BaseHTTPRequestHandler):
    server_version = "SeeU"
    sys_version = ""

    def log_message(self, *args):
        pass

    def send(self, body, code=200, mime=None, cookie=None):
        if mime is None:
            mime = "application/json; charset=utf-8"
            body = json.dumps(
                body, ensure_ascii=False, separators=(",", ":"), allow_nan=False
            ).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        policy = "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; form-action 'self'"
        if not self.server.hub.demo:
            policy += "; frame-ancestors 'none'"
        self.send_header("Content-Security-Policy", policy)
        if cookie is not None:
            self.send_header(
                "Set-Cookie",
                f"{COOKIE}={cookie}; Path={ROOT}; Max-Age={EXPIRY if cookie else 0}; HttpOnly; SameSite=Strict",
            )
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self):
        self.handle_api(False)

    def do_HEAD(self):
        if urlsplit(self.path).path != ROOT + "recordings/file":
            return self.send({}, 405)
        self.handle_api(False)

    def do_POST(self):
        self.handle_api(True)

    def handle_api(self, post):
        try:
            self.route(post)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            return
        except (TypeError, ValueError, KeyError, OverflowError, AttributeError) as exc:
            message = str(exc)
            self.send(
                {
                    "error": message
                    if isinstance(exc, ValueError) and not message.isascii()
                    else "请求参数有误"
                },
                400,
            )
        except Exception:
            logging.exception("Request failed")
            self.send({"error": "操作失败，请稍后重试"}, 500)

    def route(self, post):
        url = urlsplit(self.path)
        asset = url.path[1:] or "index.html"
        if not post and (asset in ASSETS or asset in LICENSE_FILES):
            file = LICENSE_FILES.get(asset, WEB / asset)
            mime = mimetypes.guess_type(asset)[0] or "application/octet-stream"
            if mime == "text/plain":
                mime += "; charset=utf-8"
            return self.send(file.read_bytes(), mime=mime)
        if not url.path.startswith(ROOT):
            return self.send({}, 404)
        path = url.path[len(ROOT) :]
        hub = self.server.hub
        access = self.server.access
        query = dict(parse_qsl(url.query))
        token = SimpleCookie(self.headers.get("Cookie", "")).get(COOKIE)
        self.token = token.value if token else ""
        body = {}
        if post:
            origin = self.headers.get("Origin")
            if (
                self.headers.get("X-SeeU") != "1"
                or self.headers.get_content_type() != "application/json"
                or (
                    not hub.demo
                    and origin
                    and origin != "http://" + self.headers.get("Host", "")
                    and origin != "https://" + self.headers.get("Host", "")
                )
            ):
                return self.send({}, 403)
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 16384:
                return self.send({}, 413)
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError()
        with hub.lock:
            if not hub.demo and post and path == "pair":
                session = access.exchange(body["code"])
                result = {"ok": True}
            elif (
                path == "summary"
                and not post
                and access.can_read(self.headers.get("Authorization", ""))
            ):
                session = None
                state = hub.state()
                result = dict(
                    status=state["status"],
                    **{k: sum(t["kind"] == k for t in state["tracks"]) for k in KINDS},
                    zones=sorted({z for t in state["tracks"] for z in t["zones"]}),
                )
            elif not hub.demo and not access.valid(self.token):
                return self.send({"error": "需要配对"}, 401)
            else:
                session = None
                if path == "recordings" or path.startswith("recordings/"):
                    result = None
                elif not post and path in ("live", "cameras"):
                    result = None
                elif not post:
                    result = self.read(hub, path, query)
                elif path in ("power", "settings", "cameras/select"):
                    result = None
                else:
                    result = self.write(hub, access, path, body)
                    if path == "logout":
                        session = ""
        if post and path == "power":
            hub.power(body["on"], body.get("minutes", 0), body.get("stream"))
            result = {"ok": True}
        elif post and path == "settings":
            hub.configure(body)
            result = {"ok": True}
        elif not post and path == "cameras":
            result = hub.cameras(refresh=query.get("refresh") == "1")
        elif post and path == "cameras/select":
            hub.select_camera(body["id"], body["mode"], body["stream"])
            result = {"ok": True}
        elif not post and path == "live":
            return self.live(hub)
        elif path == "recordings" or path.startswith("recordings/"):
            # Never hold the capture lock for filesystem operations or slow clients.
            archive = hub.recorder.archive
            if not post and path == "recordings":
                result = archive.page(
                    query.get("day", ""), query.get("before", ""), query.get("hour", "")
                )
            elif not post and path == "recordings/at":
                result = {"clip": archive.at(float(query["t"]))}
            elif not post and path == "recordings/file":
                return self.clip(hub, query["id"], query.get("download") == "1")
            elif post and path in ("recordings/delete", "recordings/clear"):
                if body.get("confirm") is not True:
                    raise ValueError()
                if path == "recordings/clear":
                    archive.clear()
                else:
                    archive.delete(body["id"])
                result = {"ok": True}
        if result is None:
            self.send({"error": "内容不可用"}, 404)
        elif isinstance(result, bytes):
            self.send(result, mime="image/jpeg")
        else:
            self.send(result, cookie=session)

    def read(self, hub, path, q):
        db = hub.db
        if path == "state":
            lan = None
            if not hub.demo and self.server.server_address[0] == "0.0.0.0":
                host = self.connection.getsockname()[0]
                if host.startswith("127."):
                    host = socket.gethostname().split(".")[0].lower() + ".local"
                lan = f"http://{host}:{self.server.server_port}"
            return dict(**hub.state(), integration=bool(db.get("read_only")), lan=lan)
        if path == "snapshot.jpg":
            return hub.frame if hub.current() else None
        if path == "frame.jpg":
            return db.photo(int(q["id"]), int(q.get("offset", "0")))
        if path == "events":
            params = dict(
                day=q.get("day", ""),
                kind=q.get("kind", ""),
                search=q.get("search", "")[:32],
                before=int(q.get("before", 0)),
                hour=int(q["hour"]) if q.get("hour") else None,
            )
            limit = MAX_EVENTS if q.get("export") else 60
            rows = db.query(**params, limit=limit + 1)
            return dict(
                items=rows[:limit],
                more=len(rows) > limit,
                highlights=db.highlights(params["day"]) if params["day"] else [],
                hours=db.hours(params["day"]) if params["day"] else [],
            )

    def write(self, hub, access, path, b):
        db = hub.db
        if path == "tracks/name":
            hub.tracker.rename(b["key"], b["name"])
        elif path == "tracks/detach":
            hub.tracker.detach(b["key"])
        elif path == "profiles/forget":
            hub.tracker.forget(int(b["id"]))
        elif path == "events/clear":
            if b["confirm"] is not True:
                raise ValueError()
            db.clear()
            hub.generation += 1
            hub.tracker.series.clear()
            hub.clear_buffer()
        elif path == "events/star":
            if type(b["star"]) is not bool:
                raise ValueError()
            db.change(int(b["id"]), b["star"])
        elif path == "events/delete":
            ident = int(b["id"])
            db.change(ident)
            hub.pending = [p for p in hub.pending if p[0] != ident]
        elif not hub.demo and path == "access/code":
            return {"code": pair_code(db)}
        elif not hub.demo and path == "integration":
            if type(b["active"]) is not bool:
                raise ValueError()
            return {"token": access.integration_key(b["active"])}
        elif not hub.demo and path in ("logout", "access/revoke"):
            access.logout(self.token, path != "logout")
        else:
            return None
        return {"ok": True}

    def clip(self, hub, key, download):
        file = hub.recorder.archive.open(key)
        if file is None:
            return self.send({"error": "找不到这段录像"}, 404)
        with file:
            total = os.fstat(file.fileno()).st_size
            requested = self.headers.get("Range")
            start, end = 0, total - 1
            if requested is not None:
                match = re.fullmatch(r"bytes=([0-9]{0,19})-([0-9]{0,19})", requested.strip(), re.I)
                if match and match[1]:
                    start = int(match[1])
                    if match[2]:
                        end = min(end, int(match[2]))
                elif match and match[2]:
                    start = max(0, total - int(match[2]))
                else:
                    start = total
                if start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{total}")
                    self.send_header("Content-Length", "0")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    return
            remaining = end - start + 1
            self.send_response(206 if requested is not None else 200)
            if requested is not None:
                self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(remaining))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            if download:
                self.send_header("Content-Disposition", f'attachment; filename="SeeU-{key}.mp4"')
            self.end_headers()
            if self.command == "HEAD":
                return
            file.seek(start)
            checked = time.monotonic()
            while remaining > 0:
                if not hub.demo and time.monotonic() - checked >= 2:
                    with hub.lock:
                        if not self.server.access.valid(self.token):
                            return
                    checked = time.monotonic()
                chunk = file.read(min(65536, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def live(self, hub):
        with hub.lock:
            if not hub.current() or hub.demo or hub.viewers >= 6:
                return self.send({}, 503)
            hub.viewers += 1
            stop = hub.stop
        try:
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=seeu")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            seq = -1
            checked = 0
            while not stop.is_set():
                with hub.lock:
                    if (
                        not hub.lock.wait_for(
                            lambda seq=seq: seq != hub.sequence or stop.is_set(), 3
                        )
                        or stop.is_set()
                        or not hub.current()
                    ):
                        return
                    if time.monotonic() - checked > 2:
                        if not self.server.access.valid(self.token):
                            return
                        checked = time.monotonic()
                    seq, frame = hub.sequence, hub.frame
                if not stop.is_set():
                    self.wfile.write(
                        f"--seeu\r\nContent-Type: image/jpeg\r\nContent-Length: {len(frame)}\r\n\r\n".encode()
                    )
                    self.wfile.write(frame)
                    self.wfile.write(b"\r\n")
        except OSError:
            return
        finally:
            with hub.lock:
                hub.viewers -= 1
