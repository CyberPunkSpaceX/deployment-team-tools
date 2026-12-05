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


# Duplicate matching: "abc123 " == "ABC123", and 00:1A:2B... == 001a.2b... == 00-1a-2b...
SQL_SERIAL = "UPPER(TRIM(serial))"
SQL_MAC = "LOWER(REPLACE(REPLACE(REPLACE(TRIM(mac), ':', ''), '-', ''), '.', ''))"


def norm_serial(s: str | None) -> str:
    return (s or "").strip().upper()


def norm_mac(m: str | None) -> str:
    return (m or "").strip().replace(":", "").replace("-", "").replace(".", "").lower()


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

    def find_duplicates(self, serial: str, mac: str, exclude: int | None = None) -> list[int]:
        """Same serial (case-insensitive) or same MAC (any separator/case) already in the DB."""
        clauses, args = [], []
        if norm_serial(serial):
            clauses.append(f"{SQL_SERIAL} = ?")
            args.append(norm_serial(serial))
        if norm_mac(mac):
            clauses.append(f"{SQL_MAC} = ?")
            args.append(norm_mac(mac))
        if not clauses:
            return []
        sql = f"SELECT id FROM items WHERE ({' OR '.join(clauses)})"
        if exclude:
            sql += " AND id != ?"
            args.append(exclude)
        return [r["id"] for r in self.conn.execute(sql + " ORDER BY id", args)]

    def seen_elsewhere(self, ids: list[int]) -> list[dict]:
        """Where those items live: project/room + when, for 'already scanned at…' warnings."""
        if not ids:
            return []
        return [dict(r) for r in self.conn.execute(
            f"SELECT i.id, i.serial, i.mac, i.model, i.project_id, i.room_id, i.location, i.created_at, b.source"
            f" FROM items i LEFT JOIN batches b ON b.id = i.batch_id WHERE i.id IN ({','.join('?' * len(ids))})"
            f" ORDER BY i.id", ids)]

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
            f"SELECT {SQL_SERIAL} k FROM items WHERE serial != '' GROUP BY k HAVING COUNT(*) > 1")}
        dup_macs = {r[0] for r in self.conn.execute(
            f"SELECT {SQL_MAC} k FROM items WHERE mac != '' GROUP BY k HAVING COUNT(*) > 1")}
        for it in items:
            it["duplicate"] = (bool(it["serial"]) and norm_serial(it["serial"]) in dup_serials) or \
                              (bool(it["mac"]) and norm_mac(it["mac"]) in dup_macs)
        return items

    def list_batches(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT b.*, COUNT(i.id) AS item_count FROM batches b LEFT JOIN items i ON i.batch_id = b.id"
            " GROUP BY b.id ORDER BY b.id DESC LIMIT 200"
        )]
