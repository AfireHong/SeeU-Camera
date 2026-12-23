"""Time-based association and event rules in normalized camera coordinates."""

import math
import secrets
from collections import deque
from dataclasses import dataclass, field

from .store import clean


def center(box):
    return ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)


def affinity(a, b):
    w = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    h = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    iou = w * h / max(1e-8, area_a + area_b - w * h)
    distance = math.dist(center(a), center(b))
    if iou < 0.12 and distance > min(0.18, max(0.055, math.sqrt(area_a) * 0.72)):
        return 0
    return iou + 0.25 * (1 - distance)


@dataclass
class Track:
    key: str
    kind: str
    box: list
    score: float
    features: list
    began: float
    seen: float
    hits: int = 1
    profile: object = None
    label: str = ""
    auto: bool = False
    moving: bool = False
    last_motion: float = 0
    next_mark: int = 0
    positions: deque = field(default_factory=lambda: deque(maxlen=8))
    zones: dict = field(default_factory=dict)

    def public(self, now):
        return dict(
            key=self.key,
            kind=self.kind,
            box=self.box,
            score=self.score,
            label=self.label,
            auto=self.auto,
            moving=self.moving,
            duration=max(0, int(now - self.began)),
            zones=[k for k, v in self.zones.items() if v["inside"]],
        )


class Tracker:
    def __init__(self, journal):
        self.journal = journal
        self.series = deque(maxlen=91)
        self.reset()

    def reset(self):
        self.prefix = secrets.token_hex(5)
        self.index = 0
        self.tracks = {}
        self.together = False
        self.series.clear()
        self.added = []

    def emit(self, now, action, track, zone="", duration=0):
        self.added.append(
            self.journal.add(
                now,
                action,
                track.kind,
                track.key,
                track.label,
                track.profile,
                zone,
                duration,
                track.score,
            )
        )

    def rename(self, key, name):
        track = self.tracks.get(key)
        if not track or track.hits < 2:
            raise ValueError("目标已离开")
        name = clean(name)
        if name and any(
            t is not track and t.label == name and t.kind == track.kind
            for t in self.tracks.values()
        ):
            raise ValueError("这个名字已在画面中")
        track.profile = self.journal.rename(
            track.key, track.kind, name, track.features, track.profile
        )
        track.label = name
        track.auto = False

    def forget(self, profile):
        self.journal.forget(profile)
        for t in self.tracks.values():
            if t.profile == profile:
                t.profile = None
                t.label = ""
                t.auto = False

    def match_profile(self, track):
        active = {t.profile for t in self.tracks.values() if t is not track}
        matches = []
        for prof in self.journal.profiles:
            if prof["kind"] != track.kind or prof["id"] in active or not track.features:
                continue
            sim = sum(a * b for a, b in zip(prof["features"], track.features))
            matches.append((sim, prof))
        matches.sort(key=lambda x: x[0], reverse=True)
        if (
            matches
            and matches[0][0] >= 0.78
            and (len(matches) == 1 or matches[0][0] - matches[1][0] > 0.07)
        ):
            best = matches[0][1]
            track.label = best["name"]
            track.profile = best["id"]
            track.auto = True

    def _zones(self, t, now):
        # Use the bottom-center (contact point), with hysteresis near a boundary.
        x, y = center(t.box)[0], t.box[3]
        for zone in self.journal.settings["zones"]:
            if zone["kind"] not in (t.kind, "all"):
                continue
            name = zone["name"]
            z = t.zones.setdefault(name, dict(inside=False, count=0, since=0, sent=False))
            a, b, c, d = zone["rect"]
            slack = 0.012 if z["inside"] else 0
            inside = a - slack <= x <= c + slack and b - slack <= y <= d + slack
            z["count"] = z["count"] + 1 if inside != z["inside"] else 0
            if z["count"] >= 2:
                z.update(inside=inside, count=0, sent=False)
                if inside:
                    z["since"] = now
                    self.emit(now, "zone_in", t, name)
                else:
                    self.emit(now, "zone_out", t, name, now - z["since"])
            if inside and z["inside"] and not z["sent"] and now - z["since"] >= zone["dwell"]:
                z["sent"] = True
                self.emit(now, "zone_stay", t, name, now - z["since"])

    def _behavior(self, t, now):
        if t.hits == 2:
            self.match_profile(t)
            self.emit(now, "enter", t)
        marks = (15, 60, 300)
        if t.next_mark < len(marks) and now - t.began >= marks[t.next_mark]:
            self.emit(now, "stay", t, duration=now - t.began)
            t.next_mark += 1
        p = center(t.box)
        while t.positions and now - t.positions[0][0] > 3:
            t.positions.popleft()
        if t.positions and math.dist(p, t.positions[0][1]) > 0.055:
            t.last_motion = now
            if not t.moving:
                t.moving = True
                self.emit(now, "move", t)
        elif t.moving and now - t.last_motion >= 4:
            t.moving = False
            self.emit(now, "rest", t)
        t.positions.append((now, p))
        self._zones(t, now)

    def update(self, detections, now):
        self.added = []
        for key, t in list(self.tracks.items()):
            if now - t.seen > 5 or t.kind not in self.journal.settings["kinds"]:
                if t.hits >= 2:
                    self.emit(now, "leave", t, duration=t.seen - t.began)
                del self.tracks[key]
        candidates = []
        for i, (kind, box, *_) in enumerate(detections):
            for key, t in self.tracks.items():
                if t.kind == kind:
                    score = affinity(box, t.box)
                    if score > 0:
                        candidates.append((score, key, i))
        assigned = set()
        used = set()
        for _, key, i in sorted(candidates, reverse=True):
            if key in used or i in assigned:
                continue
            t = self.tracks[key]
            _, box, score, feat = detections[i]
            t.box, t.score, t.seen = box, score, now
            if feat:
                t.features = feat
            t.hits += 1
            self._behavior(t, now)
            assigned.add(i)
            used.add(key)
        for i, det in enumerate(detections):
            if i not in assigned and det[0] in self.journal.settings["kinds"]:
                self.index += 1
                key = f"{self.prefix}-{self.index}"
                self.tracks[key] = Track(key, *det, now, now)
        active = [t for t in self.tracks.values() if t.hits >= 2 and now - t.seen < 3]
        counts = {k: sum(t.kind == k for t in active) for k in ("person", "cat", "dog")}
        together = bool(counts["person"] and counts["cat"])
        if together and not self.together:
            self.added.append(self.journal.add(now, "together"))
        self.together = together
        if not self.series or int(self.series[-1][0]) != int(now):
            self.series.append([now, *counts.values()])
        return self.added

    def public(self, now):
        return [t.public(now) for t in self.tracks.values() if t.hits >= 2 and now - t.seen < 3]

    def detach(self, key):
        track = self.tracks.get(key)
        if not track or not track.auto:
            raise ValueError("目标已变化")
        self.journal.rename(track.key, track.kind, "", [], None)
        track.label = ""
        track.profile = None
        track.auto = False
