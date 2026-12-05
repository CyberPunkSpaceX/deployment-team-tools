"""Admin account: username + scrypt-hashed password in SQLite.

Fresh install = admin / admin with must_change set. Until the password is changed,
the app is a locked door with a "change password" sign on it: every page and API
(including the phone API) refuses to work.
"""
import hashlib
import hmac
import secrets

from .db import DB, now

SCHEMA = """
CREATE TABLE IF NOT EXISTS admin (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    username TEXT NOT NULL,
    pw_hash TEXT NOT NULL,
    must_change INTEGER NOT NULL DEFAULT 1,
    changed_at TEXT NOT NULL
);
"""
DEFAULT_USER = "admin"
DEFAULT_PASSWORD = "admin"
MIN_LEN = 10


def hash_pw(pw: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${h.hex()}"


def check_pw(pw: str, stored: str) -> bool:
    try:
        _, salt, h = stored.split("$")
        calc = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1, dklen=32)
        return hmac.compare_digest(calc.hex(), h)
    except (ValueError, TypeError):
        return False


class Auth:
    def __init__(self, db: DB):
        self.db = db
        db.conn.executescript(SCHEMA)
        if not db.conn.execute("SELECT 1 FROM admin WHERE id = 1").fetchone():
            with db.lock, db.conn:
                db.conn.execute("INSERT INTO admin(id, username, pw_hash, must_change, changed_at) VALUES (1,?,?,1,?)",
                                (DEFAULT_USER, hash_pw(DEFAULT_PASSWORD), now()))

    def row(self) -> dict:
        return dict(self.db.conn.execute("SELECT * FROM admin WHERE id = 1").fetchone())

    @property
    def must_change(self) -> bool:
        return bool(self.row()["must_change"])

    @property
    def version(self) -> str:
        """Changes whenever the password does; sessions from before a change are void."""
        return self.row()["changed_at"]

    def verify(self, username: str, password: str) -> bool:
        r = self.row()
        ok_user = hmac.compare_digest(username.strip().lower().encode(), r["username"].lower().encode())
        return check_pw(password, r["pw_hash"]) and ok_user

    def change(self, current: str, new: str, confirm: str) -> str | None:
        """Returns an error message, or None on success."""
        r = self.row()
        if not check_pw(current, r["pw_hash"]):
            return "Current password is wrong."
        if new != confirm:
            return "The new passwords don't match."
        if len(new) < MIN_LEN:
            return f"Use at least {MIN_LEN} characters. Longer is better; a sentence works."
        if new.lower() in {"admin", "password", "changeme", r["username"].lower()} or new == current:
            return "Nice try. Pick something that isn't the old password or an obvious one."
        with self.db.lock, self.db.conn:
            self.db.conn.execute("UPDATE admin SET pw_hash = ?, must_change = 0, changed_at = ? WHERE id = 1",
                                 (hash_pw(new), now() + "." + secrets.token_hex(4)))
        return None
