from fastapi.testclient import TestClient

from tests.conftest import PW, H  # noqa: E402
from app.labels import LAYOUTS, build_labels
from app.main import app

c = TestClient(app)


def test_label_pdf_layouts():
    items = [{"model": "AP-650 with a ridiculously long model name that will not fit", "serial": f"SN{i:05d}",
              "mac": "00:11:22:33:44:55", "room": "IDF 2"} for i in range(35)]
    for layout in LAYOUTS:
        pdf = build_labels(items, layout, header="Acme", skip=3)
        assert pdf[:5] == b"%PDF-" and len(pdf) > 1000
    letter = build_labels(items, "letter-30")
    assert b"/Count 2" in letter          # 35 labels = 2 sheets of 30


def test_label_endpoint_respects_selection():
    cl = c.post("/api/v1/clients", json={"name": "Label Co"}, headers=H()).json()
    s = c.post("/api/v1/sites", json={"name": "S", "parent_id": cl["id"]}, headers=H()).json()
    pid = c.post("/api/v1/projects", json={"name": "P", "parent_id": s["id"]}, headers=H()).json()["id"]
    r = c.post("/api/v1/scans", json={"project_id": pid, "devices": [{"serial": "LBL-1", "model": "X"}, {"serial": "LBL-2"}]}, headers=H()).json()
    c.post("/login", data={"username": "admin", "password": PW})
    full = c.get(f"/labels.pdf?project_id={pid}&layout=roll-62x29")
    assert full.headers["content-type"] == "application/pdf" and b"/Count 2" in full.content
    one = c.get(f"/labels.pdf?project_id={pid}&layout=roll-62x29&ids={r['item_ids'][0]}")
    assert b"/Count 1" in one.content
    assert c.get(f"/labels.pdf?project_id={pid}&layout=nope").status_code == 400
    assert c.get("/api/labels/layouts").json()["layouts"][0]["id"] == "letter-30"
