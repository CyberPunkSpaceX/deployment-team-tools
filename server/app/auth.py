"""Users, roles, per-phone tokens and who-can-see-what.

Roles:
  admin     sees and manages everything (users, phones, clients, sites, projects).
  deployer  sees only the clients and projects assigned on their profile.
            Client access = every site/project under that client. Project access = just that project.

Fresh install = user admin / admin with must_change set. Until a user changes their
password, that user can't do anything except change it (web, API and phone alike).
"""
import hashlib
import hmac
import secrets
from dataclasses import dataclass

from .db import DB, now

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL CHECK (role IN ('admin', 'deployer')),
    pw_hash TEXT NOT NULL,
    must_change INTEGER NOT NULL DEFAULT 1,
    changed_at TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS user_clients (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    client_id INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
    PRIMARY KEY (user_id, client_id));
CREATE TABLE IF NOT EXISTS user_projects (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    PRIMARY KEY (user_id, project_id));
CREATE TABLE IF NOT EXISTS devices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    last_seen TEXT NOT NULL DEFAULT '',
    revoked INTEGER NOT NULL DEFAULT 0);
"""
MIN_LEN = 10
ROLES = ("admin", "deployer")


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


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def password_problem(new: str, confirm: str, username: str, current: str | None = None) -> str | None:
    if new != confirm:
        return "The new passwords don't match."
    if len(new) < MIN_LEN:
        return f"Use at least {MIN_LEN} characters. Longer is better; a sentence works."
    if new.lower() in {"admin", "password", "changeme", "deployer", username.lower()} or (current and new == current):
        return "Nice try. Pick something that isn't the old password or an obvious one."
    return None


@dataclass
class Principal:
    user_id: int
    username: str
    role: str
    must_change: bool
    device_id: int | None = None

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


class Auth:
    def __init__(self, db: DB):
        self.db = db
        c = db.conn
        c.executescript(SCHEMA)
        if not c.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            # Upgrade path from the single-admin version, else a brand new admin/admin.
            old = None
            if c.execute("SELECT name FROM sqlite_master WHERE name = 'admin'").fetchone():
                old = c.execute("SELECT * FROM admin WHERE id = 1").fetchone()
            with db.lock, c:
                if old:
                    c.execute("INSERT INTO users(username, role, pw_hash, must_change, changed_at, created_at)"
                              " VALUES (?, 'admin', ?, ?, ?, ?)",
                              (old["username"], old["pw_hash"], old["must_change"], old["changed_at"], now()))
                else:
                    c.execute("INSERT INTO users(username, role, pw_hash, must_change, changed_at, created_at)"
                              " VALUES ('admin', 'admin', ?, 1, ?, ?)", (hash_pw("admin"), now(), now()))
        cols = {r["name"] for r in c.execute("PRAGMA table_info(batches)")}
        if "user_id" not in cols:
            c.execute("ALTER TABLE batches ADD COLUMN user_id INTEGER REFERENCES users(id) ON DELETE SET NULL")
            c.commit()
        if "app_version" not in {r["name"] for r in c.execute("PRAGMA table_info(devices)")}:
            c.execute("ALTER TABLE devices ADD COLUMN app_version TEXT NOT NULL DEFAULT ''")
            c.commit()

    # ------------------------------------------------------------ users
    def user(self, user_id: int) -> dict | None:
        r = self.db.conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return dict(r) if r else None

    def principal(self, user_id: int, device_id: int | None = None) -> Principal | None:
        u = self.user(user_id)
        if not u or not u["active"]:
            return None
        return Principal(u["id"], u["username"], u["role"], bool(u["must_change"]), device_id)

    def login(self, username: str, password: str) -> dict | None:
        r = self.db.conn.execute("SELECT * FROM users WHERE username = ? AND active = 1", (username.strip(),)).fetchone()
        if r and check_pw(password, r["pw_hash"]):
            return dict(r)
        return None

    def change_password(self, user_id: int, current: str, new: str, confirm: str) -> str | None:
        u = self.user(user_id)
        if not u or not check_pw(current, u["pw_hash"]):
            return "Current password is wrong."
        err = password_problem(new, confirm, u["username"], current)
        if err:
            return err
        self._set_pw(user_id, new, must_change=False)
        return None

    def _set_pw(self, user_id: int, pw: str, must_change: bool):
        with self.db.lock, self.db.conn:
            self.db.conn.execute("UPDATE users SET pw_hash = ?, must_change = ?, changed_at = ? WHERE id = ?",
                                 (hash_pw(pw), int(must_change), now() + "." + secrets.token_hex(4), user_id))

    def list_users(self) -> list[dict]:
        c = self.db.conn
        users = [dict(r) for r in c.execute(
            "SELECT id, username, display_name, role, must_change, active, created_at FROM users ORDER BY username")]
        for u in users:
            u["client_ids"] = [r[0] for r in c.execute("SELECT client_id FROM user_clients WHERE user_id = ?", (u["id"],))]
            u["project_ids"] = [r[0] for r in c.execute("SELECT project_id FROM user_projects WHERE user_id = ?", (u["id"],))]
        return users

    def create_user(self, username: str, display_name: str, role: str, temp_password: str) -> dict:
        username = username.strip()
        if not username or not username.replace(".", "").replace("-", "").replace("_", "").isalnum():
            raise ValueError("Username: letters, digits, . - _ only")
        if role not in ROLES:
            raise ValueError("Role must be admin or deployer")
        if len(temp_password) < 8:
            raise ValueError("Temporary password needs 8+ characters (they'll be forced to change it)")
        try:
            with self.db.lock, self.db.conn:
                cur = self.db.conn.execute(
                    "INSERT INTO users(username, display_name, role, pw_hash, must_change, changed_at, created_at)"
                    " VALUES (?,?,?,?,1,?,?)", (username, display_name.strip(), role, hash_pw(temp_password), now(), now()))
        except Exception as e:  # sqlite3.IntegrityError
            raise ValueError(f"User '{username}' already exists") from e
        return self.user(cur.lastrowid)

    def update_user(self, user_id: int, *, role: str | None = None, display_name: str | None = None,
                    active: bool | None = None, client_ids: list[int] | None = None,
                    project_ids: list[int] | None = None, reset_password: str | None = None) -> dict:
        u = self.user(user_id)
        if not u:
            raise KeyError("user")
        c = self.db.conn
        if (role and role != "admin" or active is False) and u["role"] == "admin" and u["active"]:
            admins = c.execute("SELECT COUNT(*) FROM users WHERE role = 'admin' AND active = 1").fetchone()[0]
            if admins <= 1:
                raise ValueError("That's the last admin. Make someone else admin first, or you'll lock yourselves out.")
        if role is not None and role not in ROLES:
            raise ValueError("Role must be admin or deployer")
        with self.db.lock, c:
            if role is not None:
                c.execute("UPDATE users SET role = ? WHERE id = ?", (role, user_id))
            if display_name is not None:
                c.execute("UPDATE users SET display_name = ? WHERE id = ?", (display_name.strip(), user_id))
            if active is not None:
                c.execute("UPDATE users SET active = ? WHERE id = ?", (int(active), user_id))
                if not active:
                    c.execute("UPDATE devices SET revoked = 1 WHERE user_id = ?", (user_id,))
            if client_ids is not None:
                c.execute("DELETE FROM user_clients WHERE user_id = ?", (user_id,))
                c.executemany("INSERT OR IGNORE INTO user_clients(user_id, client_id) VALUES (?,?)",
                              [(user_id, cid) for cid in client_ids])
            if project_ids is not None:
                c.execute("DELETE FROM user_projects WHERE user_id = ?", (user_id,))
                c.executemany("INSERT OR IGNORE INTO user_projects(user_id, project_id) VALUES (?,?)",
                              [(user_id, pid) for pid in project_ids])
        if reset_password:
            if len(reset_password) < 8:
                raise ValueError("Temporary password needs 8+ characters")
            self._set_pw(user_id, reset_password, must_change=True)
        return self.user(user_id)

    # ------------------------------------------------------------ phones
    def pair_device(self, user_id: int, name: str) -> tuple[dict, str]:
        token = secrets.token_urlsafe(32)
        with self.db.lock, self.db.conn:
            cur = self.db.conn.execute("INSERT INTO devices(user_id, name, token_hash, created_at) VALUES (?,?,?,?)",
                                       (user_id, name.strip() or "Phone", _token_hash(token), now()))
        return self.device(cur.lastrowid), token

    def device(self, device_id: int) -> dict | None:
        r = self.db.conn.execute(
            "SELECT d.id, d.user_id, d.name, d.created_at, d.last_seen, d.revoked, u.username"
            " FROM devices d JOIN users u ON u.id = d.user_id WHERE d.id = ?", (device_id,)).fetchone()
        return dict(r) if r else None

    def list_devices(self, user_id: int | None = None) -> list[dict]:
        sql = ("SELECT d.id, d.user_id, d.name, d.created_at, d.last_seen, d.revoked, d.app_version, u.username"
               " FROM devices d JOIN users u ON u.id = d.user_id")
        args: tuple = ()
        if user_id is not None:
            sql += " WHERE d.user_id = ?"
            args = (user_id,)
        return [dict(r) for r in self.db.conn.execute(sql + " ORDER BY d.revoked, d.created_at DESC", args)]

    def revoke_device(self, device_id: int):
        with self.db.lock, self.db.conn:
            self.db.conn.execute("UPDATE devices SET revoked = 1 WHERE id = ?", (device_id,))

    def note_app_version(self, device_id: int, version: str):
        v = (version or "").strip()[:32]
        if v:
            with self.db.lock, self.db.conn:
                self.db.conn.execute("UPDATE devices SET app_version = ? WHERE id = ? AND app_version != ?", (v, device_id, v))

    def from_token(self, token: str) -> Principal | None:
        if not token:
            return None
        r = self.db.conn.execute("SELECT * FROM devices WHERE token_hash = ? AND revoked = 0",
                                 (_token_hash(token),)).fetchone()
        if not r:
            return None
        ts = now()
        if r["last_seen"][:16] != ts[:16]:  # don't write on every request
            with self.db.lock, self.db.conn:
                self.db.conn.execute("UPDATE devices SET last_seen = ? WHERE id = ?", (ts, r["id"]))
        return self.principal(r["user_id"], r["id"])

    # ------------------------------------------------------------ access
    def allowed_projects(self, p: Principal) -> set[int] | None:
        """None = everything (admin). Otherwise the project ids this deployer may touch."""
        if p.is_admin:
            return None
        c = self.db.conn
        ids = {r[0] for r in c.execute("SELECT project_id FROM user_projects WHERE user_id = ?", (p.user_id,))}
        ids |= {r[0] for r in c.execute(
            "SELECT pr.id FROM projects pr JOIN sites s ON s.id = pr.site_id"
            " JOIN user_clients uc ON uc.client_id = s.client_id WHERE uc.user_id = ?", (p.user_id,))}
        return ids

    def allowed_clients_full(self, p: Principal) -> set[int] | None:
        """Clients where this user has whole-client access (may create projects there)."""
        if p.is_admin:
            return None
        return {r[0] for r in self.db.conn.execute("SELECT client_id FROM user_clients WHERE user_id = ?", (p.user_id,))}
