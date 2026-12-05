"""Client sign-off: the client signs on a phone or tablet, and the signature lands in the report.

The newest sign-off for a project is the one the report shows; older ones stay as history
(the client signed, then you found one more cable: re-sign, nothing is lost).
"""
import base64

from .db import DB, now
from .media import clean_signature

SCHEMA = """
CREATE TABLE IF NOT EXISTS signoffs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', comment TEXT NOT NULL DEFAULT '',
    png BLOB NOT NULL,
    taken_by TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT '',
    signed_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_signoffs_project ON signoffs(project_id, id);
"""
MAX_PNG = 2_000_000


def decode_image(s: str) -> bytes:
    """Accepts a data: URI or bare base64."""
    if "," in s and s.lstrip().startswith("data:"):
        s = s.split(",", 1)[1]
    try:
        raw = base64.b64decode(s, validate=False)
    except ValueError as e:
        raise ValueError("Signature isn't valid base64") from e
    if not raw or len(raw) > MAX_PNG:
        raise ValueError("Signature image is empty or too large")
    try:
        return clean_signature(raw)
    except Exception as e:  # noqa: BLE001 - Pillow raises many things
        raise ValueError("Signature isn't an image") from e


class SignOffs:
    def __init__(self, db: DB):
        self.db = db
        with db.lock:
            db.conn.executescript(SCHEMA)

    @staticmethod
    def _pub(r) -> dict:
        d = dict(r)
        d.pop("png", None)
        d["image"] = f"/api/v1/signoffs/{d['id']}.png"
        return d

    def list(self, project_id: int) -> list[dict]:
        return [self._pub(r) for r in self.db.conn.execute(
            "SELECT * FROM signoffs WHERE project_id = ? ORDER BY id DESC", (project_id,))]

    def latest(self, project_id: int) -> dict | None:
        r = self.db.conn.execute("SELECT * FROM signoffs WHERE project_id = ? ORDER BY id DESC LIMIT 1",
                                 (project_id,)).fetchone()
        return dict(r) if r else None

    def get(self, sid: int) -> dict | None:
        r = self.db.conn.execute("SELECT * FROM signoffs WHERE id = ?", (sid,)).fetchone()
        return dict(r) if r else None

    def add(self, project_id: int, name: str, title: str, comment: str, image: str, taken_by: str, source: str) -> dict:
        name = (name or "").strip()
        if not name:
            raise ValueError("Who is signing? Type the client's name.")
        png = decode_image(image or "")
        with self.db.lock, self.db.conn:
            sid = self.db.conn.execute(
                "INSERT INTO signoffs(project_id, name, title, comment, png, taken_by, source, signed_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (project_id, name, (title or "").strip(), (comment or "").strip(), png, taken_by, source, now())).lastrowid
        return self._pub(self.db.conn.execute("SELECT * FROM signoffs WHERE id = ?", (sid,)).fetchone())

    def delete(self, sid: int) -> None:
        with self.db.lock, self.db.conn:
            self.db.conn.execute("DELETE FROM signoffs WHERE id = ?", (sid,))
