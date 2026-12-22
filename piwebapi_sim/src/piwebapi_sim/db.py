"""SQLite persistence: one generic object table plus a values table."""
from __future__ import annotations

import fnmatch
import json
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from .webid import make_webid

UTC = timezone.utc
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
SERVER_KINDS = {"dataserver", "assetserver"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS objects (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    parent_id TEXT,
    name TEXT NOT NULL,
    path TEXT NOT NULL,
    path_upper TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    props TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS ix_objects_parent ON objects(parent_id, kind);
CREATE TABLE IF NOT EXISTS "values" (
    object_id TEXT NOT NULL,
    ts REAL NOT NULL,
    value TEXT,
    good INTEGER NOT NULL DEFAULT 1,
    questionable INTEGER NOT NULL DEFAULT 0,
    substituted INTEGER NOT NULL DEFAULT 0,
    annotated INTEGER NOT NULL DEFAULT 0,
    removed INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (object_id, ts)
);
"""


def to_epoch(dt: datetime) -> float:
    return round(dt.timestamp(), 6)


def from_epoch(ts: float) -> datetime:
    # Arithmetic instead of fromtimestamp(): works before 1970 on Windows too.
    return EPOCH + timedelta(microseconds=round(ts * 1_000_000))


@dataclass
class Obj:
    id: UUID
    kind: str
    parent_id: UUID | None
    name: str
    path: str
    description: str = ""
    props: dict = field(default_factory=dict)

    @property
    def webid(self) -> str:
        return make_webid(self.kind, self.id, self.path)


@dataclass
class StoredValue:
    ts: datetime
    value: Any
    good: bool = True
    questionable: bool = False
    substituted: bool = False
    annotated: bool = False
    removed: bool = False


def _row_obj(row) -> Obj:
    return Obj(UUID(row[0]), row[1], UUID(row[2]) if row[2] else None, row[3], row[4], row[6], json.loads(row[7]))


def _child_path(parent: Obj | None, kind: str, name: str) -> str:
    if parent is None:
        return "\\\\" + name
    sep = "|" if kind == "attribute" else "\\"
    return parent.path + sep + name


class Store:
    def __init__(self, db_path: str):
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.executescript(_SCHEMA)
        self._db.commit()
        self._depth = 0  # > 0 while inside transaction(): commits are deferred

    @contextmanager
    def transaction(self):
        """Group many writes into one commit; everything is rolled back if the block raises."""
        with self._lock:
            self._depth += 1
            try:
                yield self
            except BaseException:
                self._depth -= 1
                if self._depth == 0:
                    self._db.rollback()
                raise
            self._depth -= 1
            if self._depth == 0:
                self._db.commit()

    def _commit(self) -> None:
        if self._depth == 0:
            self._db.commit()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # ---- objects -------------------------------------------------------
    def is_empty(self) -> bool:
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM objects").fetchone()[0] == 0

    def create(self, kind: str, name: str, parent_id: UUID | None, props: dict, description: str = "") -> Obj:
        with self._lock:
            parent = self.get(parent_id) if parent_id else None
            if parent_id and parent is None:
                raise ValueError("Parent object not found.")
            path = _child_path(parent, kind, name)
            obj = Obj(uuid4(), kind, parent_id, name, path, description, dict(props))
            try:
                self._db.execute(
                    "INSERT INTO objects VALUES (?,?,?,?,?,?,?,?)",
                    (str(obj.id), kind, str(parent_id) if parent_id else None, name, path, path.upper(),
                     description, json.dumps(obj.props)))
            except sqlite3.IntegrityError:
                raise ValueError(f"An object with path '{path}' already exists.") from None
            self._commit()
            return obj

    def get(self, uid: UUID | None) -> Obj | None:
        if uid is None:
            return None
        with self._lock:
            row = self._db.execute("SELECT * FROM objects WHERE id=?", (str(uid),)).fetchone()
        return _row_obj(row) if row else None

    def get_by_path(self, path: str) -> Obj | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM objects WHERE path_upper=?", (path.upper(),)).fetchone()
        return _row_obj(row) if row else None

    def all_of_kind(self, kind: str) -> list[Obj]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM objects WHERE kind=? ORDER BY name COLLATE NOCASE", (kind,)).fetchall()
        return [_row_obj(r) for r in rows]

    def children(self, parent_id: UUID | None, kind: str, name_filter: str = "*",
                 start_index: int = 0, max_count: int = 1000) -> list[Obj]:
        with self._lock:
            if parent_id is None:
                rows = self._db.execute("SELECT * FROM objects WHERE parent_id IS NULL AND kind=? "
                                        "ORDER BY name COLLATE NOCASE", (kind,)).fetchall()
            else:
                rows = self._db.execute("SELECT * FROM objects WHERE parent_id=? AND kind=? "
                                        "ORDER BY name COLLATE NOCASE", (str(parent_id), kind)).fetchall()
        pat = (name_filter or "*").upper()
        objs = [_row_obj(r) for r in rows if fnmatch.fnmatchcase(r[3].upper(), pat)]
        start_index = max(start_index, 0)
        return objs[start_index:start_index + max(max_count, 0)]

    def descendants(self, uid: UUID) -> list[Obj]:
        out, stack = [], [uid]
        with self._lock:
            while stack:
                cur = stack.pop()
                rows = self._db.execute("SELECT * FROM objects WHERE parent_id=? ORDER BY name COLLATE NOCASE",
                                        (str(cur),)).fetchall()
                for r in rows:
                    o = _row_obj(r)
                    out.append(o)
                    stack.append(o.id)
        return out

    def update(self, uid: UUID, *, name: str | None = None, description: str | None = None,
               props: dict | None = None) -> Obj:
        with self._lock:
            obj = self.get(uid)
            if obj is None:
                raise KeyError(uid)
            if description is not None:
                obj.description = description
            if props:
                obj.props.update(props)
            self._db.execute("UPDATE objects SET description=?, props=? WHERE id=?",
                             (obj.description, json.dumps(obj.props), str(uid)))
            if name is not None and name != obj.name:
                parent = self.get(obj.parent_id)
                new_path = _child_path(parent, obj.kind, name)
                old_path = obj.path
                try:
                    self._db.execute("UPDATE objects SET name=?, path=?, path_upper=? WHERE id=?",
                                     (name, new_path, new_path.upper(), str(uid)))
                    for d in self.descendants(uid):
                        p = new_path + d.path[len(old_path):]
                        self._db.execute("UPDATE objects SET path=?, path_upper=? WHERE id=?",
                                         (p, p.upper(), str(d.id)))
                except sqlite3.IntegrityError:
                    self._db.rollback()
                    raise ValueError(f"An object with path '{new_path}' already exists.") from None
                obj.name, obj.path = name, new_path
            self._commit()
            return obj

    def delete(self, uid: UUID) -> None:
        with self._lock:
            ids = [str(uid)] + [str(d.id) for d in self.descendants(uid)]
            for i in ids:
                self._db.execute("DELETE FROM objects WHERE id=?", (i,))
                self._db.execute('DELETE FROM "values" WHERE object_id=?', (i,))
            self._commit()

    # ---- values --------------------------------------------------------
    def put_value(self, obj_id: UUID, ts: datetime, value: Any, flags: dict, mode: str) -> None:
        self.put_values(obj_id, [(ts, value, flags)], mode)

    def put_values(self, obj_id: UUID, rows: list[tuple[datetime, Any, dict]], mode: str) -> None:
        """Write many values in one transaction."""
        def row(ts, value, flags):
            f = {k: bool(flags.get(k, d)) for k, d in
                 (("good", True), ("questionable", False), ("substituted", False), ("annotated", False))}
            return (str(obj_id), to_epoch(ts), json.dumps(value), f["good"], f["questionable"], f["substituted"],
                    f["annotated"], 1 if mode == "Remove" else 0)
        verb = "INSERT OR IGNORE" if mode == "NoReplace" else "INSERT OR REPLACE"
        with self._lock:
            self._db.executemany(f'{verb} INTO "values" VALUES (?,?,?,?,?,?,?,?)', [row(*r) for r in rows])
            self._commit()

    def stored_values(self, obj_id: UUID, start: datetime, end: datetime, limit: int | None = None,
                      descending: bool = False) -> list[StoredValue]:
        sql = ('SELECT ts, value, good, questionable, substituted, annotated, removed FROM "values" '
               f'WHERE object_id=? AND ts>=? AND ts<=? ORDER BY ts {"DESC" if descending else "ASC"}')
        args: list = [str(obj_id), to_epoch(start), to_epoch(end)]
        if limit is not None:
            sql += " LIMIT ?"
            args.append(limit)
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
        return [StoredValue(from_epoch(r[0]), json.loads(r[1]) if r[1] is not None else None,
                            bool(r[2]), bool(r[3]), bool(r[4]), bool(r[5]), bool(r[6])) for r in rows]

    def latest_stored(self, obj_id: UUID) -> StoredValue | None:
        with self._lock:
            r = self._db.execute('SELECT ts, value, good, questionable, substituted, annotated, removed '
                                 'FROM "values" WHERE object_id=? AND removed=0 ORDER BY ts DESC LIMIT 1',
                                 (str(obj_id),)).fetchone()
        if r is None:
            return None
        return StoredValue(from_epoch(r[0]), json.loads(r[1]) if r[1] is not None else None,
                           bool(r[2]), bool(r[3]), bool(r[4]), bool(r[5]), bool(r[6]))

    def delete_values(self, obj_id: UUID, start: datetime, end: datetime) -> int:
        with self._lock:
            cur = self._db.execute('DELETE FROM "values" WHERE object_id=? AND ts>=? AND ts<=?',
                                   (str(obj_id), to_epoch(start), to_epoch(end)))
            self._commit()
            return cur.rowcount

    def reset(self) -> None:
        with self._lock:
            self._db.execute("DELETE FROM objects")
            self._db.execute('DELETE FROM "values"')
            self._commit()
