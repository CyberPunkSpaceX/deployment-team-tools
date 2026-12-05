"""SQLite storage for scanned devices. One file, no ORM, no drama."""
import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

FIELDS = ["model", "part_number", "serial", "mac", "upc", "location", "notes"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER REFERENCES batches(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    model TEXT NOT NULL DEFAULT '',
    part_number TEXT NOT NULL DEFAULT '',
    serial TEXT NOT NULL DEFAULT '',
    mac TEXT NOT NULL DEFAULT '',
    upc TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    other TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS idx_items_serial ON items(serial);
CREATE INDEX IF NOT EXISTS idx_items_mac ON items(mac);
CREATE INDEX IF NOT EXISTS idx_items_batch ON items(batch_id);
"""


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class DB:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = str(path)
        self._local = threading.local()  # one connection per thread: sharing one across threads ends in tears
        self.lock = threading.RLock()
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)

    @property
    def conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "conn", None)
        if c is None:
            c = sqlite3.connect(self.path, timeout=15)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA busy_timeout=15000")
            self._local.conn = c
        return c

    @staticmethod
    def _item(row: sqlite3.Row) -> dict:
        d = dict(row)
        try:
            d["other"] = json.loads(d.get("other") or "[]")
        except ValueError:
            d["other"] = []
        return d

    def find_duplicates(self, serial: str, mac: str) -> list[int]:
        clauses, args = [], []
        if serial:
            clauses.append("serial = ?")
            args.append(serial)
        if mac:
            clauses.append("mac = ?")
            args.append(mac)
        if not clauses:
            return []
        sql = f"SELECT id FROM items WHERE {' OR '.join(clauses)}"
        return [r["id"] for r in self.conn.execute(sql, args)]

    # ---------- writes ----------
    def add_batch(self, source: str, location: str, note: str, devices: list[dict]) -> dict:
        ts = now()
        with self.lock, self.conn:
            cur = self.conn.execute(
                "INSERT INTO batches(created_at, source, location, note) VALUES (?,?,?,?)",
                (ts, source, location, note),
            )
            batch_id = cur.lastrowid
            created, dupes = [], {}
            for dev in devices:
                vals = {f: str(dev.get(f) or "").strip() for f in FIELDS}
                if not vals["location"]:
                    vals["location"] = location
                d = self.find_duplicates(vals["serial"], vals["mac"])
                cur = self.conn.execute(
                    "INSERT INTO items(batch_id, created_at, updated_at, model, part_number, serial, mac, upc,"
                    " location, notes, other) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (batch_id, ts, ts, vals["model"], vals["part_number"], vals["serial"], vals["mac"],
                     vals["upc"], vals["location"], vals["notes"], json.dumps(dev.get("other") or [])),
                )
                created.append(cur.lastrowid)
                if d:
                    dupes[cur.lastrowid] = d
        return {"batch_id": batch_id, "item_ids": created, "duplicates": dupes}

    def update_item(self, item_id: int, changes: dict) -> dict | None:
        sets = {f: str(changes[f]).strip() for f in FIELDS if changes.get(f) is not None}
        if not sets:
            return self.get_item(item_id)
        sets["updated_at"] = now()
        cols = ", ".join(f"{k} = ?" for k in sets)
        with self.lock, self.conn:
            cur = self.conn.execute(f"UPDATE items SET {cols} WHERE id = ?", (*sets.values(), item_id))
        return self.get_item(item_id) if cur.rowcount else None

    def delete_items(self, ids: list[int]) -> int:
        if not ids:
            return 0
        with self.lock, self.conn:
            cur = self.conn.execute(f"DELETE FROM items WHERE id IN ({','.join('?' * len(ids))})", ids)
        return cur.rowcount

    # ---------- reads ----------
    def get_item(self, item_id: int) -> dict | None:
        row = self.conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        return self._item(row) if row else None

    def list_items(self, batch_id: int | None = None, q: str = "", project_id: int | None = None) -> list[dict]:
        sql = ("SELECT i.*, b.source AS source, b.user_id AS batch_user_id FROM items i LEFT JOIN batches b ON b.id = i.batch_id"
               " WHERE 1=1")
        args: list = []
        if batch_id is not None:
            sql += " AND i.batch_id = ?"
            args.append(batch_id)
        if project_id is not None:
            sql += " AND i.project_id = ?"
            args.append(project_id)
        if q:
            like = f"%{q}%"
            sql += (" AND (i.serial LIKE ? OR i.mac LIKE ? OR i.model LIKE ? OR i.part_number LIKE ?"
                    " OR i.location LIKE ? OR i.notes LIKE ?)")
            args += [like] * 6
        sql += " ORDER BY i.id DESC"
        items = [self._item(r) for r in self.conn.execute(sql, args)]
        dup_serials = {r[0] for r in self.conn.execute(
            "SELECT serial FROM items WHERE serial != '' GROUP BY serial HAVING COUNT(*) > 1")}
        dup_macs = {r[0] for r in self.conn.execute(
            "SELECT mac FROM items WHERE mac != '' GROUP BY mac HAVING COUNT(*) > 1")}
        for it in items:
            it["duplicate"] = it["serial"] in dup_serials or it["mac"] in dup_macs
        return items

    def list_batches(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT b.*, COUNT(i.id) AS item_count FROM batches b LEFT JOIN items i ON i.batch_id = b.id"
            " GROUP BY b.id ORDER BY b.id DESC LIMIT 200"
        )]
