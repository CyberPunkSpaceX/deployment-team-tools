import io
import os
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from tests.conftest import PW, H  # noqa: E402
from app.main import PHOTOS_DIR, app

c = TestClient(app)


def jpeg(color="red"):
    b = io.BytesIO()
    Image.new("RGB", (64, 48), color).save(b, "JPEG")
    return b.getvalue()


def make_tree():
    cl = c.post("/api/v1/clients", json={"name": "Acme Corp"}, headers=H()).json()
    site = c.post("/api/v1/sites", json={"name": "HQ", "parent_id": cl["id"], "extra": "1 Main St"}, headers=H()).json()
    proj = c.post("/api/v1/projects", json={"name": "Wi-Fi refresh", "parent_id": site["id"]}, headers=H()).json()
    room = c.post("/api/v1/rooms", json={"name": "Server Room", "parent_id": site["id"]}, headers=H()).json()
    return cl, site, proj, room


def up(phase, **form):
    data = {"phase": phase, **{k: str(v) for k, v in form.items()}}
    return c.post("/api/v1/photos", data=data, files={"file": ("x.jpg", jpeg(), "image/jpeg")}, headers=H())


def test_photo_naming_rename_and_report():
    cl, site, proj, room = make_tree()
    assert c.post("/api/v1/clients", json={"name": "acme corp"}, headers=H()).status_code == 400  # dup, case-insensitive
    r1 = up("before", project_id=proj["id"], room_id=room["id"]).json()
    r2 = up("before", project_id=proj["id"], room_id=room["id"]).json()
    r3 = up("after", project_id=proj["id"], room_id=room["id"]).json()
    assert r1["path"] == "Acme Corp/HQ/Wi-Fi refresh/Server Room/Acme Corp - HQ - Wi-Fi refresh - Server Room - Before - 001.jpg"
    assert r2["filename"].endswith("Before - 002.jpg")
    assert r3["filename"].endswith("After - 001.jpg")
    assert (PHOTOS_DIR / r1["path"]).exists()

    # tree has the photo count
    t = c.get("/api/v1/tree", headers=H()).json()["clients"]
    assert t[0]["sites"][0]["projects"][0]["photo_count"] == 3

    # rename the room -> files move and rename
    c.post("/login", data={"username": "admin", "password": PW})
    assert c.patch(f"/api/v1/rooms/{room['id']}", json={"name": "IDF/1"}).status_code == 200
    p = c.get(f"/api/v1/projects/{proj['id']}/photos").json()["photos"]
    assert p[0]["path"].startswith("Acme Corp/HQ/Wi-Fi refresh/IDF-1/Acme Corp - HQ - Wi-Fi refresh - IDF-1 - ")
    assert all((PHOTOS_DIR / x["path"]).exists() for x in p)
    assert not (PHOTOS_DIR / r1["path"]).exists()

    # report, thumb, zip
    rep = c.get(f"/projects/{proj['id']}/report")
    assert rep.status_code == 200 and "IDF/1" in rep.text and "Before" in rep.text
    assert c.get(f"/photos/{r1['id']}/thumb").headers["content-type"] == "image/jpeg"
    z = c.get(f"/projects/{proj['id']}/photos.zip")
    assert z.status_code == 200 and len(z.content) > 100

    # delete photo -> moved to _Deleted
    assert c.delete(f"/api/photos/{r3['id']}").status_code == 200
    assert any(Path(PHOTOS_DIR, "_Deleted").iterdir())


def test_scan_with_label_photo_and_project():
    cl = c.post("/api/v1/clients", json={"name": "Globex"}, headers=H()).json()
    site = c.post("/api/v1/sites", json={"name": "Plant 2", "parent_id": cl["id"]}, headers=H()).json()
    proj = c.post("/api/v1/projects", json={"name": "Switch swap", "parent_id": site["id"]}, headers=H()).json()
    room = c.post("/api/v1/rooms", json={"name": "MDF", "parent_id": site["id"]}, headers=H()).json()
    b = c.post("/api/v1/scans", headers=H(), json={
        "source": "Pixel", "project_id": proj["id"], "room_id": room["id"],
        "devices": [{"serial": "LBL-1", "model": "C9300"}]}).json()
    ph = up("label", batch_id=b["batch_id"]).json()
    assert ph["path"] == f"Globex/Plant 2/Switch swap/Scan labels/Globex - Plant 2 - Switch swap - Labels - Batch {b['batch_id']} - 001.jpg"
    c.post("/login", data={"username": "admin", "password": PW})
    rows = c.get(f"/api/items?project_id={proj['id']}").json()["items"]
    assert rows[0]["photos"] == [ph["id"]]
    assert rows[0]["project"] == "Globex / Plant 2 / Switch swap" and rows[0]["room"] == "MDF"
    assert rows[0]["location"] == "Globex / Plant 2 / MDF"
    assert c.get(f"/export.xlsx?project_id={proj['id']}").status_code == 200


def test_bad_uploads():
    assert up("label").status_code == 400                      # no batch
    assert up("before").status_code == 400                     # no project
    r = c.post("/api/v1/photos", data={"phase": "before", "project_id": "1"},
               files={"file": ("x.jpg", b"not an image", "image/jpeg")}, headers=H())
    assert r.status_code == 400
    assert c.post("/api/v1/sites", json={"name": "Orphan"}, headers=H()).status_code == 400  # no parent


def test_notes_crud_and_report():
    cl = c.post("/api/v1/clients", json={"name": "Initech"}, headers=H()).json()
    site = c.post("/api/v1/sites", json={"name": "Tower", "parent_id": cl["id"]}, headers=H()).json()
    proj = c.post("/api/v1/projects", json={"name": "TPS cabling", "parent_id": site["id"]}, headers=H()).json()
    room = c.post("/api/v1/rooms", json={"name": "Basement", "parent_id": site["id"]}, headers=H()).json()
    n = c.post("/api/v1/notes", json={"text": "Stapler missing", "project_id": proj["id"], "room_id": room["id"], "source": "Pixel"}, headers=H())
    assert n.status_code == 200
    nid = n.json()["id"]
    assert c.patch(f"/api/v1/notes/{nid}", json={"text": "Stapler found", "project_id": proj["id"], "room_id": room["id"]}, headers=H()).json()["text"] == "Stapler found"
    assert c.post("/api/v1/notes", json={"text": "  ", "project_id": proj["id"]}, headers=H()).status_code == 400
    assert len(c.get(f"/api/v1/projects/{proj['id']}/notes", headers=H()).json()["notes"]) == 1
    c.post("/login", data={"username": "admin", "password": PW})
    rep = c.get(f"/projects/{proj['id']}/report").text
    assert "Stapler found" in rep and "Basement" in rep
    assert c.delete(f"/api/v1/notes/{nid}").status_code == 200


def test_photo_note_from_phone_and_web_shows_in_report():
    cl = c.post("/api/v1/clients", json={"name": "Notes Inc"}, headers=H()).json()
    site = c.post("/api/v1/sites", json={"name": "DC", "parent_id": cl["id"]}, headers=H()).json()
    proj = c.post("/api/v1/projects", json={"name": "Rack swap", "parent_id": site["id"]}, headers=H()).json()
    room = c.post("/api/v1/rooms", json={"name": "Cage 7", "parent_id": site["id"]}, headers=H()).json()
    # phone sends a caption with the photo
    r = up("before", project_id=proj["id"], room_id=room["id"], note="Rack is full, no free U").json()
    c.post("/login", data={"username": "admin", "password": PW})
    ph = c.get(f"/api/v1/projects/{proj['id']}/photos").json()["photos"]
    assert ph[0]["note"] == "Rack is full, no free U"
    rep = c.get(f"/projects/{proj['id']}/report").text
    assert "<figcaption" in rep and "Rack is full, no free U" in rep
    # web edits it, then clears it
    assert c.patch(f"/api/photos/{r['id']}", json={"note": "  Needs a 2nd PDU <b>now</b> "}).json()["note"] == "Needs a 2nd PDU <b>now</b>"
    rep = c.get(f"/projects/{proj['id']}/report").text
    assert "Needs a 2nd PDU &lt;b&gt;now&lt;/b&gt;" in rep  # escaped, no HTML injection
    c.patch(f"/api/photos/{r['id']}", json={"note": ""})
    assert "<figcaption" not in c.get(f"/projects/{proj['id']}/report").text
    assert c.patch("/api/photos/999999", json={"note": "x"}).status_code == 404


def test_photo_markup_and_restore():
    cl = c.post("/api/v1/clients", json={"name": "Markup Co"}, headers=H()).json()
    site = c.post("/api/v1/sites", json={"name": "DC", "parent_id": cl["id"]}, headers=H()).json()
    proj = c.post("/api/v1/projects", json={"name": "Arrows", "parent_id": site["id"]}, headers=H()).json()
    ph = up("before", project_id=proj["id"]).json()
    orig = (PHOTOS_DIR / ph["path"]).read_bytes()
    r = c.post(f"/api/photos/{ph['id']}/markup", files={"file": ("m.jpg", jpeg("blue"), "image/jpeg")}, headers=H()).json()
    assert r["marked_up"] == 1
    assert (PHOTOS_DIR / ph["path"]).read_bytes() != orig              # report/zip/SharePoint get the marked-up one
    assert c.get(f"/photos/{ph['id']}/original", headers=H()).content == orig
    # marking up again still keeps the very first original
    c.post(f"/api/photos/{ph['id']}/markup", files={"file": ("m.jpg", jpeg("green"), "image/jpeg")}, headers=H())
    assert c.get(f"/photos/{ph['id']}/original", headers=H()).content == orig
    assert c.post(f"/api/photos/{ph['id']}/markup", files={"file": ("m.jpg", b"nope", "image/jpeg")}, headers=H()).status_code == 400
    r = c.delete(f"/api/photos/{ph['id']}/markup", headers=H()).json()
    assert r["marked_up"] == 0 and (PHOTOS_DIR / ph["path"]).read_bytes() == orig
