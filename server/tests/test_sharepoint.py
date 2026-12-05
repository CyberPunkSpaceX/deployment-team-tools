import hashlib
import json
import urllib.parse

from fastapi.testclient import TestClient

from tests.conftest import PW
from app.main import app, sharepoint, db, sites


class FakeGraph:
    def __init__(self):
        self.files: dict[str, bytes] = {}   # remote path -> bytes
        self.ids: dict[str, str] = {}       # item id -> remote path

    def __call__(self, method, url, body=None, headers=None):
        u = urllib.parse.urlparse(url)
        path = urllib.parse.unquote(u.path)
        if "login.microsoftonline.com" in url:
            return 200, json.dumps({"access_token": "t", "expires_in": 3600}).encode()
        assert headers["Authorization"] == "Bearer t"
        if method == "GET" and path.startswith("/v1.0/sites/") and path.endswith("/drives"):
            return 200, json.dumps({"value": [{"id": "d1", "name": "Documents"}]}).encode()
        if method == "GET" and path.startswith("/v1.0/sites/"):
            return 200, b'{"id": "site1"}'
        if method == "GET" and path == "/v1.0/drives/d1":
            return 200, b'{"name": "Documents", "webUrl": "https://x.sharepoint.com/sites/ops/Shared Documents"}'
        if method == "PUT" and path.startswith("/v1.0/drives/d1/root:/"):
            remote = path[len("/v1.0/drives/d1/root:/"):-len(":/content")]
            iid = "i" + hashlib.md5(remote.encode()).hexdigest()[:8]
            self.files[remote] = body
            self.ids[iid] = remote
            return 201, json.dumps({"id": iid}).encode()
        if method == "DELETE" and path.startswith("/v1.0/drives/d1/items/"):
            iid = path.rsplit("/", 1)[1]
            self.files.pop(self.ids.pop(iid, ""), None)
            return 204, b""
        return 404, b'{"error": {"message": "unexpected %s"}}' % url.encode()


def test_sharepoint_mirror_roundtrip():
    c = TestClient(app)
    c.post("/login", data={"username": "admin", "password": PW})
    fake = FakeGraph()
    sharepoint._http = fake
    assert c.post("/api/admin/sample").status_code == 200
    r = c.post("/api/admin/sharepoint", json={"tenant_id": "ten", "client_id": "cid", "client_secret": "shh",
                                              "site_url": "https://x.sharepoint.com/sites/ops", "enabled": True}).json()
    assert r["has_secret"] and "client_secret" not in r and r["folder"] == "Deployment Team Tools"
    assert c.post("/api/admin/sharepoint/test").json()["library"] == "Documents"

    st = sharepoint.sync_once()
    assert st["last_error"] == "", st["last_error"]
    names = sorted(fake.files)
    assert any(n.endswith("- Before - 001.jpg") and "/Sample Co (demo)/Head Office/" in n for n in names)
    assert any(n.startswith("Deployment Team Tools/Sample Co (demo)/Head Office/") and "/Client report - " in n for n in names)
    assert any("/Scans - " in n and n.endswith(".xlsx") for n in names)
    assert any("/Notes - " in n and n.endswith(".txt") for n in names)
    report = next(v for k, v in fake.files.items() if "Client report" in k and "Wi-Fi" in k)
    assert b"data:image/jpeg;base64," in report   # stands alone, no links back to the server

    n = len(fake.files)
    assert sharepoint.sync_once()["last_error"] == ""
    assert len(fake.files) == n                    # nothing changed, nothing re-uploaded twice

    cid = db.conn.execute("SELECT id FROM clients WHERE name = 'Sample Co (demo)'").fetchone()[0]
    sites.rename("client", cid, "Renamed Co")
    sites.relocate_all()
    assert sharepoint.sync_once()["last_error"] == ""
    assert fake.files and all("Sample Co (demo)" not in k for k in fake.files)
    assert any("/Renamed Co/" in k for k in fake.files)

    sites.delete("client", cid)   # the sample remover looks for the original name
    assert sharepoint.sync_once()["last_error"] == ""
    assert not any("Renamed Co" in k for k in fake.files)   # other tests may leave their own projects
    sharepoint.save_config({"enabled": "0"})
