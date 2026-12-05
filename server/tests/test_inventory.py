"""NetBox / ITFlow push against in-memory fakes (no real systems were harmed)."""
import urllib.parse

from fastapi.testclient import TestClient

from tests.conftest import PW, H  # noqa: E402
from app.main import app, inventory

c = TestClient(app)


class FakeNetBoxITFlow:
    def __init__(self):
        self.devices = [{"id": 900, "name": "OLD-1", "serial": "EXISTING-1"}]
        self.types = [{"id": 5, "model": "AP-650"}]
        self.mans = []
        self.assets = [{"asset_id": "70", "asset_name": "Old AP", "asset_serial": "EXISTING-1", "asset_client_id": "3"}]
        self.calls = []

    def __call__(self, method, url, body, headers):
        u = urllib.parse.urlsplit(url)
        q = dict(urllib.parse.parse_qsl(u.query))
        self.calls.append((method, u.path, headers))
        if u.netloc == "netbox.test":
            assert headers["Authorization"] in ("Token abc123", "Bearer nbt_key.secret")
            if u.path == "/api/dcim/sites/":
                return 200, {"results": [{"id": 1, "name": "Elsewhere"}, {"id": 2, "name": "HQ"}]}
            if u.path == "/api/dcim/device-roles/":
                return 200, {"results": [{"id": 7, "name": "Access Point", "slug": "access-point"}]}
            if u.path == "/api/dcim/devices/" and method == "GET":
                return 200, {"results": [d for d in self.devices if d["serial"] == q.get("serial")]}
            if u.path == "/api/dcim/devices/" and method == "POST":
                d = {"id": 1000 + len(self.devices), **body}
                self.devices.append(d)
                return 201, d
            if u.path == "/api/dcim/device-types/" and method == "GET":
                return 200, {"results": [t for t in self.types if t["model"].lower() == q["model__ie"].lower()]}
            if u.path == "/api/dcim/device-types/" and method == "POST":
                t = {"id": 50 + len(self.types), **body}
                self.types.append(t)
                return 201, t
            if u.path == "/api/dcim/manufacturers/" and method == "GET":
                return 200, {"results": [m for m in self.mans if m["slug"] == q["slug"]]}
            if u.path == "/api/dcim/manufacturers/" and method == "POST":
                m = {"id": 30, **body}
                self.mans.append(m)
                return 201, m
        if u.netloc == "itflow.test":
            assert headers["X-API-Key"] == "itkey"
            if u.path.endswith("clients/read.php"):
                return 200, {"success": "True", "data": [{"client_id": "3", "client_name": "Push Co"}]}
            if u.path.endswith("assets/read.php"):
                hits = [a for a in self.assets if a["asset_serial"] == q.get("asset_serial")]
                return 200, ({"success": "True", "data": hits} if hits else {"success": "False", "message": "No resource"})
            if u.path.endswith("assets/create.php"):
                assert body["api_key"] == "itkey" and body["client_id"] == 3
                aid = 100 + len(self.assets)
                self.assets.append({"asset_id": str(aid), **{k: str(v) for k, v in body.items()}})
                return 200, {"success": "True", "count": "1", "data": [{"insert_id": aid}]}
        return 404, {"detail": "not faked: " + url}


def test_push_to_netbox_and_itflow():
    fake = FakeNetBoxITFlow()
    inventory._http_impl = fake
    cl = c.post("/api/v1/clients", json={"name": "Push Co"}, headers=H()).json()
    site = c.post("/api/v1/sites", json={"name": "HQ", "parent_id": cl["id"]}, headers=H()).json()
    pid = c.post("/api/v1/projects", json={"name": "APs", "parent_id": site["id"]}, headers=H()).json()["id"]
    c.post("/api/v1/scans", json={"project_id": pid, "devices": [
        {"serial": "EXISTING-1", "model": "AP-650"}, {"serial": "NEW-1", "model": "ap-650", "mac": "00:11:22:33:44:55"},
        {"serial": "NEW-2", "model": "Brand New Switch"}, {"mac": "00:aa:bb:cc:dd:ee", "model": "AP-650"}]}, headers=H())

    phone = TestClient(app)
    assert phone.post("/api/inventory/push", json={"project_id": pid, "target": "netbox"}, headers=H()).status_code in (401, 403)
    c.post("/login", data={"username": "admin", "password": PW})
    assert c.get(f"/api/inventory/options?project_id={pid}&target=netbox").status_code == 502   # not configured yet
    cfg = c.post("/api/admin/inventory", json={"netbox_url": "http://netbox.test/", "netbox_token": "abc123",
                                               "netbox_role": "access-point", "itflow_url": "http://itflow.test",
                                               "itflow_key": "itkey"}).json()
    assert cfg["netbox_has_token"] and cfg["itflow_has_key"] and "abc123" not in str(cfg)
    assert c.post("/api/admin/inventory", json={"netbox_url": "netbox.test"}).status_code == 400
    assert c.post("/api/admin/inventory/test").json()["netbox"].startswith("OK: 2")

    o = c.get(f"/api/inventory/options?project_id={pid}&target=netbox").json()
    assert o["site_id"] == 2 and o["role_id"] == 7       # matched by site name and configured role
    req = {"project_id": pid, "target": "netbox", "netbox_site_id": 2, "netbox_role_id": 7}
    prev = c.post("/api/inventory/push", json=req).json()
    assert prev["counts"] == {"exists": 1, "create": 2, "skip": 1}
    assert not [x for x in fake.calls if x[0] == "POST"]   # preview writes nothing
    done = c.post("/api/inventory/push", json={**req, "dry_run": False}).json()
    assert done["counts"] == {"exists": 1, "created": 2, "skip": 1}
    new = [d for d in fake.devices if d["serial"] == "NEW-1"][0]
    assert new["device_type"] == 5 and new["site"] == 2 and "00:11:22:33:44:55" in new["comments"]
    assert any(t["model"] == "Brand New Switch" for t in fake.types)       # missing type created
    again = c.post("/api/inventory/push", json={**req, "dry_run": False}).json()
    assert again["counts"] == {"exists": 3, "skip": 1}                     # no twins

    o = c.get(f"/api/inventory/options?project_id={pid}&target=itflow").json()
    assert o["client_id"] == 3
    it = c.post("/api/inventory/push", json={"project_id": pid, "target": "itflow", "itflow_client_id": 3,
                                             "itflow_type": "Access Point", "dry_run": False}).json()
    assert it["counts"] == {"exists": 1, "created": 2, "skip": 1}
    assert [a for a in fake.assets if a["asset_serial"] == "NEW-1"][0]["asset_type"] == "Access Point"
    inventory._http_impl = None


def test_sample_client_is_never_pushed():
    from app.main import load_sample, db, sites
    c.post("/login", data={"username": "admin", "password": PW})
    load_sample(db, sites, 1)
    t = c.get("/api/v1/tree").json()["clients"]
    pid = [p["id"] for cl in t if cl["name"] == "Sample Co (demo)" for s in cl["sites"] for p in s["projects"]][0]
    r = c.post("/api/inventory/push", json={"project_id": pid, "target": "netbox", "netbox_site_id": 1,
                                            "netbox_role_id": 1, "dry_run": False})
    assert r.status_code == 400 and "sample" in r.json()["detail"]


def test_token_file_takes_last_token(tmp_path):
    from app.inventory import _read_secret
    f = tmp_path / "netbox-token"
    f.write_text("# old\nnbt_old.aaa\nsomething else\nnbt_new.bbb\n")
    assert _read_secret(f, "nbt_") == "nbt_new.bbb"
    g = tmp_path / "itflow-api-key"
    g.write_text("key: k1\n\nk2\n")
    assert _read_secret(g) == "k2"
