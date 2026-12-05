"""Clients > Sites > Projects > Rooms, and the photos that prove the work happened.

Folder layout under PHOTOS_DIR (human-browsable, matches what you show the client):

    <Client>/<Site>/<Project>/<Room>/<Client> - <Site> - <Project> - <Room> - Before - 001.jpg
    <Client>/<Site>/<Project>/Scan labels/<Client> - <Site> - <Project> - Labels - Batch 12 - 001.jpg
    _Unassigned/Scan labels/Labels - Batch 12 - 001.jpg          (scans with no project)

Rename a client/site/project/room and its files are moved + renamed to match.
"""
import re
import shutil
import sqlite3
from pathlib import Path

from .db import DB, now

SCHEMA = """
CREATE TABLE IF NOT EXISTS clients (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    notes TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sites (
    id INTEGER PRIMARY KEY AUTOINCREMENT, client_id INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
    name TEXT NOT NULL COLLATE NOCASE, address TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
    UNIQUE(client_id, name));
CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT, site_id INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
    name TEXT NOT NULL COLLATE NOCASE, status TEXT NOT NULL DEFAULT 'active', created_at TEXT NOT NULL,
    UNIQUE(site_id, name));
CREATE TABLE IF NOT EXISTS rooms (
    id INTEGER PRIMARY KEY AUTOINCREMENT, site_id INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
    name TEXT NOT NULL COLLATE NOCASE, created_at TEXT NOT NULL,
    UNIQUE(site_id, name));
CREATE TABLE IF NOT EXISTS photos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    phase TEXT NOT NULL,                       -- before | after | label
    project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
    room_id INTEGER REFERENCES rooms(id) ON DELETE SET NULL,
    batch_id INTEGER REFERENCES batches(id) ON DELETE SET NULL,
    seq INTEGER NOT NULL,
    path TEXT NOT NULL,                        -- relative to PHOTOS_DIR
    note TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    taken_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    room_id INTEGER REFERENCES rooms(id) ON DELETE SET NULL,
    text TEXT NOT NULL, source TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    room_id INTEGER REFERENCES rooms(id) ON DELETE SET NULL,
    title TEXT NOT NULL, details TEXT NOT NULL DEFAULT '',
    assignee TEXT NOT NULL DEFAULT '', due_date TEXT NOT NULL DEFAULT '',   -- YYYY-MM-DD or ''
    done INTEGER NOT NULL DEFAULT 0, done_at TEXT NOT NULL DEFAULT '', done_by TEXT NOT NULL DEFAULT '',
    photo_id INTEGER REFERENCES photos(id) ON DELETE SET NULL,            -- proof it happened
    source TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_tasks_project ON tasks(project_id, done);
CREATE TABLE IF NOT EXISTS task_templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    items TEXT NOT NULL DEFAULT '',                                          -- one task per line
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_notes_project ON notes(project_id);
CREATE INDEX IF NOT EXISTS idx_photos_project ON photos(project_id, room_id, phase);
CREATE INDEX IF NOT EXISTS idx_photos_batch ON photos(batch_id);
"""

DEFAULT_TEMPLATES = [
    ("AP install", "Before photos of each AP location\nMount AP and bracket\nRun and terminate cable, label both ends\n"
                   "Patch to switch port and record port\nScan AP serial/MAC labels\nConfirm AP online and on the right SSIDs\n"
                   "Ceiling tiles back, area cleaned\nAfter photos"),
    ("Switch swap", "Before photos of rack (front and back)\nBack up old switch config\nPhotograph and label every patch cable\n"
                    "Scan new switch serial/MAC\nRack new switch, move cables port-for-port\nLoad config, verify uplinks and VLANs\n"
                    "Test a sample of ports per VLAN\nCable management tidy-up\nAfter photos\nOld switch bagged and tagged"),
    ("Site survey", "Photos of every IDF/MDF\nNote rack space and power available\nCheck existing cabling and labels\n"
                    "Note ceiling type and access\nList client requests and quirks"),
]

PHASES = {"before": "Before", "after": "After", "during": "During", "label": "Labels"}
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


def clean(name: str) -> str:
    """Make a name safe as a folder/file name on Linux, Windows and SMB shares."""
    s = _BAD.sub("-", name or "").strip().strip(".")
    s = re.sub(r"\s+", " ", s)
    return s[:80] or "Unnamed"


class Sites:
    def __init__(self, db: DB, photos_dir: Path):
        self.db = db
        self.root = photos_dir
        self.root.mkdir(parents=True, exist_ok=True)
        fresh_templates = not self.c.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'task_templates'").fetchone()
        self.c.executescript(SCHEMA)
        if fresh_templates:   # starter templates once; deleting them later sticks
            for name, items in DEFAULT_TEMPLATES:
                self.save_template(None, name, items)
        cols = {r["name"] for r in self.c.execute("PRAGMA table_info(batches)")}
        if "project_id" not in cols:
            self.c.execute("ALTER TABLE batches ADD COLUMN project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL")
            self.c.execute("ALTER TABLE batches ADD COLUMN room_id INTEGER REFERENCES rooms(id) ON DELETE SET NULL")
        cols = {r["name"] for r in self.c.execute("PRAGMA table_info(photos)")}
        if "marked_up" not in cols:
            self.c.execute("ALTER TABLE photos ADD COLUMN marked_up INTEGER NOT NULL DEFAULT 0")
        cols = {r["name"] for r in self.c.execute("PRAGMA table_info(items)")}
        if "room_id" not in cols:
            self.c.execute("ALTER TABLE items ADD COLUMN project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL")
            self.c.execute("ALTER TABLE items ADD COLUMN room_id INTEGER REFERENCES rooms(id) ON DELETE SET NULL")
        self.c.commit()

    @property
    def c(self):
        return self.db.conn

    # ------------------------------------------------------------ tree
    def tree(self) -> list[dict]:
        clients = [dict(r) for r in self.c.execute("SELECT * FROM clients ORDER BY name")]
        sites = [dict(r) for r in self.c.execute("SELECT * FROM sites ORDER BY name")]
        projects = [dict(r) for r in self.c.execute(
            "SELECT p.*, (SELECT COUNT(*) FROM photos ph WHERE ph.project_id = p.id) AS photo_count,"
            " (SELECT COUNT(*) FROM tasks t WHERE t.project_id = p.id AND t.done = 0) AS open_tasks"
            " FROM projects p ORDER BY p.created_at DESC")]
        rooms = [dict(r) for r in self.c.execute("SELECT * FROM rooms ORDER BY name")]
        for s in sites:
            s["projects"] = [p for p in projects if p["site_id"] == s["id"]]
            s["rooms"] = [r for r in rooms if r["site_id"] == s["id"]]
        for cl in clients:
            cl["sites"] = [s for s in sites if s["client_id"] == cl["id"]]
        return clients

    def _one(self, sql: str, *args) -> dict | None:
        r = self.c.execute(sql, args).fetchone()
        return dict(r) if r else None

    def project_ctx(self, project_id: int) -> dict | None:
        return self._one(
            "SELECT p.id AS project_id, p.name AS project, s.id AS site_id, s.name AS site, s.address,"
            " c.id AS client_id, c.name AS client FROM projects p JOIN sites s ON s.id = p.site_id"
            " JOIN clients c ON c.id = s.client_id WHERE p.id = ?", project_id)

    # ------------------------------------------------------------ create / rename / delete
    def create(self, kind: str, name: str, parent_id: int | None = None, extra: str = "") -> dict:
        name = (name or "").strip()
        if not name:
            raise ValueError("Name is required")
        ts = now()
        with self.db.lock, self.c:
            try:
                if kind == "client":
                    cur = self.c.execute("INSERT INTO clients(name, notes, created_at) VALUES (?,?,?)", (name, extra, ts))
                elif kind == "site":
                    cur = self.c.execute("INSERT INTO sites(client_id, name, address, created_at) VALUES (?,?,?,?)",
                                         (parent_id, name, extra, ts))
                elif kind == "project":
                    cur = self.c.execute("INSERT INTO projects(site_id, name, created_at) VALUES (?,?,?)", (parent_id, name, ts))
                elif kind == "room":
                    cur = self.c.execute("INSERT INTO rooms(site_id, name, created_at) VALUES (?,?,?)", (parent_id, name, ts))
                else:
                    raise ValueError("Unknown kind")
            except sqlite3.IntegrityError as e:
                if "UNIQUE" in str(e):
                    raise ValueError(f"A {kind} called '{name}' already exists there") from e
                raise ValueError(f"Parent for {kind} not found") from e
        return self._one(f"SELECT * FROM {kind}s WHERE id = ?", cur.lastrowid)

    def rename(self, kind: str, obj_id: int, name: str, extra: str | None = None, status: str | None = None) -> dict:
        name = (name or "").strip()
        if not name:
            raise ValueError("Name is required")
        table = {"client": "clients", "site": "sites", "project": "projects", "room": "rooms"}[kind]
        sets, args = ["name = ?"], [name]
        if extra is not None and kind in ("client", "site"):
            sets.append("notes = ?" if kind == "client" else "address = ?")
            args.append(extra)
        if status is not None and kind == "project":
            sets.append("status = ?")
            args.append(status)
        with self.db.lock, self.c:
            try:
                cur = self.c.execute(f"UPDATE {table} SET {', '.join(sets)} WHERE id = ?", (*args, obj_id))
            except sqlite3.IntegrityError as e:
                raise ValueError(f"A {kind} called '{name}' already exists there") from e
        if not cur.rowcount:
            raise KeyError(kind)
        self.relocate_all()
        return self._one(f"SELECT * FROM {table} WHERE id = ?", obj_id)

    def delete(self, kind: str, obj_id: int) -> None:
        """Delete the record. Photos are NOT deleted from disk; they move to _Orphaned so nothing is lost."""
        table = {"client": "clients", "site": "sites", "project": "projects", "room": "rooms"}[kind]
        with self.db.lock, self.c:
            self.c.execute(f"DELETE FROM {table} WHERE id = ?", (obj_id,))
        self.relocate_all()

    # ------------------------------------------------------------ photos
    def _names(self, project_id: int | None, room_id: int | None) -> tuple[list[str], list[str]]:
        """(folder parts, filename prefix parts) for a project/room."""
        ctx = self.project_ctx(project_id) if project_id else None
        room = self._one("SELECT * FROM rooms WHERE id = ?", room_id) if room_id else None
        if not ctx:
            return ["_Unassigned"], []
        base = [clean(ctx["client"]), clean(ctx["site"]), clean(ctx["project"])]
        if room:
            return base + [clean(room["name"])], base + [clean(room["name"])]
        return base, base

    def target_path(self, p: dict) -> str:
        folder, prefix = self._names(p["project_id"], p["room_id"])
        phase = PHASES.get(p["phase"], p["phase"].title())
        if p["phase"] == "label":
            folder = folder[:3] + ["Scan labels"] if folder[0] != "_Unassigned" else ["_Unassigned", "Scan labels"]
            prefix = prefix[:3]
            parts = prefix + [phase] + ([f"Batch {p['batch_id']}"] if p.get("batch_id") else [])
        else:
            if folder[0] == "_Unassigned":
                folder = ["_Orphaned"]
            parts = prefix + [phase]
        name = " - ".join(parts + [f"{p['seq']:03d}"]) + ".jpg"
        return str(Path(*folder) / name)

    def next_seq(self, phase: str, project_id, room_id, batch_id) -> int:
        if phase == "label":
            r = self.c.execute("SELECT MAX(seq) FROM photos WHERE phase='label' AND batch_id IS ?", (batch_id,)).fetchone()
        else:
            r = self.c.execute("SELECT MAX(seq) FROM photos WHERE phase=? AND project_id IS ? AND room_id IS ?",
                               (phase, project_id, room_id)).fetchone()
        return (r[0] or 0) + 1

    def add_photo(self, data: bytes, phase: str, project_id: int | None, room_id: int | None,
                  batch_id: int | None = None, note: str = "", source: str = "", taken_at: str = "") -> dict:
        if phase not in PHASES:
            raise ValueError(f"phase must be one of {', '.join(PHASES)}")
        if project_id and not self.project_ctx(project_id):
            raise ValueError("Unknown project")
        if room_id:
            room = self._one("SELECT * FROM rooms WHERE id = ?", room_id)
            ctx = self.project_ctx(project_id) if project_id else None
            if not room or (ctx and room["site_id"] != ctx["site_id"]):
                raise ValueError("Room doesn't belong to that project's site")
        with self.db.lock:
            seq = self.next_seq(phase, project_id, room_id, batch_id)
            rec = {"phase": phase, "project_id": project_id, "room_id": room_id, "batch_id": batch_id, "seq": seq}
            rel = self.target_path(rec)
            dest = self.root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            while dest.exists():  # never overwrite somebody's evidence
                seq += 1
                rec["seq"] = seq
                rel = self.target_path(rec)
                dest = self.root / rel
            dest.write_bytes(data)
            with self.c:
                cur = self.c.execute(
                    "INSERT INTO photos(phase, project_id, room_id, batch_id, seq, path, note, source, taken_at, created_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (phase, project_id, room_id, batch_id, seq, rel, note, source, taken_at or now(), now()))
        return self.photo(cur.lastrowid)

    def photo(self, photo_id: int) -> dict | None:
        p = self._one("SELECT * FROM photos WHERE id = ?", photo_id)
        if p:
            p["filename"] = Path(p["path"]).name
        return p

    def photos(self, project_id: int | None = None, batch_id: int | None = None) -> list[dict]:
        if batch_id is not None:
            rows = self.c.execute("SELECT * FROM photos WHERE batch_id = ? ORDER BY seq", (batch_id,))
        else:
            rows = self.c.execute("SELECT * FROM photos WHERE project_id IS ? ORDER BY room_id, phase, seq", (project_id,))
        out = []
        for r in rows:
            d = dict(r)
            d["filename"] = Path(d["path"]).name
            out.append(d)
        return out

    def delete_photo(self, photo_id: int) -> bool:
        p = self.photo(photo_id)
        if not p:
            return False
        trash = self.root / "_Deleted" / p["filename"]
        trash.parent.mkdir(parents=True, exist_ok=True)
        src = self.root / p["path"]
        if src.exists():
            shutil.move(str(src), str(trash))
        orig = self.original_path(photo_id)
        if orig.exists():
            shutil.move(str(orig), str(trash.with_name(trash.stem + " (original)" + trash.suffix)))
        with self.db.lock, self.c:
            self.c.execute("DELETE FROM photos WHERE id = ?", (photo_id,))
        return True

    # ------------------------------------------------------------ markup (arrows/circles drawn on a photo)
    def original_path(self, photo_id: int) -> Path:
        """Unmarked original, keyed by id so renames never orphan it."""
        return self.root / "_Originals" / f"{photo_id}.jpg"

    def set_markup(self, photo_id: int, jpeg: bytes) -> dict:
        """Replace the photo with the marked-up version; the first original is kept for 'undo markup'."""
        p = self.photo(photo_id)
        if not p:
            raise KeyError("photo")
        cur = self.root / p["path"]
        orig = self.original_path(photo_id)
        if not orig.exists():
            orig.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(cur, orig)
        tmp = cur.with_suffix(".part")
        tmp.write_bytes(jpeg)
        tmp.replace(cur)
        with self.db.lock, self.c:
            self.c.execute("UPDATE photos SET marked_up = 1 WHERE id = ?", (photo_id,))
        return self.photo(photo_id)

    def clear_markup(self, photo_id: int) -> dict:
        p = self.photo(photo_id)
        if not p:
            raise KeyError("photo")
        orig = self.original_path(photo_id)
        if orig.exists():
            shutil.move(str(orig), str(self.root / p["path"]))
            (self.root / p["path"]).touch()   # new mtime: thumbs + SharePoint notice the change
        with self.db.lock, self.c:
            self.c.execute("UPDATE photos SET marked_up = 0 WHERE id = ?", (photo_id,))
        return self.photo(photo_id)

    def relocate_all(self) -> int:
        """After renames/deletes, move files so folders and names match the DB again."""
        moved = 0
        with self.db.lock:
            for r in self.c.execute("SELECT * FROM photos").fetchall():
                p = dict(r)
                want = self.target_path(p)
                if want == p["path"]:
                    continue
                src, dst = self.root / p["path"], self.root / want
                if dst.exists():
                    continue
                if src.exists():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(src), str(dst))
                self.c.execute("UPDATE photos SET path = ? WHERE id = ?", (want, p["id"]))
                moved += 1
            self.c.commit()
        self._prune_empty_dirs()
        return moved

    def _prune_empty_dirs(self):
        for d in sorted((p for p in self.root.rglob("*") if p.is_dir()), key=lambda x: len(x.parts), reverse=True):
            try:
                d.rmdir()
            except OSError:
                pass

    # ------------------------------------------------------------ notes
    def notes(self, project_id: int) -> list[dict]:
        return [dict(r) for r in self.c.execute(
            "SELECT * FROM notes WHERE project_id = ? ORDER BY updated_at DESC, id DESC", (project_id,))]

    def save_note(self, note_id: int | None, project_id: int, room_id: int | None, text: str, source: str) -> dict:
        text = (text or "").strip()
        if not text:
            raise ValueError("Note is empty")
        ctx = self.project_ctx(project_id)
        if not ctx:
            raise ValueError("Unknown project")
        if room_id:
            room = self._one("SELECT * FROM rooms WHERE id = ?", room_id)
            if not room or room["site_id"] != ctx["site_id"]:
                raise ValueError("Room doesn't belong to that project's site")
        ts = now()
        with self.db.lock, self.c:
            if note_id:
                cur = self.c.execute("UPDATE notes SET text = ?, room_id = ?, project_id = ?, updated_at = ? WHERE id = ?",
                                     (text, room_id, project_id, ts, note_id))
                if not cur.rowcount:
                    raise KeyError("note")
            else:
                cur = self.c.execute("INSERT INTO notes(project_id, room_id, text, source, created_at, updated_at)"
                                     " VALUES (?,?,?,?,?,?)", (project_id, room_id, text, source, ts, ts))
                note_id = cur.lastrowid
        return self._one("SELECT * FROM notes WHERE id = ?", note_id)

    def delete_note(self, note_id: int) -> None:
        with self.db.lock, self.c:
            self.c.execute("DELETE FROM notes WHERE id = ?", (note_id,))

    # ------------------------------------------------------------ tasks
    TASK_FIELDS = ("title", "details", "assignee", "due_date", "room_id", "done", "photo_id")

    def tasks(self, project_id: int) -> list[dict]:
        """Open first (soonest due first, undated last), then done (most recent first)."""
        rows = [dict(r) for r in self.c.execute("SELECT * FROM tasks WHERE project_id = ?", (project_id,))]
        open_ = sorted((t for t in rows if not t["done"]), key=lambda t: (t["due_date"] or "9999", t["id"]))
        done = sorted((t for t in rows if t["done"]), key=lambda t: (t["done_at"], t["id"]), reverse=True)
        return open_ + done

    def task(self, task_id: int) -> dict | None:
        return self._one("SELECT * FROM tasks WHERE id = ?", task_id)

    def _check_task(self, project_id: int, f: dict) -> None:
        ctx = self.project_ctx(project_id)
        if not ctx:
            raise ValueError("Unknown project")
        if f.get("room_id"):
            room = self._one("SELECT site_id FROM rooms WHERE id = ?", f["room_id"])
            if not room or room["site_id"] != ctx["site_id"]:
                raise ValueError("Room doesn't belong to that project's site")
        if f.get("photo_id"):
            ph = self._one("SELECT project_id FROM photos WHERE id = ?", f["photo_id"])
            if not ph or ph["project_id"] != project_id:
                raise ValueError("That photo isn't from this project")
        d = f.get("due_date")
        if d and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
            raise ValueError("Due date must look like 2026-12-31")
        if "title" in f and not (f["title"] or "").strip():
            raise ValueError("A task needs a title")

    def add_task(self, project_id: int, f: dict, who: str) -> dict:
        f = {k: v for k, v in f.items() if k in self.TASK_FIELDS}
        f["title"] = (f.get("title") or "").strip()
        self._check_task(project_id, f)
        ts = now()
        done = 1 if f.get("done") else 0
        with self.db.lock, self.c:
            cur = self.c.execute(
                "INSERT INTO tasks(project_id, room_id, title, details, assignee, due_date, done, done_at, done_by,"
                " photo_id, source, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (project_id, f.get("room_id") or None, f["title"], (f.get("details") or "").strip(),
                 (f.get("assignee") or "").strip(), f.get("due_date") or "", done, ts if done else "",
                 who if done else "", f.get("photo_id") or None, who, ts, ts))
        return self.task(cur.lastrowid)

    def update_task(self, task_id: int, f: dict, who: str) -> dict:
        t = self.task(task_id)
        if not t:
            raise KeyError("task")
        f = {k: v for k, v in f.items() if k in self.TASK_FIELDS}
        for k in ("title", "details", "assignee"):
            if k in f:
                f[k] = (f[k] or "").strip()
        for k in ("room_id", "photo_id"):
            if k in f and not f[k]:
                f[k] = None
        if "due_date" in f:
            f["due_date"] = f["due_date"] or ""
        self._check_task(t["project_id"], f)
        if "done" in f:
            f["done"] = 1 if f["done"] else 0
            if f["done"] and not t["done"]:
                f["done_at"], f["done_by"] = now(), who
            elif not f["done"]:
                f["done_at"] = f["done_by"] = ""
        if f:
            f["updated_at"] = now()
            with self.db.lock, self.c:
                self.c.execute(f"UPDATE tasks SET {', '.join(k + ' = ?' for k in f)} WHERE id = ?", (*f.values(), task_id))
        return self.task(task_id)

    def delete_task(self, task_id: int) -> None:
        with self.db.lock, self.c:
            self.c.execute("DELETE FROM tasks WHERE id = ?", (task_id,))

    # ------------------------------------------------------------ task templates
    @staticmethod
    def _lines(items: str) -> list[str]:
        return [x.strip(" \t-*•☐") for x in (items or "").splitlines() if x.strip(" \t-*•☐")]

    def templates(self) -> list[dict]:
        out = [dict(r) for r in self.c.execute("SELECT * FROM task_templates ORDER BY name")]
        for t in out:
            t["tasks"] = self._lines(t["items"])
        return out

    def save_template(self, tid: int | None, name: str, items: str) -> dict:
        name = (name or "").strip()
        lines = self._lines(items)
        if not name:
            raise ValueError("Give the template a name")
        if not lines:
            raise ValueError("Add at least one task (one per line)")
        if len(lines) > 200:
            raise ValueError("200 tasks max per template. That's a project, not a checklist.")
        ts = now()
        try:
            with self.db.lock, self.c:
                if tid:
                    cur = self.c.execute("UPDATE task_templates SET name = ?, items = ?, updated_at = ? WHERE id = ?",
                                         (name, "\n".join(lines), ts, tid))
                    if not cur.rowcount:
                        raise KeyError("template")
                else:
                    tid = self.c.execute("INSERT INTO task_templates(name, items, created_at, updated_at) VALUES (?,?,?,?)",
                                         (name, "\n".join(lines), ts, ts)).lastrowid
        except sqlite3.IntegrityError as e:
            raise ValueError(f"A template called {name!r} already exists") from e
        t = self._one("SELECT * FROM task_templates WHERE id = ?", tid)
        t["tasks"] = self._lines(t["items"])
        return t

    def delete_template(self, tid: int) -> None:
        with self.db.lock, self.c:
            self.c.execute("DELETE FROM task_templates WHERE id = ?", (tid,))

    def apply_template(self, tid: int, project_id: int, room_id: int | None, who: str) -> dict:
        t = self._one("SELECT * FROM task_templates WHERE id = ?", tid)
        if not t:
            raise KeyError("template")
        have = {(x["title"].lower(), x["room_id"]) for x in self.tasks(project_id)}
        added = skipped = 0
        for title in self._lines(t["items"]):
            if (title.lower(), room_id or None) in have:
                skipped += 1
                continue
            self.add_task(project_id, {"title": title, "room_id": room_id}, who)
            added += 1
        return {"added": added, "skipped": skipped, "template": t["name"]}
