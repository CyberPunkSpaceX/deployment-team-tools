import io
import os
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp()
os.environ["API_TOKEN"] = "tok"

from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

from tests.conftest import PW  # noqa: E402
from app.main import app  # noqa: E402

c = TestClient(app)
H = {"Authorization": "Bearer tok"}


def login():
    r = c.post("/login", data={"username": "admin", "password": PW}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"


def test_token_required():
    assert c.get("/api/v1/ping").status_code == 401
    assert c.get("/api/v1/ping", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert c.get("/api/v1/ping", headers=H).json()["ok"]


def test_scan_edit_export_flow():
    body = {"source": "Pixel", "location": "Rack 4", "devices": [
        {"serial": "Q2XX-AAAA-0001", "mac": "AA:BB:CC:00:11:22", "model": "MR46", "other": [{"value": "x", "kind": "OTHER"}]},
        {"serial": "000123456789", "mac": "AA:BB:CC:00:11:23", "model": "MR46"},
        {},
    ]}
    r = c.post("/api/v1/scans", json=body, headers=H)
    assert r.status_code == 200, r.text
    ids = r.json()["item_ids"]
    assert len(ids) == 2
    r = c.post("/api/v1/scans", json={"devices": [{"serial": "Q2XX-AAAA-0001"}]}, headers=H)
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
    assert c.get("/pair.svg").status_code == 200


def test_empty_batch_rejected():
    assert c.post("/api/v1/scans", json={"devices": [{}]}, headers=H).status_code == 400


def test_ui_requires_login():
    c2 = TestClient(app)
    assert c2.get("/api/items").status_code == 401
    assert c2.get("/", follow_redirects=False).status_code == 303
