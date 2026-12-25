"""Bounded, local-only activity journal. Writes are serialized by the hub."""

import json
import math
import re
import sqlite3
import time
from datetime import date, datetime, timedelta

KINDS = ("person", "cat", "dog")
RECORDING_KEYS = ("loop", "loopMinutes", "loopGiB")
DEFAULTS = dict(
    name="客厅",
    pace="auto",
    threshold=0.45,
    days=7,
    shots=False,
    loop=False,
    loopMinutes=1,
    loopGiB=4,
    kinds=["person", "cat"],
    zones=[],
    quiet=None,
)
MAX_EVENTS = 20000
MAX_FRAMES = 1500
MAX_FRAME_SIZE = 128 * 1024


def clean(value, length=24):
    if not isinstance(value, str) or len(value) > length:
        raise ValueError("名称过长")
    return " ".join(value.split())


def bounded(value, low, high):
    return type(value) in (int, float) and low <= value <= high


def validate(data):
    if not isinstance(data, dict) or data.keys() - DEFAULTS.keys():
        raise ValueError("未知选项")
    result = {**DEFAULTS, **data}
    result["name"] = clean(result["name"])
    if (
        not result["name"]
        or result["pace"] not in ("auto", "eco", "fast", "view")
        or type(result["shots"]) is not bool
    ):
        raise ValueError("请检查相机设置")
    if (
        result["days"] not in (1, 3, 7, 14, 30)
        or type(result["days"]) is not int
        or not bounded(result["threshold"], 0.3, 0.85)
    ):
        raise ValueError("请检查保存期限与识别阈值")
    if (
        type(result["loop"]) is not bool
        or type(result["loopMinutes"]) is not int
        or result["loopMinutes"] not in (1, 3, 5)
        or type(result["loopGiB"]) is not int
        or result["loopGiB"] not in (1, 2, 4, 8, 16, 32, 64, 128)
    ):
        raise ValueError("请检查录像分段和容量")
    kinds = result["kinds"]
    if (
        not isinstance(kinds, list)
        or not 1 <= len(kinds) <= 3
        or not all(k in KINDS for k in kinds)
        or len(set(kinds)) != len(kinds)
    ):
        raise ValueError("请选择识别对象")
    quiet = result["quiet"]
    if quiet is not None and (
        not isinstance(quiet, list)
        or len(quiet) != 2
        or quiet[0] == quiet[1]
        or not all(
            isinstance(v, str) and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", v) for v in quiet
        )
    ):
        raise ValueError("请检查隐私时段")
    zones = result["zones"]
    if not isinstance(zones, list) or len(zones) > 6:
        raise ValueError("最多 6 个区域")
    names = set()
    for zone in zones:
        if not isinstance(zone, dict) or set(zone) != {"name", "kind", "rect", "dwell"}:
            raise ValueError("请检查区域")
        zone["name"] = clean(zone["name"], 16)
        if (
            not zone["name"]
            or zone["name"] in names
            or zone["kind"] not in (*KINDS, "all")
            or type(zone["dwell"]) is not int
            or not 5 <= zone["dwell"] <= 3600
        ):
            raise ValueError("请检查区域名称、目标和停留时间")
        rect = zone["rect"]
        if (
            not isinstance(rect, list)
            or len(rect) != 4
            or not all(bounded(i, 0, 1) for i in rect)
            or min(rect[2] - rect[0], rect[3] - rect[1]) < 0.025
        ):
            raise ValueError("请画出更大的区域")
        names.add(zone["name"])
    return result


def quiet_now(quiet, now):
    if not quiet:
        return False
    a, b = quiet
    current = time.strftime("%H:%M", time.localtime(now))
    return a <= current < b if a < b else current >= a or current < b


def day_bounds(day):
    day = date.fromisoformat(day)
    return tuple(
        datetime.combine(day + timedelta(days=i), datetime.min.time()).timestamp() for i in (0, 1)
    )


class Journal:
    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA synchronous=NORMAL;
            PRAGMA foreign_keys=ON;
            PRAGMA secure_delete=ON;
            CREATE TABLE IF NOT EXISTS config(key TEXT PRIMARY KEY,value TEXT);
            CREATE TABLE IF NOT EXISTS profiles(id INTEGER PRIMARY KEY AUTOINCREMENT,
              kind TEXT,name TEXT,features TEXT,UNIQUE(kind,name));
            CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT,ts REAL,
              action TEXT,kind TEXT,track TEXT,label TEXT,profile INTEGER,zone TEXT,
              duration INTEGER,star INTEGER DEFAULT 0,score REAL);
            CREATE INDEX IF NOT EXISTS by_time ON events(ts);
            CREATE INDEX IF NOT EXISTS by_track ON events(track);
            CREATE TABLE IF NOT EXISTS photos(id INTEGER PRIMARY KEY AUTOINCREMENT,jpg BLOB);
            CREATE TABLE IF NOT EXISTS frames(event INTEGER REFERENCES events ON DELETE CASCADE,
              photo INTEGER REFERENCES photos ON DELETE CASCADE,offset INTEGER,PRIMARY KEY(event,offset));
            CREATE INDEX IF NOT EXISTS by_photo ON frames(photo);
        """)
        self.settings = validate({**self.get("settings", {}), **self.get("recording", {})})
        self.revision = 0
        self.prune(time.time())

    def get(self, key, default=None):
        row = self.db.execute("SELECT value FROM config WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def put(self, key, value):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO config VALUES(?,?)", (key, json.dumps(value)))

    def configure(self, patch):
        if not isinstance(patch, dict):
            raise ValueError("请检查选项")
        settings = validate({**self.settings, **patch})
        # Older releases reject unknown fields in "settings". Keep rollbacks readable.
        previous = {k: v for k, v in settings.items() if k not in RECORDING_KEYS}
        recording = {k: settings[k] for k in RECORDING_KEYS}
        with self.db:
            self.db.executemany(
                "INSERT OR REPLACE INTO config VALUES(?,?)",
                [("settings", json.dumps(previous)), ("recording", json.dumps(recording))],
            )
        self.settings = settings
        self.prune(time.time())

    @property
    def profiles(self):
        return [
            {**dict(r), "features": json.loads(r["features"])}
            for r in self.db.execute("SELECT * FROM profiles ORDER BY id")
        ]

    def import_profiles(self, path):
        if self.get("imported"):
            return
        entries = json.loads(path.read_text())
        with self.db:
            for p in entries:
                features = p["desc"]
                if (
                    p["cls"] not in KINDS
                    or not clean(p["name"])
                    or len(features) != 56
                    or not all(math.isfinite(i) for i in features)
                ):
                    raise ValueError("Invalid profile")
                self.db.execute(
                    "INSERT OR IGNORE INTO profiles(kind,name,features) VALUES(?,?,?)",
                    (p["cls"], p["name"], json.dumps(features)),
                )
            self.db.execute("INSERT INTO config VALUES('imported','true')")

    def rename(self, track, kind, name, features, previous):
        name = clean(name)
        with self.db:
            profile = None
            if not name and previous:
                self._forget(previous)
            if name:
                if not features:
                    raise ValueError("目标过小，请靠近后重试")
                row = self.db.execute(
                    "SELECT id FROM profiles WHERE kind=? AND name=?", (kind, name)
                ).fetchone()
                if previous and row and row[0] != previous:
                    raise ValueError("该名字已有档案")
                if previous:
                    self.db.execute(
                        "UPDATE profiles SET name=?,features=? WHERE id=?",
                        (name, json.dumps(features), previous),
                    )
                    self.db.execute("UPDATE events SET label=? WHERE profile=?", (name, previous))
                    profile = previous
                else:
                    self.db.execute(
                        """INSERT INTO profiles(kind,name,features) VALUES(?,?,?)
                      ON CONFLICT(kind,name) DO UPDATE SET features=excluded.features""",
                        (kind, name, json.dumps(features)),
                    )
                    profile = self.db.execute(
                        "SELECT id FROM profiles WHERE kind=? AND name=?", (kind, name)
                    ).fetchone()[0]
            self.db.execute(
                "UPDATE events SET label=?,profile=? WHERE track=?",
                (name, profile, track),
            )
        self.revision += 1
        return profile

    def _forget(self, profile):
        self.db.execute("UPDATE events SET label='',profile=NULL WHERE profile=?", (profile,))
        self.db.execute("DELETE FROM profiles WHERE id=?", (profile,))

    def forget(self, profile):
        with self.db:
            self._forget(profile)
        self.revision += 1

    def add(
        self,
        ts,
        action,
        kind="",
        track="",
        label="",
        profile=None,
        zone="",
        duration=0,
        score=None,
    ):
        with self.db:
            ident = self.db.execute(
                """INSERT INTO events(ts,action,kind,track,label,profile,zone,duration,score)
                    VALUES(?,?,?,?,?,?,?,?,?)""",
                (ts, action, kind, track, label, profile, zone, int(duration), score),
            ).lastrowid
        self.revision += 1
        if ident > MAX_EVENTS:
            with self.db:
                self.trim("events", MAX_EVENTS)
        return ident

    def attach(self, jpg, links):
        if not jpg or len(jpg) > MAX_FRAME_SIZE or not links:
            return
        with self.db:
            photo = self.db.execute("INSERT INTO photos(jpg) VALUES(?)", (jpg,)).lastrowid
            self.db.executemany(
                """INSERT OR REPLACE INTO frames(event,photo,offset)
                SELECT id,?,? FROM events WHERE id=?""",
                [(photo, offset, event) for event, offset in links],
            )
            if photo > MAX_FRAMES:
                self.trim("photos", MAX_FRAMES)
        self.revision += 1

    def photo(self, event, offset):
        row = self.db.execute(
            "SELECT jpg FROM frames JOIN photos ON photos.id=frames.photo WHERE event=? AND offset=?",
            (event, offset),
        ).fetchone()
        return row[0] if row else None

    def trim(self, table, limit):
        self.db.execute(
            f"DELETE FROM {table} WHERE id<=(SELECT id FROM {table} ORDER BY id DESC LIMIT 1 OFFSET ?)",
            (limit,),
        )

    def prune(self, now):
        with self.db:
            self.db.execute("DELETE FROM events WHERE ts<?", (now - self.settings["days"] * 86400,))
            for table, limit in (("events", MAX_EVENTS), ("photos", MAX_FRAMES)):
                self.trim(table, limit)
            self.db.execute(
                "DELETE FROM photos WHERE NOT EXISTS (SELECT 1 FROM frames WHERE photo=photos.id)"
            )
        self.revision += 1

    def clear(self):
        with self.db:
            self.db.execute("DELETE FROM events")
            self.db.execute("DELETE FROM photos")
        self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.revision += 1

    def change(self, ident, star=None):
        with self.db:
            if star is None:
                self.db.execute("DELETE FROM events WHERE id=?", (ident,))
            elif type(star) is bool:
                self.db.execute("UPDATE events SET star=? WHERE id=?", (star, ident))
            else:
                raise ValueError("收藏状态无效")
        if star is None:
            self.prune(time.time())
        self.revision += 1

    def query(self, day="", kind="", before=0, limit=60, search="", hour=None):
        where = ["1"]
        args = []
        if day:
            start, end = day_bounds(day)
            where.append("ts>=? AND ts<?")
            args.extend((start, end))
        if hour is not None:
            where.append("strftime('%H',ts,'unixepoch','localtime')=?")
            args.append(f"{hour:02d}")
        if kind == "star":
            where.append("star=1")
        elif kind == "zone":
            where.append("zone!=''")
        elif kind in KINDS:
            where.append("kind=?")
            args.append(kind)
        if search:
            where.append("(instr(lower(label),lower(?)) OR instr(lower(zone),lower(?)))")
            args.extend((search, search))
        if before:
            where.append("id<?")
            args.append(before)
        sql = (
            """SELECT id,ts,action,kind,track,label,zone,duration,score,star,
           (SELECT group_concat(offset) FROM frames WHERE event=events.id) AS frames
           FROM events WHERE """
            + " AND ".join(where)
            + " ORDER BY id DESC LIMIT ?"
        )
        result = []
        for row in self.db.execute(sql, (*args, limit)):
            item = dict(row)
            item["frames"] = sorted(map(int, item["frames"].split(","))) if item["frames"] else []
            result.append(item)
        return result

    def hours(self, day):
        counts = [0] * 24
        for row in self.db.execute(
            """SELECT strftime('%H',ts,'unixepoch','localtime'),count(*)
                FROM events WHERE ts>=? AND ts<? GROUP BY 1""",
            day_bounds(day),
        ):
            counts[int(row[0])] = row[1]
        return counts

    def counts(self, day):
        rows = self.db.execute(
            """
          SELECT CASE WHEN action='zone_in' THEN 'zone' ELSE kind END as key,count(*)
          FROM events WHERE ts>=? AND ts<? AND action IN ('enter','zone_in')
          GROUP BY key
        """,
            day_bounds(day),
        )
        return dict(rows)

    def highlights(self, day):
        """Count observed entries, never infer identities or missing departures."""
        rows = self.db.execute(
            """
          SELECT action,kind,label,zone,count(*) AS visits,max(ts) AS last
          FROM events WHERE ts>=? AND ts<? AND action IN ('enter','zone_in')
          GROUP BY action,kind,label,zone ORDER BY last DESC LIMIT 12
        """,
            day_bounds(day),
        )
        return [dict(r) for r in rows]
