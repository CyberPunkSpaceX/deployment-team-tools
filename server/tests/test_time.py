import io

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from tests.conftest import PW, H  # noqa: E402
from app.main import app, timelog

c = TestClient(app)


def _proj(name):
    cl = c.post("/api/v1/clients", json={"name": f"Clock {name}"}, headers=H()).json()
    site = c.post("/api/v1/sites", json={"name": "S", "parent_id": cl["id"]}, headers=H()).json()
    return c.post("/api/v1/projects", json={"name": "P", "parent_id": site["id"]}, headers=H()).json()["id"]


def test_timers_travel_and_totals():
    p1, p2 = _proj("a"), _proj("b")
    trip = c.post(f"/api/v1/projects/{p1}/timer", json={"kind": "travel", "day": "2026-12-05", "odo_start": 1000}, headers=H()).json()
    assert trip["running"] and trip["day"] == "2026-12-05"
    assert c.get("/api/v1/me/timer", headers=H()).json()["running"]["id"] == trip["id"]
    assert c.post(f"/api/v1/time/{trip['id']}/stop", json={"odo_end": 900}, headers=H()).status_code == 400  # backwards odometer
    done = c.post(f"/api/v1/time/{trip['id']}/stop", json={"odo_end": 1042.5}, headers=H()).json()
    assert not done["running"] and done["km"] == 42.5
    assert c.post(f"/api/v1/time/{trip['id']}/stop", json={}, headers=H()).status_code == 400   # already stopped

    # starting work on another project stops the running one
    w1 = c.post(f"/api/v1/projects/{p1}/timer", json={"kind": "work"}, headers=H()).json()
    w2 = c.post(f"/api/v1/projects/{p2}/timer", json={"kind": "work"}, headers=H()).json()
    assert w2["stopped"] == w1["id"]
    assert not timelog._one(w1["id"])["running"]
    c.post(f"/api/v1/time/{w2['id']}/stop", json={}, headers=H())
    assert c.get("/api/v1/me/timer", headers=H()).json()["running"] is None

    # typed-in entries
    assert c.post("/api/v1/time", json={"project_id": p1, "kind": "work"}, headers=H()).status_code == 400
    assert c.post("/api/v1/time", json={"project_id": p1, "kind": "nap", "minutes": 5}, headers=H()).status_code == 400
    m = c.post("/api/v1/time", json={"project_id": p1, "kind": "work", "day": "2026-12-04", "minutes": 150, "note": "Rack day"}, headers=H()).json()
    c.post("/api/v1/time", json={"project_id": p1, "kind": "travel", "day": "2026-12-04", "minutes": 30, "km": 20}, headers=H())
    assert c.patch(f"/api/v1/time/{m['id']}", json={"minutes": 165}, headers=H()).json()["minutes"] == 165
    t = c.get(f"/api/v1/projects/{p1}/time", headers=H()).json()["totals"]
    assert t["km"] == 62.5 and t["work_minutes"] >= 165 and t["travel_minutes"] >= 30

    c.post("/login", data={"username": "admin", "password": PW})
    rep = c.get(f"/projects/{p1}/report").text
    assert "Time &amp; travel" in rep and "62.5 km" in rep
    assert "Time &amp; travel</h2>" not in c.get(f"/projects/{p1}/report?time=0").text
    x = c.get(f"/projects/{p1}/time.xlsx")
    assert x.status_code == 200
    ws = load_workbook(io.BytesIO(x.content)).active
    vals = [r for r in ws.iter_rows(values_only=True)]
    assert any(r[0] == "Total km" and r[7] == 62.5 for r in vals)
    assert c.delete(f"/api/v1/time/{m['id']}", headers=H()).json()["ok"]
