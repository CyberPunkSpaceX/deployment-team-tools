import io
import os
import tempfile


from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

from tests.conftest import PW, H  # noqa: E402
from app.main import app  # noqa: E402

c = TestClient(app)


def login():
    r = c.post("/login", data={"username": "admin", "password": PW}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"


def test_token_required():
    assert c.get("/api/v1/ping").status_code == 401
    assert c.get("/api/v1/ping", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert c.get("/api/v1/ping", headers=H()).json()["ok"]


def test_scan_edit_export_flow():
    body = {"source": "Pixel", "location": "Rack 4", "devices": [
        {"serial": "Q2XX-AAAA-0001", "mac": "AA:BB:CC:00:11:22", "model": "MR46", "other": [{"value": "x", "kind": "OTHER"}]},
        {"serial": "000123456789", "mac": "AA:BB:CC:00:11:23", "model": "MR46"},
        {},
    ]}
    r = c.post("/api/v1/scans", json=body, headers=H())
    assert r.status_code == 200, r.text
    ids = r.json()["item_ids"]
    assert len(ids) == 2
    r = c.post("/api/v1/scans", json={"devices": [{"serial": "Q2XX-AAAA-0001"}]}, headers=H())
    assert r.json()["duplicates"]
    login()
    items = c.get("/api/items").json()["items"]
    assert any(i["duplicate"] for i in items)
    assert items[-1]["location"] == "Rack 4"
    r = c.patch(f"/api/items/{ids[0]}", json={"notes": "dented box"})
    assert r.json()["notes"] == "dented box"
    x = c.get("/export.xlsx")
    assert x.status_code == 200
    ws = load_workbook(io.BytesIO(x.content)).active
    rows = list(ws.values)
    assert rows[0][0] == "ID"
    serial_col = rows[0].index("Serial")
    assert rows[1][serial_col] == "Q2XX-AAAA-0001"
    assert rows[2][serial_col] == "000123456789"
    assert c.post("/api/items/delete", json={"ids": ids}).json()["deleted"] == 2
    assert "<svg" in c.post("/api/pair", json={"name": "t"}).json()["svg"]


def test_empty_batch_rejected():
    assert c.post("/api/v1/scans", json={"devices": [{}]}, headers=H()).status_code == 400


def test_ui_requires_login():
    c2 = TestClient(app)
    assert c2.get("/api/items").status_code == 401
    assert c2.get("/", follow_redirects=False).status_code == 303


def test_pairing_qr_is_a_friendly_link():
    r = c.post("/api/pair", json={"name": "camera test"}).json()
    assert r["app_link"].startswith("dtt://pair?url=")
    page = c.get("/pair-phone")
    assert page.status_code == 200 and "Open in the app" in page.text
    token = r["app_link"].split("token=")[1]
    assert c.get("/api/v1/ping", headers={"Authorization": f"Bearer {token}"}).json()["ok"]


def test_short_pairing_code():
    r = c.post("/api/pair", json={"name": "code test"}).json()
    assert len(r["code"]) == 9 and r["code"][4] == "-"
    anon = TestClient(app)
    assert anon.post("/api/v1/pair/claim", json={"code": "ZZZZ-ZZZZ"}).status_code == 404
    got = anon.post("/api/v1/pair/claim", json={"code": r["code"].lower().replace("-", " ")}).json()
    assert anon.get("/api/v1/ping", headers={"Authorization": f"Bearer {got['token']}"}).json()["ok"]
    assert anon.post("/api/v1/pair/claim", json={"code": r["code"]}).status_code == 404  # one use only


def test_app_update_and_version_tracking():
    from tests.conftest import PW
    a = TestClient(app)
    a.post("/login", data={"username": "admin", "password": PW})
    assert c.get("/api/v1/app/latest", headers=H()).json()["version"] is None
    bad = a.post("/api/admin/app", files={"file": ("x.apk", b"nope", "application/octet-stream")})
    assert bad.status_code == 400
    apk = b"PK\x03\x04" + b"\0" * 200_000
    r = a.post("/api/admin/app", files={"file": ("DeploymentTeamTools-1.0.42.apk", apk, "application/octet-stream")}).json()
    assert r["version"] == "1.0.42"
    phone = TestClient(app)   # no session cookie: acts purely as the paired phone
    latest = phone.get("/api/v1/app/latest", headers={**H(), "X-App-Version": "1.0.21"}).json()
    assert latest["version"] == "1.0.42"
    d = phone.get("/api/v1/app/download", headers=H())
    assert d.status_code == 200 and d.content == apk
    devs = a.get("/api/devices").json()["devices"]
    assert any(x["app_version"] == "1.0.21" for x in devs)
