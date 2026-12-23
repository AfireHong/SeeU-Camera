"""One-use pairing codes and revocable sessions. Store only token digests."""

import hashlib
import secrets
import time
from collections import deque

EXPIRY = 90 * 86400


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def pair_code(db, seconds=600):
    alphabet = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
    code = "".join(secrets.choice(alphabet) for _ in range(10))
    db.put("pair", dict(hash=digest(code), until=time.time() + seconds))
    return code[:5] + "-" + code[5:]


class Access:
    def __init__(self, db):
        self.db = db
        self.attempts = deque()

    def exchange(self, code):
        now = time.time()
        while self.attempts and self.attempts[0] < now - 60:
            self.attempts.popleft()
        if len(self.attempts) >= 15:
            raise ValueError("请稍等一分钟再试")
        self.attempts.append(now)
        record = self.db.get("pair")
        normalized = code.upper().replace("-", "").replace(" ", "")
        if (
            not record
            or record["until"] < now
            or not secrets.compare_digest(digest(normalized), record["hash"])
        ):
            raise ValueError("配对码无效或已过期")
        self.db.put("pair", None)
        token = secrets.token_urlsafe(32)
        sessions = {k: v for k, v in self.db.get("sessions", {}).items() if v > now}
        if len(sessions) >= 12:
            del sessions[min(sessions, key=sessions.get)]
        sessions[digest(token)] = now + EXPIRY
        self.db.put("sessions", sessions)
        return token

    def valid(self, token):
        return self.db.get("sessions", {}).get(digest(token), 0) > time.time()

    def logout(self, token, others=False):
        saved = self.db.get("sessions", {})
        key = digest(token)
        if others:
            saved = {key: saved[key]}
            self.db.put("pair", None)
        else:
            saved.pop(key, None)
        self.db.put("sessions", saved)

    def integration_key(self, active):
        token = secrets.token_urlsafe(32) if active else ""
        self.db.put("read_only", digest(token) if token else "")
        return token

    def can_read(self, header):
        return header.startswith("Bearer ") and secrets.compare_digest(
            digest(header[7:]), self.db.get("read_only", "")
        )
