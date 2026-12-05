import base64
import io

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from tests.conftest import PW, H  # noqa: E402
from app.main import app

c = TestClient(app)


def sig_png() -> str:
    im = Image.new("RGBA", (600, 200), (0, 0, 0, 0))
    ImageDraw.Draw(im).line([(20, 150), (200, 40), (380, 160), (580, 30)], fill=(0, 0, 0, 255), width=5)
    b = io.BytesIO()
    im.save(b, "PNG")
    return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()


def test_signoff_flow():
    cl = c.post("/api/v1/clients", json={"name": "Signy"}, headers=H()).json()
    site = c.post("/api/v1/sites", json={"name": "S", "parent_id": cl["id"]}, headers=H()).json()
    pid = c.post("/api/v1/projects", json={"name": "P", "parent_id": site["id"]}, headers=H()).json()["id"]
    url = f"/api/v1/projects/{pid}/signoffs"
    assert c.post(url, json={"name": "", "image": sig_png()}, headers=H()).status_code == 400
    assert c.post(url, json={"name": "Pat", "image": "data:image/png;base64,bm90IGFuIGltYWdl"}, headers=H()).status_code == 400
    s = c.post(url, json={"name": "Pat <Client>", "title": "IT Manager", "comment": "Looks great", "image": sig_png(),
                          "mark_done": True}, headers=H()).json()
    assert s["image"].endswith(".png") and "png" not in s
    png = c.get(s["image"], headers=H())
    assert png.headers["content-type"] == "image/png" and png.content[:4] == b"\x89PNG"
    t = c.get("/api/v1/tree", headers=H()).json()["clients"]
    assert [p for cl_ in t for st in cl_["sites"] for p in st["projects"] if p["id"] == pid][0]["status"] == "done"
    c.post("/login", data={"username": "admin", "password": PW})
    rep = c.get(f"/projects/{pid}/report").text
    assert "Client sign-off" in rep and "Pat &lt;Client&gt;, IT Manager" in rep and s["image"] in rep
    # re-sign: newest wins, history kept
    c.post(url, json={"name": "Pat Again", "image": sig_png()}, headers=H())
    assert [x["name"] for x in c.get(url, headers=H()).json()["signoffs"]] == ["Pat Again", "Pat <Client>"]
    assert "Pat Again" in c.get(f"/projects/{pid}/report").text
    phone = TestClient(app)
    assert phone.delete(f"/api/v1/signoffs/{s['id']}", headers=H()).status_code in (401, 403)
    assert c.delete(f"/api/v1/signoffs/{s['id']}").json()["ok"]
