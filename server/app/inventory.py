"""Push scanned devices into NetBox (DCIM devices) and ITFlow (client assets).

Flow: pick a project -> Preview (read-only: what would be created, what already exists) -> Push.
Matching is by serial number, so pushing twice doesn't make twins. Items remember what they became
(items.netbox_id / items.itflow_id) and link back to it.

Tokens: typed into the Admin portal (stored in DATA_DIR, mode 0600, never sent back to the browser),
or read from a mounted file (NETBOX_TOKEN_FILE / ITFLOW_KEY_FILE) so a credential file on the host
can be used in place without copying it anywhere.
"""
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .db import DB

DEFAULTS = {
    "netbox_url": "", "netbox_role": "", "netbox_status": "active", "netbox_manufacturer": "Generic",
    "netbox_create_types": "1",
    "itflow_url": "", "itflow_type": "Other", "itflow_status": "Deployed",
}
SAMPLE_CLIENT = "Sample Co (demo)"
ITFLOW_TYPES = ["Access Point", "Switch", "Firewall/Router", "Server", "Desktop", "Laptop", "Printer", "Phone",
                "Camera", "Other"]


class InvError(Exception):
    pass


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:100] or "x"


def _read_secret(path: Path, prefix: str = "") -> str:
    """Last token in the file (credential files sometimes keep old ones above the current one)."""
    try:
        text = path.read_text()
    except OSError:
        return ""
    if prefix:
        found = re.findall(rf"{prefix}[A-Za-z0-9._-]+", text)
        if found:
            return found[-1]
    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    return lines[-1].split()[-1] if lines else ""


class Inventory:
    def __init__(self, db: DB, data_dir: Path, http=None):
        self.db = db
        self.nb_file = data_dir / ".netbox_token"
        self.it_file = data_dir / ".itflow_api_key"
        self._http_impl = http   # tests inject a fake
        with db.lock, db.conn:
            cols = {r["name"] for r in db.conn.execute("PRAGMA table_info(items)")}
            if "netbox_id" not in cols:
                db.conn.execute("ALTER TABLE items ADD COLUMN netbox_id INTEGER")
                db.conn.execute("ALTER TABLE items ADD COLUMN itflow_id INTEGER")

    # ------------------------------------------------------------ settings
    def config(self) -> dict:
        cfg = dict(DEFAULTS)
        for r in self.db.conn.execute("SELECT key, value FROM settings WHERE key LIKE 'inv.%'"):
            cfg[r["key"][4:]] = r["value"]
        return cfg

    def _nb_token(self) -> str:
        env = os.environ.get("NETBOX_TOKEN_FILE")
        return _read_secret(self.nb_file) or (_read_secret(Path(env), "nbt_") if env else "")

    def _it_key(self) -> str:
        env = os.environ.get("ITFLOW_KEY_FILE")
        return _read_secret(self.it_file) or (_read_secret(Path(env)) if env else "")

    def public_config(self) -> dict:
        return {**self.config(), "netbox_has_token": bool(self._nb_token()), "itflow_has_key": bool(self._it_key()),
                "itflow_types": ITFLOW_TYPES,
                "netbox_token_from_file": bool(os.environ.get("NETBOX_TOKEN_FILE")) and not self.nb_file.exists(),
                "itflow_key_from_file": bool(os.environ.get("ITFLOW_KEY_FILE")) and not self.it_file.exists()}

    def save_config(self, data: dict, netbox_token: str | None = None, itflow_key: str | None = None) -> dict:
        with self.db.lock, self.db.conn:
            for k in DEFAULTS:
                if data.get(k) is not None:
                    v = str(data[k]).strip()
                    if k.endswith("_url"):
                        v = v.rstrip("/")
                        if v and not re.match(r"^https?://", v):
                            raise InvError(f"{k.replace('_', ' ')} must start with http:// or https://")
                    if k == "netbox_create_types":
                        v = "1" if v in ("1", "true", "True", "on") else "0"
                    self.db.conn.execute("INSERT INTO settings(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                                         ("inv." + k, v))
        for f, val in ((self.nb_file, netbox_token), (self.it_file, itflow_key)):
            if val:
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(val.strip())
                os.chmod(f, 0o600)
        return self.public_config()

    # ------------------------------------------------------------ HTTP
    def _http(self, method: str, url: str, body: dict | None = None, headers: dict | None = None) -> tuple[int, object]:
        if self._http_impl:
            return self._http_impl(method, url, body, headers or {})
        data = json.dumps(body).encode() if body is not None else None
        h = {"Accept": "application/json", **(headers or {})}
        if data is not None:
            h["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read()
                st = r.status
        except urllib.error.HTTPError as e:
            raw, st = e.read(), e.code
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise InvError(f"Can't reach {urllib.parse.urlsplit(url).netloc}: {getattr(e, 'reason', e)}") from e
        try:
            return st, json.loads(raw or b"null")
        except ValueError:
            return st, raw.decode(errors="replace")[:300]

    # ------------------------------------------------------------ NetBox
    def _nb(self, method: str, path: str, body: dict | None = None, ok=(200, 201)) -> dict:
        c, tok = self.config(), self._nb_token()
        if not c["netbox_url"] or not tok:
            raise InvError("NetBox isn't set up yet: Admin portal → 🔗 NetBox & ITFlow.")
        auth = f"Bearer {tok}" if tok.startswith("nbt_") else f"Token {tok}"
        st, data = self._http(method, c["netbox_url"] + path, body, {"Authorization": auth})
        if st not in ok:
            msg = data.get("detail") if isinstance(data, dict) else data
            raise InvError(f"NetBox said {st}: {str(msg or data)[:300]}")
        return data if isinstance(data, dict) else {}

    def _nb_all(self, path: str) -> list[dict]:
        sep = "&" if "?" in path else "?"
        return self._nb("GET", f"{path}{sep}limit=1000").get("results", [])

    def netbox_options(self, site_name: str = "") -> dict:
        sites = [{"id": s["id"], "name": s["name"]} for s in self._nb_all("/api/dcim/sites/")]
        roles = [{"id": r["id"], "name": r["name"], "slug": r["slug"]} for r in self._nb_all("/api/dcim/device-roles/")]
        match = next((s["id"] for s in sites if s["name"].lower() == site_name.lower()), None)
        role = self.config()["netbox_role"]
        role_id = next((r["id"] for r in roles if role and role.lower() in (r["slug"], r["name"].lower())), None)
        return {"sites": sites, "roles": roles, "site_id": match, "role_id": role_id}

    def _device_type(self, model: str, create: bool, cache: dict) -> int | None:
        key = model.lower()
        if key in cache:
            return cache[key]
        found = self._nb("GET", "/api/dcim/device-types/?" + urllib.parse.urlencode({"model__ie": model})).get("results", [])
        dt = found[0]["id"] if found else None
        if dt is None and create:
            man_name = self.config()["netbox_manufacturer"] or "Generic"
            mans = self._nb("GET", "/api/dcim/manufacturers/?" + urllib.parse.urlencode({"slug": _slug(man_name)})).get("results", [])
            man = mans[0]["id"] if mans else self._nb("POST", "/api/dcim/manufacturers/", {"name": man_name, "slug": _slug(man_name)})["id"]
            dt = self._nb("POST", "/api/dcim/device-types/", {"manufacturer": man, "model": model[:100], "slug": _slug(model)})["id"]
        cache[key] = dt
        return dt

    def _nb_plan_row(self, it: dict) -> dict:
        row = {"item_id": it["id"], "serial": it["serial"], "mac": it["mac"], "model": it["model"] or it["part_number"],
               "room": it.get("room", "")}
        if not it["serial"]:
            return {**row, "action": "skip", "why": "No serial number"}
        if not row["model"]:
            return {**row, "action": "skip", "why": "No model (needed for the NetBox device type)"}
        found = self._nb("GET", "/api/dcim/devices/?" + urllib.parse.urlencode({"serial": it["serial"]})).get("results", [])
        if found:
            d = found[0]
            return {**row, "action": "exists", "remote_id": d["id"], "why": f"Already in NetBox as {d.get('name') or d['id']}",
                    "url": self.config()["netbox_url"] + f"/dcim/devices/{d['id']}/"}
        return {**row, "action": "create"}

    def netbox_push(self, items: list[dict], site_id: int, role_id: int, project_label: str, dry_run: bool) -> list[dict]:
        if not site_id or not role_id:
            raise InvError("Pick a NetBox site and a device role.")
        c = self.config()
        plan = [self._nb_plan_row(it) for it in items]
        if dry_run:
            return plan
        types: dict = {}
        for row in plan:
            it = next(i for i in items if i["id"] == row["item_id"])
            if row["action"] == "exists":
                self._remember("netbox_id", it["id"], row["remote_id"])
                continue
            if row["action"] != "create":
                continue
            try:
                dt = self._device_type(row["model"], c["netbox_create_types"] == "1", types)
                if not dt:
                    row.update(action="failed", why=f"No device type '{row['model']}' in NetBox (turn on 'create missing types')")
                    continue
                name = f"{row['model']}-{it['serial']}"[:64]
                desc = " · ".join(x for x in [f"MAC {it['mac']}" if it["mac"] else "", it.get("room") or ""] if x)
                d = self._nb("POST", "/api/dcim/devices/", {
                    "name": name, "device_type": dt, "role": role_id, "site": site_id, "status": c["netbox_status"] or "active",
                    "serial": it["serial"][:50], "description": desc[:200],
                    "comments": f"Scanned with Deployment Team Tools: {project_label}" + (f"\nMAC: {it['mac']}" if it["mac"] else ""),
                })
                self._remember("netbox_id", it["id"], d["id"])
                row.update(action="created", remote_id=d["id"], url=c["netbox_url"] + f"/dcim/devices/{d['id']}/")
            except InvError as e:
                row.update(action="failed", why=str(e))
        return plan

    # ------------------------------------------------------------ ITFlow
    def _it(self, method: str, path: str, body: dict | None = None, params: dict | None = None) -> dict:
        c, key = self.config(), self._it_key()
        if not c["itflow_url"] or not key:
            raise InvError("ITFlow isn't set up yet: Admin portal → 🔗 NetBox & ITFlow.")
        url = f"{c['itflow_url']}/api/v1/{path}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        if body is not None:
            body = {**body, "api_key": key}    # older ITFlow reads the key from the body, newer from the header
        st, data = self._http(method, url, body, {"X-API-Key": key})
        if st != 200 or not isinstance(data, dict) or str(data.get("success", "")).lower() == "false":
            msg = data.get("message") if isinstance(data, dict) else data
            raise InvError(f"ITFlow said {st}: {str(msg or data)[:300]}")
        return data

    def itflow_options(self, client_name: str = "") -> dict:
        clients = [{"id": int(x["client_id"]), "name": x["client_name"]} for x in self._it("GET", "clients/read.php").get("data", [])]
        match = next((x["id"] for x in clients if x["name"].lower() == client_name.lower()), None)
        return {"clients": clients, "client_id": match, "types": ITFLOW_TYPES, "type": self.config()["itflow_type"]}

    def itflow_push(self, items: list[dict], client_id: int, asset_type: str, project_label: str, dry_run: bool) -> list[dict]:
        if not client_id:
            raise InvError("Pick an ITFlow client.")
        c = self.config()
        plan = []
        for it in items:
            row = {"item_id": it["id"], "serial": it["serial"], "mac": it["mac"], "model": it["model"] or it["part_number"],
                   "room": it.get("room", "")}
            if not it["serial"]:
                plan.append({**row, "action": "skip", "why": "No serial number"})
                continue
            try:
                found = self._it("GET", "assets/read.php", params={"asset_serial": it["serial"]}).get("data", [])
            except InvError:
                found = []   # ITFlow answers "no results" as a failure; treat it as nothing found
            mine = [a for a in found if int(a.get("asset_client_id") or 0) == client_id]
            if mine:
                a = mine[0]
                plan.append({**row, "action": "exists", "remote_id": int(a["asset_id"]), "why": f"Already an asset: {a.get('asset_name')}",
                             "url": f"{c['itflow_url']}/asset_details.php?client_id={client_id}&asset_id={a['asset_id']}"})
            else:
                plan.append({**row, "action": "create"})
        if dry_run:
            return plan
        for row in plan:
            if row["action"] == "exists":
                self._remember("itflow_id", row["item_id"], row["remote_id"])
                continue
            if row["action"] != "create":
                continue
            it = next(i for i in items if i["id"] == row["item_id"])
            try:
                r = self._it("POST", "assets/create.php", {
                    "client_id": client_id, "asset_name": f"{row['model'] or 'Device'} {it['serial'][-6:]}"[:200],
                    "asset_type": asset_type or c["itflow_type"], "asset_model": row["model"], "asset_serial": it["serial"],
                    "asset_mac": it["mac"], "asset_status": c["itflow_status"],
                    "asset_description": (it.get("room") or "")[:200],
                    "asset_notes": f"Scanned with Deployment Team Tools: {project_label}",
                })
                aid = int(r["data"][0]["insert_id"])
                self._remember("itflow_id", it["id"], aid)
                row.update(action="created", remote_id=aid,
                           url=f"{c['itflow_url']}/asset_details.php?client_id={client_id}&asset_id={aid}")
            except (InvError, KeyError, IndexError, ValueError) as e:
                row.update(action="failed", why=str(e))
        return plan

    # ------------------------------------------------------------ misc
    def test(self) -> dict:
        out = {}
        try:
            n = len(self._nb_all("/api/dcim/sites/"))
            out["netbox"] = f"OK: {n} site(s) visible"
        except InvError as e:
            out["netbox"] = str(e)
        try:
            n = len(self._it("GET", "clients/read.php").get("data", []))
            out["itflow"] = f"OK: {n} client(s) visible"
        except InvError as e:
            out["itflow"] = str(e)
        return out

    def _remember(self, col: str, item_id: int, remote_id: int) -> None:
        with self.db.lock, self.db.conn:
            self.db.conn.execute(f"UPDATE items SET {col} = ? WHERE id = ?", (remote_id, item_id))
