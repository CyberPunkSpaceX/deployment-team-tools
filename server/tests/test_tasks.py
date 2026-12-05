from fastapi.testclient import TestClient

from tests.conftest import PW, H  # noqa: E402
from tests.test_sites import jpeg
from app.main import app

c = TestClient(app)


def tree():
    cl = c.post("/api/v1/clients", json={"name": "Taskmaster Ltd"}, headers=H()).json()
    site = c.post("/api/v1/sites", json={"name": "Plant", "parent_id": cl["id"]}, headers=H()).json()
    proj = c.post("/api/v1/projects", json={"name": "AP refresh", "parent_id": site["id"]}, headers=H()).json()
    room = c.post("/api/v1/rooms", json={"name": "Floor 2", "parent_id": site["id"]}, headers=H()).json()
    return proj, room


def test_tasks_crud_proof_and_report():
    proj, room = tree()
    pid = proj["id"]
    a = c.post("/api/v1/tasks", json={"project_id": pid, "title": "Mount APs", "room_id": room["id"],
                                      "assignee": "Hans", "due_date": "2026-12-10"}, headers=H()).json()
    b = c.post("/api/v1/tasks", json={"project_id": pid, "title": "Label cables"}, headers=H()).json()
    assert c.post("/api/v1/tasks", json={"project_id": pid, "title": "  "}, headers=H()).status_code == 400
    assert c.post("/api/v1/tasks", json={"project_id": pid, "title": "x", "due_date": "next tuesday"}, headers=H()).status_code == 400
    ts = c.get(f"/api/v1/projects/{pid}/tasks", headers=H()).json()["tasks"]
    assert [t["title"] for t in ts] == ["Mount APs", "Label cables"]   # dated first

    # tick off b on the web
    r = c.patch(f"/api/v1/tasks/{b['id']}", json={"done": True}, headers=H()).json()
    assert r["done"] == 1 and r["done_at"] and r["done_by"]
    # phone: proof photo ticks off a and links the photo
    up = c.post("/api/v1/photos", data={"phase": "after", "project_id": str(pid), "room_id": str(room["id"]),
                                        "task_id": str(a["id"])},
                files={"file": ("x.jpg", jpeg(), "image/jpeg")}, headers=H()).json()
    assert up["task"]["done"] == 1 and up["task"]["photo_id"] == up["id"]
    # wrong-project task id is refused
    assert c.post("/api/v1/photos", data={"phase": "after", "project_id": str(pid), "task_id": "999999"},
                  files={"file": ("x.jpg", jpeg(), "image/jpeg")}, headers=H()).status_code == 400
    tree_p = [p for cl in c.get("/api/v1/tree", headers=H()).json()["clients"] for s in cl["sites"] for p in s["projects"] if p["id"] == pid][0]
    assert tree_p["open_tasks"] == 0

    # reopen, edit, report shows both sections
    c.patch(f"/api/v1/tasks/{b['id']}", json={"done": False, "details": "Use <b>yellow</b> labels"}, headers=H())
    c.post("/login", data={"username": "admin", "password": PW})
    rep = c.get(f"/projects/{pid}/report").text
    assert "Work checklist" in rep and "1 of 2 done" in rep and "Still to do (1)" in rep
    assert "&lt;b&gt;yellow" in rep and 'class="proof"' in rep
    assert c.delete(f"/api/v1/tasks/{b['id']}", headers=H()).json()["ok"]
    assert c.patch(f"/api/v1/tasks/{b['id']}", json={"done": True}, headers=H()).status_code == 404


def _proj(name):
    cl = c.post("/api/v1/clients", json={"name": f"Tpl {name}"}, headers=H()).json()
    site = c.post("/api/v1/sites", json={"name": "S", "parent_id": cl["id"]}, headers=H()).json()
    proj = c.post("/api/v1/projects", json={"name": "P", "parent_id": site["id"]}, headers=H()).json()
    room = c.post("/api/v1/rooms", json={"name": "R", "parent_id": site["id"]}, headers=H()).json()
    return proj["id"], room["id"]


def test_checklist_templates():
    starters = {t["name"]: t for t in c.get("/api/v1/templates", headers=H()).json()["templates"]}
    assert {"AP install", "Switch swap", "Site survey"} <= set(starters)
    # phones can't edit templates; admins can
    phone = TestClient(app)   # no web session, phone token only
    assert phone.post("/api/admin/templates", json={"name": "x", "items": "a"}, headers=H()).status_code in (401, 403)
    c.post("/login", data={"username": "admin", "password": PW})
    t = c.post("/api/admin/templates", json={"name": "Camera install", "items": "- Mount camera\n\n* Aim it\nAim it\n"}).json()
    assert t["tasks"] == ["Mount camera", "Aim it", "Aim it"]
    assert c.post("/api/admin/templates", json={"name": "camera INSTALL", "items": "a"}).status_code == 400
    assert c.post("/api/admin/templates", json={"name": "Empty", "items": "  \n "}).status_code == 400
    t = c.patch(f"/api/admin/templates/{t['id']}", json={"name": "Camera install", "items": "Mount camera\nAim it"}).json()
    pid, rid = _proj("a")
    r = c.post(f"/api/v1/projects/{pid}/apply-template", json={"template_id": t["id"], "room_id": rid}, headers=H()).json()
    assert r == {"added": 2, "skipped": 0, "template": "Camera install"}
    r = c.post(f"/api/v1/projects/{pid}/apply-template", json={"template_id": t["id"], "room_id": rid}, headers=H()).json()
    assert r["added"] == 0 and r["skipped"] == 2           # no duplicates in the same room
    r = c.post(f"/api/v1/projects/{pid}/apply-template", json={"template_id": t["id"]}, headers=H()).json()
    assert r["added"] == 2                                  # whole-project copy is separate
    assert len(c.get(f"/api/v1/projects/{pid}/tasks", headers=H()).json()["tasks"]) == 4
    assert c.delete(f"/api/admin/templates/{t['id']}").json()["ok"]
    assert len(c.get(f"/api/v1/projects/{pid}/tasks", headers=H()).json()["tasks"]) == 4   # tasks survive
    assert c.post(f"/api/v1/projects/{pid}/apply-template", json={"template_id": t["id"]}, headers=H()).status_code == 404
