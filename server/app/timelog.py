"""Time on site and travel per project: start/stop timers or typed-in entries, plus kilometres driven.

One running timer per user (starting a new one stops the old one: nobody works two jobs at once,
whatever the timesheet says). Times are stored in UTC; `day` is the user's local date, sent by the
phone/browser, so a 23:30 job doesn't land on tomorrow's timesheet.
"""
import io
import re
from datetime import datetime, timedelta, timezone

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from .db import DB, now

SCHEMA = """
CREATE TABLE IF NOT EXISTS time_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    kind TEXT NOT NULL DEFAULT 'work',              -- work | travel
    user_id INTEGER, username TEXT NOT NULL DEFAULT '',
    day TEXT NOT NULL,                               -- YYYY-MM-DD, user's local date
    started_at TEXT NOT NULL DEFAULT '', ended_at TEXT NOT NULL DEFAULT '',   -- '' ended_at = running
    minutes INTEGER NOT NULL DEFAULT 0,
    km REAL NOT NULL DEFAULT 0, odo_start REAL, odo_end REAL,
    note TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_time_project ON time_entries(project_id);
CREATE INDEX IF NOT EXISTS idx_time_running ON time_entries(user_id, ended_at);
"""
KINDS = ("work", "travel")
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def _mins(start: str, end: str) -> int:
    a, b = datetime.fromisoformat(start), datetime.fromisoformat(end)
    return max(0, round((b - a).total_seconds() / 60))


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def when(at: str | None, floor: str = "") -> str:
    """The moment a phone says something happened (it was offline then), sanity-checked: at most a week back,
    never in the future, never before `floor` (a timer can't stop before it started). '' = now."""
    ts = now()
    if not at:
        return max(ts, floor) if floor else ts
    try:
        t = datetime.fromisoformat(at.replace("Z", "+00:00"))
    except ValueError as e:
        raise ValueError("Time must be ISO 8601, e.g. 2026-12-05T14:30:00Z") from e
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    t = t.astimezone(timezone.utc).replace(microsecond=0)
    cur = datetime.fromisoformat(ts)
    if t > cur:
        t = cur
    if t < cur - timedelta(days=7):
        raise ValueError("That time is more than a week ago. Add it as a typed-in entry instead.")
    out = t.isoformat()
    return max(out, floor) if floor else out


def fmt_hm(minutes: int) -> str:
    return f"{minutes // 60}h {minutes % 60:02d}m"


class TimeLog:
    def __init__(self, db: DB):
        self.db = db
        with db.lock:
            db.conn.executescript(SCHEMA)

    @property
    def c(self):
        return self.db.conn

    def _one(self, eid: int) -> dict | None:
        r = self.c.execute("SELECT * FROM time_entries WHERE id = ?", (eid,)).fetchone()
        return self._live(dict(r)) if r else None

    @staticmethod
    def _live(e: dict) -> dict:
        e["running"] = bool(e["started_at"]) and not e["ended_at"]
        if e["running"]:
            e["minutes"] = _mins(e["started_at"], now())
        return e

    def _check(self, kind: str | None, day: str | None, km, odo_start, odo_end) -> None:
        if kind is not None and kind not in KINDS:
            raise ValueError("kind must be work or travel")
        if day and not _DAY.fullmatch(day):
            raise ValueError("Date must look like 2026-12-31")
        for v in (km, odo_start, odo_end):
            if v is not None and (v < 0 or v > 10_000_000):
                raise ValueError("Kilometres must be between 0 and a very long road trip")
        if odo_start is not None and odo_end is not None and odo_end < odo_start:
            raise ValueError("Odometer at the end is lower than at the start. Time travel isn't billable.")

    # ------------------------------------------------------------ queries
    def entries(self, project_id: int) -> list[dict]:
        return [self._live(dict(r)) for r in self.c.execute(
            "SELECT * FROM time_entries WHERE project_id = ? ORDER BY day DESC, started_at DESC, id DESC", (project_id,))]

    def totals(self, entries: list[dict]) -> dict:
        t = {"work_minutes": 0, "travel_minutes": 0, "km": 0.0}
        for e in entries:
            t[f"{e['kind']}_minutes"] += e["minutes"]
            t["km"] += e["km"] or 0
        t["km"] = round(t["km"], 1)
        return t

    def running(self, user_id: int) -> dict | None:
        r = self.c.execute("SELECT id FROM time_entries WHERE user_id = ? AND started_at != '' AND ended_at = ''"
                           " ORDER BY id DESC LIMIT 1", (user_id,)).fetchone()
        return self._one(r[0]) if r else None

    # ------------------------------------------------------------ timers
    def start(self, project_id: int, kind: str, user_id: int, username: str, day: str = "",
              odo_start: float | None = None, source: str = "", at: str = "") -> dict:
        self._check(kind, day, None, odo_start, None)
        ts = when(at)
        stopped = self.running(user_id)
        if stopped:
            self.stop(stopped["id"], at=ts)
        with self.db.lock, self.c:
            eid = self.c.execute(
                "INSERT INTO time_entries(project_id, kind, user_id, username, day, started_at, odo_start, source,"
                " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (project_id, kind, user_id, username, day or _today(), ts, odo_start, source, ts, ts)).lastrowid
        e = self._one(eid)
        e["stopped"] = stopped["id"] if stopped else None
        return e

    def stop(self, eid: int, km: float | None = None, odo_end: float | None = None, note: str | None = None,
             at: str = "") -> dict:
        e = self._one(eid)
        if not e:
            raise KeyError("entry")
        if not e["running"]:
            raise ValueError("That timer isn't running")
        self._check(None, None, km, e["odo_start"], odo_end)
        if km is None and odo_end is not None and e["odo_start"] is not None:
            km = odo_end - e["odo_start"]
        ts = when(at, floor=e["started_at"])
        with self.db.lock, self.c:
            self.c.execute("UPDATE time_entries SET ended_at = ?, minutes = ?, km = ?, odo_end = ?, note = ?, updated_at = ?"
                           " WHERE id = ?", (ts, _mins(e["started_at"], ts), round(km or e["km"] or 0, 1), odo_end,
                                             e["note"] if note is None else note.strip(), ts, eid))
        return self._one(eid)

    # ------------------------------------------------------------ typed-in entries
    def add(self, project_id: int, kind: str, day: str, minutes: int, km: float, note: str,
            user_id: int, username: str, source: str = "") -> dict:
        self._check(kind, day, km, None, None)
        if minutes < 0 or minutes > 24 * 60:
            raise ValueError("Minutes must be between 0 and 1440 (24 hours)")
        if not minutes and not km:
            raise ValueError("Enter some time or some kilometres")
        ts = now()
        with self.db.lock, self.c:
            eid = self.c.execute(
                "INSERT INTO time_entries(project_id, kind, user_id, username, day, minutes, km, note, source,"
                " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (project_id, kind, user_id, username, day or _today(), minutes, round(km or 0, 1), note.strip(),
                 source, ts, ts)).lastrowid
        return self._one(eid)

    def edit(self, eid: int, f: dict) -> dict:
        e = self._one(eid)
        if not e:
            raise KeyError("entry")
        f = {k: v for k, v in f.items() if k in ("kind", "day", "minutes", "km", "note")}
        self._check(f.get("kind"), f.get("day"), f.get("km"), None, None)
        if "minutes" in f:
            if e["running"]:
                raise ValueError("Stop the timer before editing its time")
            if not 0 <= f["minutes"] <= 24 * 60:
                raise ValueError("Minutes must be between 0 and 1440 (24 hours)")
        if "note" in f:
            f["note"] = (f["note"] or "").strip()
        if f:
            f["updated_at"] = now()
            with self.db.lock, self.c:
                self.c.execute(f"UPDATE time_entries SET {', '.join(k + ' = ?' for k in f)} WHERE id = ?", (*f.values(), eid))
        return self._one(eid)

    def delete(self, eid: int) -> None:
        with self.db.lock, self.c:
            self.c.execute("DELETE FROM time_entries WHERE id = ?", (eid,))

    # ------------------------------------------------------------ export
    def xlsx(self, ctx: dict, entries: list[dict]) -> bytes:
        wb = Workbook()
        ws = wb.active
        ws.title = "Time & travel"
        head = ["Date", "Type", "Who", "Start (UTC)", "End (UTC)", "Minutes", "Hours", "Km", "Odometer start",
                "Odometer end", "Note"]
        ws.append([f"{ctx['client']} / {ctx['site']} / {ctx['project']}"])
        ws["A1"].font = Font(bold=True, size=13)
        ws.append([])
        ws.append(head)
        for cell in ws[3]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="1F2937")
        for e in sorted(entries, key=lambda e: (e["day"], e["started_at"], e["id"])):
            ws.append([e["day"], "Travel" if e["kind"] == "travel" else "On site", e["username"],
                       e["started_at"].replace("T", " ").replace("+00:00", ""),
                       "(running)" if e["running"] else e["ended_at"].replace("T", " ").replace("+00:00", ""),
                       e["minutes"], round(e["minutes"] / 60, 2), e["km"], e["odo_start"], e["odo_end"], e["note"]])
        t = self.totals(entries)
        ws.append([])
        for label, mins in (("Total on site", t["work_minutes"]), ("Total travel", t["travel_minutes"])):
            ws.append([label, "", "", "", "", mins, round(mins / 60, 2)])
            ws.cell(ws.max_row, 1).font = Font(bold=True)
        ws.append(["Total km", "", "", "", "", "", "", t["km"]])
        ws.cell(ws.max_row, 1).font = Font(bold=True)
        for col, w in zip("ABCDEFGHIJK", (12, 10, 14, 20, 20, 9, 8, 8, 14, 14, 40)):
            ws.column_dimensions[col].width = w
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()
