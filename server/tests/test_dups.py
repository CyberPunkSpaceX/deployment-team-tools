from fastapi.testclient import TestClient

from tests.conftest import PW, H  # noqa: E402
from app.main import app, auth

c = TestClient(app)


def _proj(client, site="HQ", proj="Job"):
    cl = c.post("/api/v1/clients", json={"name": client}, headers=H()).json()
    s = c.post("/api/v1/sites", json={"name": site, "parent_id": cl["id"]}, headers=H()).json()
    return cl["id"], c.post("/api/v1/projects", json={"name": proj, "parent_id": s["id"]}, headers=H()).json()["id"]


def test_duplicate_serials_across_sites():
    _, p1 = _proj("Dup One")
    _, p2 = _proj("Dup Two")
    r1 = c.post("/api/v1/scans", json={"project_id": p1, "devices": [{"serial": "ABC-123", "mac": "00:1A:2B:3C:4D:5E"}]}, headers=H()).json()
    assert r1["warnings"] == []
    # same serial in another case and the MAC in Cisco dot notation: both still match
    chk = c.post("/api/v1/check", json={"devices": [{"serial": "abc-123 "}, {"mac": "001a.2b3c.4d5e"}, {"serial": "NEW-1"}]}, headers=H()).json()
    assert [h["index"] for h in chk["hits"]] == [0, 1]
    assert chk["hits"][0]["seen"][0]["where"] == "Dup One / HQ / Job"
    r2 = c.post("/api/v1/scans", json={"project_id": p2, "devices": [{"serial": "abc-123"}]}, headers=H()).json()
    assert r2["warnings"][0]["seen"][0]["where"] == "Dup One / HQ / Job"
    c.post("/login", data={"username": "admin", "password": PW})
    rows = c.get(f"/api/items?project_id={p2}").json()["items"]
    assert rows[0]["duplicate"] and rows[0]["dup_seen"][0]["where"].startswith("Dup One")


def test_duplicate_warning_hides_other_clients_from_deployers():
    _, pa = _proj("Secret Client")
    cid_b, pb = _proj("Visible Client")
    c.post("/api/v1/scans", json={"project_id": pa, "devices": [{"serial": "SHARED-9"}]}, headers=H())
    uid = auth.create_user("dupdeployer", "Dup D", "deployer", "pw-dup-123456")["id"]
    auth.update_user(uid, client_ids=[cid_b])
    with auth.db.lock, auth.db.conn:
        auth.db.conn.execute("UPDATE users SET must_change = 0 WHERE id = ?", (uid,))
    _, token = auth.pair_device(uid, "dup phone")
    d = TestClient(app)
    hdr = {"Authorization": f"Bearer {token}"}
    chk = d.post("/api/v1/check", json={"devices": [{"serial": "SHARED-9"}]}, headers=hdr).json()
    assert chk["hits"][0]["seen"][0]["where"].startswith("another client")
    r = d.post("/api/v1/scans", json={"project_id": pb, "devices": [{"serial": "shared-9"}]}, headers=hdr).json()
    assert "Secret" not in str(r["warnings"])
