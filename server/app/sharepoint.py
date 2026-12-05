"""Mirror every project into a SharePoint document library (Microsoft Graph, app-only).

Layout in the library (same as the server's photo folders):
    <folder>/<Client>/<Site>/<Project>/<Room>/<Client - Site - Project - Room - Before - 001.jpg>
    <folder>/<Client>/<Site>/<Project>/Scans - ... .xlsx | Notes - ... .txt | Client report - ... .html

The server copy stays the master. A background thread looks for changes every minute,
uploads what's new or changed, moves renamed files and removes deleted ones.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

GRAPH = "https://graph.microsoft.com/v1.0"
SIMPLE_MAX = 4 * 1024 * 1024
CHUNK = 320 * 1024 * 16          # 5 MiB, a multiple of 320 KiB as Graph requires
INTERVAL = 60

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sp_files (
    local_key TEXT PRIMARY KEY,          -- photo:<id> | project:<id>:<kind>
    project_id INTEGER,
    remote_path TEXT NOT NULL,
    item_id TEXT NOT NULL,
    digest TEXT NOT NULL,
    synced_at TEXT NOT NULL);
"""
DEFAULTS = {"tenant_id": "", "client_id": "", "site_url": "", "library": "Documents",
            "folder": "Deployment Team Tools", "enabled": "0"}


class GraphError(Exception):
    def __init__(self, status: int, msg: str):
        super().__init__(f"{status}: {msg}")
        self.status = status


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class SharePoint:
    def __init__(self, db, sites, photos_dir: Path, secret_file: Path, project_files):
        """project_files(project_id) -> list[(kind, filename, bytes)] built by the web app."""
        self.db, self.sites, self.photos_dir, self.secret_file = db, sites, Path(photos_dir), Path(secret_file)
        self.project_files = project_files
        with db.lock, db.conn:
            db.conn.executescript(SCHEMA)
        self._tok = ("", 0.0)
        self._drive: tuple[str, str] | None = None   # (config fingerprint, drive id)
        self._wake = threading.Event()
        self._run_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self.status = {"running": False, "last_run": "", "last_ok": "", "last_error": "", "uploaded": 0,
                       "deleted": 0, "files": 0}

    # ------------------------------------------------------------------ settings
    def config(self) -> dict:
        cfg = dict(DEFAULTS)
        for r in self.db.conn.execute("SELECT key, value FROM settings WHERE key LIKE 'sp.%'"):
            cfg[r["key"][3:]] = r["value"]
        return cfg

    def _secret(self) -> str:
        try:
            return self.secret_file.read_text().strip()
        except OSError:
            return ""

    def public_config(self) -> dict:
        n = self.db.conn.execute("SELECT COUNT(*) FROM sp_files").fetchone()[0]
        return {**self.config(), "has_secret": bool(self._secret()), "status": {**self.status, "files": n}}

    def save_config(self, data: dict, secret: str | None = None) -> dict:
        with self.db.lock, self.db.conn:
            for k in DEFAULTS:
                if k in data and data[k] is not None:
                    v = str(data[k]).strip()
                    if k == "enabled":
                        v = "1" if v in ("1", "true", "True", "on") else "0"
                    if k == "folder":
                        v = v.strip("/ ")
                    self.db.conn.execute("INSERT INTO settings(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                                         ("sp." + k, v))
        if secret:
            self.secret_file.parent.mkdir(parents=True, exist_ok=True)
            self.secret_file.write_text(secret.strip())
            os.chmod(self.secret_file, 0o600)
        self._tok, self._drive = ("", 0.0), None
        self.sync_now()
        return self.public_config()

    def ready(self) -> bool:
        c = self.config()
        return c["enabled"] == "1" and all(c[k] for k in ("tenant_id", "client_id", "site_url")) and bool(self._secret())

    # ------------------------------------------------------------------ HTTP / Graph
    def _http(self, method: str, url: str, body: bytes | None = None, headers: dict | None = None) -> tuple[int, bytes]:
        req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def _token(self) -> str:
        tok, exp = self._tok
        if tok and exp > time.time() + 60:
            return tok
        c = self.config()
        body = urllib.parse.urlencode({"client_id": c["client_id"], "client_secret": self._secret(),
                                       "scope": "https://graph.microsoft.com/.default",
                                       "grant_type": "client_credentials"}).encode()
        st, raw = self._http("POST", f"https://login.microsoftonline.com/{urllib.parse.quote(c['tenant_id'])}/oauth2/v2.0/token",
                             body, {"Content-Type": "application/x-www-form-urlencoded"})
        data = json.loads(raw or b"{}")
        if st != 200:
            raise GraphError(st, "Sign-in to Microsoft failed: " + (data.get("error_description", "") or str(data))[:300])
        self._tok = (data["access_token"], time.time() + int(data.get("expires_in", 3600)))
        return self._tok[0]

    def _graph(self, method: str, path: str, body: bytes | dict | None = None, ctype: str = "application/json") -> dict:
        if isinstance(body, dict):
            body = json.dumps(body).encode()
        url = path if path.startswith("https://") else GRAPH + path
        st, raw = self._http(method, url, body, {"Authorization": f"Bearer {self._token()}", "Content-Type": ctype})
        data = json.loads(raw) if raw and raw[:1] in (b"{", b"[") else {}
        if st >= 400:
            err = data.get("error", {}) if isinstance(data, dict) else {}
            raise GraphError(st, err.get("message") or raw[:300].decode(errors="replace"))
        return data

    def _drive_id(self) -> str:
        c = self.config()
        fp = f"{c['site_url']}|{c['library']}"
        if self._drive and self._drive[0] == fp:
            return self._drive[1]
        u = urllib.parse.urlparse(c["site_url"] if "://" in c["site_url"] else "https://" + c["site_url"])
        path = u.path.rstrip("/")
        site = self._graph("GET", f"/sites/{u.hostname}:{urllib.parse.quote(path)}" if path else f"/sites/{u.hostname}")
        drives = self._graph("GET", f"/sites/{site['id']}/drives").get("value", [])
        want = c["library"].strip().lower()
        hit = next((d for d in drives if d.get("name", "").lower() == want), None)
        if not hit and want in ("documents", "shared documents"):
            hit = next((d for d in drives if d.get("name", "").lower() in ("documents", "shared documents")), None)
        if not hit:
            raise GraphError(404, f"No library called '{c['library']}' on that site. Found: " + ", ".join(d.get("name", "?") for d in drives))
        self._drive = (fp, hit["id"])
        return hit["id"]

    def test(self) -> dict:
        c = self.config()
        missing = [n for k, n in (("tenant_id", "tenant ID"), ("client_id", "client ID"), ("site_url", "site URL")) if not c[k]]
        if not self._secret():
            missing.append("client secret")
        if missing:
            raise GraphError(400, "Fill in the " + ", ".join(missing) + " first, then Save.")
        self._tok, self._drive = ("", 0.0), None
        d = self._drive_id()
        info = self._graph("GET", f"/drives/{d}")
        return {"ok": True, "library": info.get("name"), "web_url": info.get("webUrl")}

    def _remote(self, rel: str) -> str:
        folder = self.config()["folder"].strip("/")
        return "/".join(x for x in [folder, rel.replace(os.sep, "/").strip("/")] if x)

    def _put(self, remote: str, data: bytes) -> str:
        d = self._drive_id()
        q = urllib.parse.quote(remote, safe="/")
        if len(data) <= SIMPLE_MAX:
            return self._graph("PUT", f"/drives/{d}/root:/{q}:/content", data, "application/octet-stream")["id"]
        sess = self._graph("POST", f"/drives/{d}/root:/{q}:/createUploadSession",
                           {"item": {"@microsoft.graph.conflictBehavior": "replace"}})
        url, total, res = sess["uploadUrl"], len(data), {}
        for start in range(0, total, CHUNK):
            chunk = data[start:start + CHUNK]
            st, raw = self._http("PUT", url, chunk, {"Content-Length": str(len(chunk)),
                                                     "Content-Range": f"bytes {start}-{start + len(chunk) - 1}/{total}"})
            if st >= 400:
                raise GraphError(st, raw[:300].decode(errors="replace"))
            res = json.loads(raw or b"{}")
        return res["id"]

    # ------------------------------------------------------------------ sync
    def _fingerprint(self, pid: int) -> str:
        q = self.db.conn.execute
        parts = [
            self.sites.project_ctx(pid),
            [tuple(r) for r in q("SELECT r.id, r.name FROM rooms r JOIN projects p ON p.site_id = r.site_id WHERE p.id = ?", (pid,))],
            [tuple(r) for r in q("SELECT status FROM projects WHERE id = ?", (pid,))],
            [tuple(r) for r in q("SELECT id, path, note FROM photos WHERE project_id = ? ORDER BY id", (pid,))],
            [tuple(r) for r in q("SELECT id, room_id, text, updated_at FROM notes WHERE project_id = ? ORDER BY id", (pid,))],
            [tuple(r) for r in q("SELECT * FROM items WHERE project_id = ? ORDER BY id", (pid,))],
            [tuple(r) for r in q("SELECT id, updated_at FROM tasks WHERE project_id = ? ORDER BY id", (pid,))],
            [tuple(r) for r in q("SELECT id, updated_at FROM time_entries WHERE project_id = ? ORDER BY id", (pid,))],
            [tuple(r) for r in q("SELECT id FROM signoffs WHERE project_id = ? ORDER BY id", (pid,))],
        ]
        return hashlib.sha256(json.dumps(parts, default=str).encode()).hexdigest()

    def _desired(self) -> dict[str, dict]:
        want: dict[str, dict] = {}
        for r in self.db.conn.execute("SELECT id, project_id, path FROM photos WHERE project_id IS NOT NULL"):
            f = self.photos_dir / r["path"]
            try:
                stt = f.stat()
            except OSError:
                continue
            want[f"photo:{r['id']}"] = {"project_id": r["project_id"], "remote": self._remote(r["path"]),
                                       "digest": f"{r['path']}|{stt.st_size}|{int(stt.st_mtime)}", "file": f}
        for r in self.db.conn.execute("SELECT id FROM projects"):
            want[f"project:{r['id']}"] = {"project_id": r["id"], "digest": self._fingerprint(r["id"]), "bundle": True}
        return want

    def _project_dir(self, pid: int) -> str:
        c = self.sites.project_ctx(pid)
        from .sites import clean
        return self._remote("/".join(clean(x) for x in (c["client"], c["site"], c["project"])))

    def sync_once(self) -> dict:
        if not self.ready():
            return self.status
        with self._run_lock:
            st = self.status
            st.update(running=True, last_run=_now())
            up = dele = 0
            errors: list[str] = []
            try:
                have = {r["local_key"]: dict(r) for r in self.db.conn.execute("SELECT * FROM sp_files")}
                want = self._desired()
                for key, w in want.items():
                    try:
                        if w.get("bundle"):
                            up_, del_ = self._sync_project(key, w, have)
                            up += up_; dele += del_
                            continue
                        old = have.get(key)
                        if old and old["digest"] == w["digest"] and old["remote_path"] == w["remote"]:
                            continue
                        item = self._put(w["remote"], w["file"].read_bytes())
                        if old and old["item_id"] != item:
                            self._delete(old["item_id"]); dele += 1
                        self._record(key, w["project_id"], w["remote"], item, w["digest"])
                        up += 1
                    except GraphError as e:
                        if e.status in (401, 403):
                            raise
                        errors.append(f"{key}: {e}")
                # gone locally -> gone remotely
                bundle_keys = {k for k in want if k.startswith("project:")}
                for key, old in have.items():
                    base = ":".join(key.split(":")[:2])
                    if key in want or (key.startswith("project:") and base in bundle_keys and key != base):
                        continue
                    try:
                        self._delete(old["item_id"]); dele += 1
                        with self.db.lock, self.db.conn:
                            self.db.conn.execute("DELETE FROM sp_files WHERE local_key = ?", (key,))
                    except GraphError as e:
                        errors.append(f"{key}: {e}")
                st["last_error"] = "; ".join(errors)[:1000]
                if not errors:
                    st["last_ok"] = _now()
            except Exception as e:   # noqa: BLE001 - surface anything to the admin page
                st["last_error"] = str(e)[:1000]
            finally:
                st.update(running=False, uploaded=st["uploaded"] + up, deleted=st["deleted"] + dele)
            return st

    def _sync_project(self, key: str, w: dict, have: dict) -> tuple[int, int]:
        """Scans sheet, notes and report for one project, rebuilt only when something in it changed."""
        marker = have.get(key)
        pdir = self._project_dir(w["project_id"])
        if marker and marker["digest"] == w["digest"] and marker["remote_path"] == pdir:
            return 0, 0
        up = dele = 0
        made = set()
        for kind, name, data in self.project_files(w["project_id"]):
            k = f"{key}:{kind}"
            remote = f"{pdir}/{name}"
            item = self._put(remote, data)
            old = have.get(k)
            if old and old["item_id"] != item:
                self._delete(old["item_id"]); dele += 1
            self._record(k, w["project_id"], remote, item, hashlib.sha256(data).hexdigest())
            made.add(k); up += 1
        for k, old in have.items():   # e.g. all notes deleted -> remove the notes file
            if k.startswith(key + ":") and k not in made:
                self._delete(old["item_id"]); dele += 1
                with self.db.lock, self.db.conn:
                    self.db.conn.execute("DELETE FROM sp_files WHERE local_key = ?", (k,))
        self._record(key, w["project_id"], pdir, "-", w["digest"])
        return up, dele

    def _record(self, key, pid, remote, item, digest):
        with self.db.lock, self.db.conn:
            self.db.conn.execute(
                "INSERT INTO sp_files(local_key, project_id, remote_path, item_id, digest, synced_at) VALUES (?,?,?,?,?,?)"
                " ON CONFLICT(local_key) DO UPDATE SET project_id=excluded.project_id, remote_path=excluded.remote_path,"
                " item_id=excluded.item_id, digest=excluded.digest, synced_at=excluded.synced_at",
                (key, pid, remote, item, digest, _now()))

    def _delete(self, item_id: str):
        """Marker rows (one per project) use "-" as item id: nothing to delete remotely."""
        if not item_id or item_id == "-":
            return
        try:
            self._graph("DELETE", f"/drives/{self._drive_id()}/items/{item_id}")
        except GraphError as e:
            if e.status != 404:
                raise

    # ------------------------------------------------------------------ background
    def start(self):
        if self._thread:
            return
        def loop():
            while True:
                self._wake.wait(INTERVAL)
                self._wake.clear()
                try:
                    self.sync_once()
                except Exception:  # noqa: BLE001 - never let the thread die
                    pass
        self._thread = threading.Thread(target=loop, name="sharepoint-sync", daemon=True)
        self._thread.start()

    def sync_now(self):
        self._wake.set()


def data_uri(data: bytes, mime: str = "image/jpeg") -> str:
    return f"data:{mime};base64," + base64.b64encode(data).decode()
