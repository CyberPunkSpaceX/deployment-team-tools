"""Exactly-once uploads for phones on bad networks.

The phone sends an `X-Client-Ref` header (a UUID it made when the user pressed the button). If the
upload succeeds but the reply dies in a dead-zone stairwell, the phone retries with the same ref and
gets the first answer back instead of creating a twin. Zombie duplicates: prevented, not hunted.
"""
import json
import re
from datetime import datetime, timedelta, timezone

from .db import DB, now

SCHEMA = """
CREATE TABLE IF NOT EXISTS client_refs (
    ref TEXT NOT NULL,
    user_id INTEGER NOT NULL DEFAULT 0,
    kind TEXT NOT NULL DEFAULT '',
    result TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    PRIMARY KEY (ref, user_id));
"""
_REF = re.compile(r"[A-Za-z0-9_.:-]{8,80}")
KEEP_DAYS = 60


def valid_ref(ref: str | None) -> str:
    ref = (ref or "").strip()
    return ref if _REF.fullmatch(ref) else ""


class Once:
    def __init__(self, db: DB):
        self.db = db
        with db.lock:
            db.conn.executescript(SCHEMA)
        self.prune()

    def get(self, user_id: int | None, ref: str) -> dict | None:
        if not ref:
            return None
        r = self.db.conn.execute("SELECT result FROM client_refs WHERE ref = ? AND user_id = ?",
                                 (ref, user_id or 0)).fetchone()
        if not r:
            return None
        out = json.loads(r[0])
        if isinstance(out, dict):
            out["replayed"] = True
        return out

    def put(self, user_id: int | None, ref: str, kind: str, result):
        if ref:
            with self.db.lock, self.db.conn:
                self.db.conn.execute(
                    "INSERT OR IGNORE INTO client_refs(ref, user_id, kind, result, created_at) VALUES (?,?,?,?,?)",
                    (ref, user_id or 0, kind, json.dumps(result, default=str), now()))
        return result

    def prune(self) -> None:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).replace(microsecond=0).isoformat()
        with self.db.lock, self.db.conn:
            self.db.conn.execute("DELETE FROM client_refs WHERE created_at < ?", (cutoff,))
