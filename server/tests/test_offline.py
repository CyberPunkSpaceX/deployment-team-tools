"""Offline queue replays: the same X-Client-Ref twice must never create twins."""
import io
import uuid
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from PIL import Image

from tests.conftest import H  # noqa: E402
from app.main import app

c = TestClient(app)


def R(ref=None):
    return {**H(), "X-Client-Ref": ref or str(uuid.uuid4())}


def _jpeg():
    b = io.BytesIO()
    Image.new("RGB", (40, 30), "red").save(b, "JPEG")
    return b.getvalue()


def test_creates_are_exactly_once():
    h = R()
    a = c.post("/api/v1/clients", json={"name": "Offline Co"}, headers=h).json()
    b = c.post("/api/v1/clients", json={"name": "Offline Co"}, headers=h).json()   # retry: no "already exists"
    assert a["id"] == b["id"] and b.get("replayed")
    site = c.post("/api/v1/sites", json={"name": "Basement", "parent_id": a["id"]}, headers=R()).json()
    pid = c.post("/api/v1/projects", json={"name": "No signal", "parent_id": site["id"]}, headers=R()).json()["id"]

    h = R()
    t1 = c.post("/api/v1/tasks", json={"project_id": pid, "title": "Patch rack"}, headers=h).json()
    t2 = c.post("/api/v1/tasks", json={"project_id": pid, "title": "Patch rack"}, headers=h).json()
    assert t1["id"] == t2["id"]
    assert len(c.get(f"/api/v1/projects/{pid}/tasks", headers=H()).json()["tasks"]) == 1

    h = R()
    for _ in range(2):
        c.post("/api/v1/notes", json={"project_id": pid, "text": "Dictated in a stairwell"}, headers=h)
    assert len(c.get(f"/api/v1/projects/{pid}/notes", headers=H()).json()["notes"]) == 1

    h = R()
    dev = {"devices": [{"serial": "OFFLINE-1"}], "project_id": pid}
    s1 = c.post("/api/v1/scans", json=dev, headers=h).json()
    s2 = c.post("/api/v1/scans", json=dev, headers=h).json()
    assert s1["batch_id"] == s2["batch_id"]

    h = R()
    for _ in range(2):
        r = c.post("/api/v1/photos", files={"file": ("a.jpg", _jpeg(), "image/jpeg")},
                   data={"phase": "before", "project_id": str(pid)}, headers=h)
        assert r.status_code == 200
    assert len(c.get(f"/api/v1/projects/{pid}/photos", headers=H()).json()["photos"]) == 1

    # Different refs are different things; no ref = old behaviour
    c.post("/api/v1/tasks", json={"project_id": pid, "title": "Second"}, headers=R())
    c.post("/api/v1/tasks", json={"project_id": pid, "title": "Third"}, headers=H())
    assert len(c.get(f"/api/v1/projects/{pid}/tasks", headers=H()).json()["tasks"]) == 3


def test_offline_timer_keeps_real_times():
    cl = c.post("/api/v1/clients", json={"name": "Late Sync"}, headers=H()).json()
    site = c.post("/api/v1/sites", json={"name": "S", "parent_id": cl["id"]}, headers=H()).json()
    pid = c.post("/api/v1/projects", json={"name": "P", "parent_id": site["id"]}, headers=H()).json()["id"]
    now = datetime.now(timezone.utc).replace(microsecond=0)
    start = (now - timedelta(hours=2)).isoformat().replace("+00:00", "Z")
    stop = (now - timedelta(minutes=30)).isoformat()
    h = R()
    e = c.post(f"/api/v1/projects/{pid}/timer", json={"kind": "work", "at": start}, headers=h).json()
    assert c.post(f"/api/v1/projects/{pid}/timer", json={"kind": "work", "at": start}, headers=h).json()["id"] == e["id"]
    h = R()
    done = c.post(f"/api/v1/time/{e['id']}/stop", json={"at": stop}, headers=h).json()
    assert done["minutes"] == 90
    again = c.post(f"/api/v1/time/{e['id']}/stop", json={"at": stop}, headers=h)      # retry: not "isn't running"
    assert again.status_code == 200 and again.json()["minutes"] == 90

    # Way in the past is refused; future is clamped to now
    old = (now - timedelta(days=9)).isoformat()
    assert c.post(f"/api/v1/projects/{pid}/timer", json={"at": old}, headers=H()).status_code == 400
    fut = c.post(f"/api/v1/projects/{pid}/timer", json={"at": (now + timedelta(hours=3)).isoformat()}, headers=H()).json()
    assert fut["started_at"] <= datetime.now(timezone.utc).isoformat()
    # stop "before" it started is clamped to the start: zero minutes, not negative
    z = c.post(f"/api/v1/time/{fut['id']}/stop", json={"at": (now - timedelta(hours=1)).isoformat()}, headers=H()).json()
    assert z["minutes"] == 0


def test_bad_refs_are_ignored():
    cl = c.post("/api/v1/clients", json={"name": "Ref junk"}, headers={**H(), "X-Client-Ref": "x"}).json()
    assert "replayed" not in cl
