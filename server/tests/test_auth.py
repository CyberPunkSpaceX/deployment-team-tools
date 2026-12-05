import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from app.auth import Auth, check_pw, hash_pw
from app.db import DB
from app.sites import Sites
from tests.conftest import PW, H


def fresh_auth():
    db = DB(Path(tempfile.mkdtemp()) / "t.db")
    Sites(db, Path(tempfile.mkdtemp()))
    return Auth(db)


def test_hash_roundtrip():
    h = hash_pw("hunter22hunter22")
    assert check_pw("hunter22hunter22", h) and not check_pw("nope", h)
    assert not check_pw("x", "garbage")


def test_default_admin_and_password_rules():
    a = fresh_auth()
    u = a.login("admin", "admin")
    assert u and u["must_change"] and u["role"] == "admin"
    assert a.login("ADMIN", "admin")  # usernames are case-insensitive
    assert a.change_password(1, "wrong", "x" * 12, "x" * 12) == "Current password is wrong."
    assert "match" in a.change_password(1, "admin", "abcdefghijkl", "abcdefghijkx")
    assert "10" in a.change_password(1, "admin", "short", "short")
    assert a.change_password(1, "admin", "admin", "admin")
    assert a.change_password(1, "admin", "a much better one", "a much better one") is None
    assert a.login("admin", "a much better one") and not a.login("admin", "admin")


def test_upgrade_from_single_admin_table():
    db = DB(Path(tempfile.mkdtemp()) / "u.db")
    Sites(db, Path(tempfile.mkdtemp()))
    db.conn.executescript("CREATE TABLE admin (id INTEGER PRIMARY KEY, username TEXT, pw_hash TEXT, must_change INTEGER, changed_at TEXT);")
    db.conn.execute("INSERT INTO admin VALUES (1, 'admin', ?, 0, 'x')", (hash_pw("already changed pw"),))
    db.conn.commit()
    a = Auth(db)
    u = a.login("admin", "already changed pw")
    assert u and not u["must_change"] and u["role"] == "admin"


def test_last_admin_cannot_be_demoted():
    a = fresh_auth()
    try:
        a.update_user(1, role="deployer")
        raise AssertionError("should refuse")
    except ValueError as e:
        assert "last admin" in e.args[0]


def test_deployer_sees_only_assigned(tmp_path):
    from app.main import app
    admin = TestClient(app)
    admin.post("/login", data={"username": "admin", "password": PW})
    mk = lambda kind, name, parent=None: admin.post(f"/api/v1/{kind}", json={"name": name, "parent_id": parent}).json()  # noqa: E731
    c1, c2 = mk("clients", "Visible Inc"), mk("clients", "Secret Corp")
    s1, s2 = mk("sites", "V-HQ", c1["id"]), mk("sites", "S-HQ", c2["id"])
    p1, p2 = mk("projects", "V-proj", s1["id"]), mk("projects", "S-proj", s2["id"])
    s3 = mk("sites", "S-Lab", c2["id"])
    p3 = mk("projects", "S-shared", s3["id"])
    r = admin.post("/api/admin/users", json={"username": "dee", "role": "deployer", "temp_password": "temp-pass-1",
                                             "client_ids": [c1["id"]], "project_ids": [p3["id"]]})
    assert r.status_code == 200, r.text
    # scan in a secret project (as admin)
    admin.post("/api/v1/scans", headers=H(), json={"project_id": p2["id"], "devices": [{"serial": "SECRET-1"}]})

    d = TestClient(app)
    assert d.post("/login", data={"username": "dee", "password": "temp-pass-1"}, follow_redirects=False).headers["location"] == "/change-password"
    assert d.get("/api/v1/tree").status_code == 403          # locked until they change it
    d.post("/change-password", data={"current": "temp-pass-1", "new": "dee's new password", "confirm": "dee's new password"})
    tree = d.get("/api/v1/tree").json()["clients"]
    names = {c["name"]: c for c in tree}
    assert set(names) == {"Visible Inc", "Secret Corp"}
    assert [s["name"] for s in names["Secret Corp"]["sites"]] == ["S-Lab"]            # only the shared project's site
    assert [p["name"] for p in names["Secret Corp"]["sites"][0]["projects"]] == ["S-shared"]
    assert d.get(f"/api/v1/projects/{p2['id']}/photos").status_code == 403
    assert d.get(f"/api/items?project_id={p2['id']}").status_code == 403
    assert all(i["serial"] != "SECRET-1" for i in d.get("/api/items").json()["items"])
    assert d.post("/api/v1/clients", json={"name": "Nope"}).status_code == 403
    assert d.post("/api/v1/projects", json={"name": "ok", "parent_id": s1["id"]}).status_code == 200   # whole-client access
    assert d.post("/api/v1/projects", json={"name": "no", "parent_id": s3["id"]}).status_code == 403   # project-only access
    assert d.post("/api/v1/rooms", json={"name": "Closet", "parent_id": s3["id"]}).status_code == 200
    assert d.get("/api/admin/users").status_code == 403
    assert d.get("/admin", follow_redirects=False).headers["location"] == "/"
    assert d.post("/api/v1/scans", json={"project_id": p2["id"], "devices": [{"serial": "X"}]}).status_code == 403
    assert d.post("/api/v1/scans", json={"project_id": p1["id"], "devices": [{"serial": "MINE-1"}]}).status_code == 200

    # phone paired for dee acts as dee, and can be revoked
    pr = d.post("/api/pair", json={"name": "Dee's Pixel"}).json()
    assert "<svg" in pr["svg"]
    devs = admin.get("/api/devices").json()["devices"]
    dee_dev = next(x for x in devs if x["name"] == "Dee's Pixel")
    assert admin.post(f"/api/devices/{dee_dev['id']}/revoke", json={}).status_code == 200
    assert dee_dev["username"] == "dee"


def test_sample_data_roundtrip():
    from app.main import app
    a = TestClient(app)
    a.post("/login", data={"username": "admin", "password": PW})
    r = a.post("/api/admin/sample").json()
    assert r["created"]
    tree = a.get("/api/v1/tree").json()["clients"]
    demo = next(c for c in tree if c["name"] == "Sample Co (demo)")
    pid = demo["sites"][0]["projects"][0]["id"]
    assert len(a.get(f"/api/v1/projects/{pid}/photos").json()["photos"]) >= 4
    assert a.post("/api/admin/sample").json()["created"] is False   # idempotent
    assert a.delete("/api/admin/sample").json()["removed"]
    assert all(c["name"] != "Sample Co (demo)" for c in a.get("/api/v1/tree").json()["clients"])
