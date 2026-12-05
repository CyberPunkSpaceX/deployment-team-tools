"""Deployment Team Tools web app (tool #1: barcode scans).

The phone posts scans to /api/v1/scans with a bearer token. Humans log in with a
password, review/edit rows, and export everything to Excel.
"""
import asyncio
import hmac
import io
import json
import os
import secrets
from datetime import datetime
from pathlib import Path

import qrcode
import qrcode.image.svg
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.sessions import SessionMiddleware

from .db import DB
from .auth import Auth
from .export import build_xlsx
from .media import make_thumb, normalize_jpeg
from .report import render_report
from .sites import Sites

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
STATIC = Path(__file__).parent / "static"
VERSION = os.environ.get("APP_VERSION", "dev")


def _secret(name: str, generate: bool = False) -> str:
    """Read NAME from env, NAME_FILE (Docker secret), or a generated file in DATA_DIR."""
    if os.environ.get(name):
        return os.environ[name].strip()
    f = os.environ.get(f"{name}_FILE")
    if f and Path(f).exists():
        return Path(f).read_text().strip()
    if generate:
        p = DATA_DIR / f".{name.lower()}"
        if not p.exists():
            p.write_text(secrets.token_urlsafe(32))
            p.chmod(0o600)
        return p.read_text().strip()
    return ""


DATA_DIR.mkdir(parents=True, exist_ok=True)
db = DB(DATA_DIR / "scanner.db")
PHOTOS_DIR = Path(os.environ.get("PHOTOS_DIR", str(DATA_DIR / "photos")))
sites = Sites(db, PHOTOS_DIR)
THUMBS = DATA_DIR / "thumbs"
MAX_UPLOAD = 25 * 1024 * 1024
auth = Auth(db)  # admin/admin on a fresh install, must be changed at first login
API_TOKEN = _secret("API_TOKEN", generate=True)
SESSION_SECRET = _secret("SESSION_SECRET", generate=True)
PUBLIC_URL = os.environ.get("PUBLIC_URL", "").rstrip("/")

app = FastAPI(title="Deployment Team Tools", version=VERSION, docs_url="/api/docs", redoc_url=None)
app.add_middleware(SessionMiddleware, secret_key=SESSION_SECRET, same_site="lax",
                   https_only=os.environ.get("COOKIE_SECURE", "0") == "1", max_age=60 * 60 * 24 * 30)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


# ---------------------------------------------------------------- auth
OPEN_PATHS = ("/login", "/logout", "/change-password", "/healthz", "/static/")


@app.middleware("http")
async def first_login_gate(request: Request, call_next):
    """Until the default admin/admin password is changed, nothing but the change-password page works."""
    path = request.url.path
    if auth.must_change and not path.startswith(OPEN_PATHS):
        if request.method == "GET" and path in ("/", "/sites"):
            return RedirectResponse("/change-password", 303)  # which bounces to /login if not logged in
        return JSONResponse({"detail": "The admin password must be changed first (log in to the web app)."}, 403)
    return await call_next(request)


def _logged_in(request: Request) -> bool:
    return bool(request.session.get("user")) and request.session.get("pwv") == auth.version


def require_user(request: Request):
    if not _logged_in(request):
        raise HTTPException(401, "Log in first")


def require_token(request: Request):
    auth = request.headers.get("authorization", "")
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else request.headers.get("x-api-key", "")
    if not token or not hmac.compare_digest(token, API_TOKEN):
        raise HTTPException(401, "Bad or missing API token")


def user_or_token(request: Request):
    if _logged_in(request):
        return
    require_token(request)


# ---------------------------------------------------------------- models
class OtherCode(BaseModel):
    value: str
    format: str = ""
    kind: str = ""
    label: str = ""


class Device(BaseModel):
    model: str = ""
    part_number: str = ""
    serial: str = ""
    mac: str = ""
    upc: str = ""
    location: str = ""
    notes: str = ""
    other: list[OtherCode] = Field(default_factory=list)


class ScanBatch(BaseModel):
    source: str = Field("", description="Phone name, e.g. 'Pixel 8'")
    location: str = ""
    note: str = ""
    project_id: int | None = None
    room_id: int | None = None
    devices: list[Device]


class ItemPatch(BaseModel):
    model: str | None = None
    part_number: str | None = None
    serial: str | None = None
    mac: str | None = None
    upc: str | None = None
    location: str | None = None
    notes: str | None = None


class DeleteReq(BaseModel):
    ids: list[int]


# ---------------------------------------------------------------- pages
@app.get("/healthz")
def healthz():
    return {"ok": True, "version": VERSION}


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    if not _logged_in(request):
        return RedirectResponse("/login", 303)
    return FileResponse(STATIC / "index.html")


@app.get("/login", response_class=HTMLResponse)
def login_page():
    return FileResponse(STATIC / "login.html")


@app.post("/login")
async def login(request: Request, username: str = Form("admin"), password: str = Form(...)):
    if auth.verify(username, password):
        request.session.clear()
        request.session["user"] = "admin"
        request.session["pwv"] = auth.version
        return RedirectResponse("/change-password" if auth.must_change else "/", 303)
    await asyncio.sleep(1)  # brute-forcers can wait like the rest of us
    return RedirectResponse("/login?bad=1", 303)


@app.get("/change-password", response_class=HTMLResponse)
def change_password_page(request: Request):
    if not _logged_in(request):
        return RedirectResponse("/login", 303)
    return FileResponse(STATIC / "change-password.html")


@app.post("/change-password")
def change_password(request: Request, current: str = Form(...), new: str = Form(...), confirm: str = Form(...)):
    if not _logged_in(request):
        return RedirectResponse("/login", 303)
    err = auth.change(current, new, confirm)
    if err:
        from urllib.parse import quote
        return RedirectResponse(f"/change-password?err={quote(err)}", 303)
    request.session["pwv"] = auth.version  # keep this session, every other one is now void
    return RedirectResponse("/?changed=1", 303)


@app.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", 303)


# ---------------------------------------------------------------- phone API
@app.get("/api/v1/ping", dependencies=[Depends(require_token)])
def ping():
    return {"ok": True, "app": "deployment-team-tools", "version": VERSION}


@app.post("/api/v1/scans", dependencies=[Depends(require_token)])
def post_scans(batch: ScanBatch):
    devices = [d for d in batch.devices
               if any([d.serial, d.mac, d.model, d.part_number, d.upc, d.other])]
    if not devices:
        raise HTTPException(400, "No devices with any codes in this batch")
    location = batch.location
    if batch.project_id and not location:
        ctx = sites.project_ctx(batch.project_id)
        room = sites._one("SELECT name FROM rooms WHERE id = ?", batch.room_id) if batch.room_id else None
        if ctx:
            location = " / ".join(x for x in [ctx["client"], ctx["site"], room["name"] if room else ""] if x)
    result = db.add_batch(batch.source, location, batch.note, [d.model_dump() for d in devices])
    if batch.project_id or batch.room_id:
        with db.lock, db.conn:
            db.conn.execute("UPDATE batches SET project_id = ?, room_id = ? WHERE id = ?",
                            (batch.project_id, batch.room_id, result["batch_id"]))
            db.conn.execute("UPDATE items SET project_id = ?, room_id = ? WHERE batch_id = ?",
                            (batch.project_id, batch.room_id, result["batch_id"]))
    return result


# ---------------------------------------------------------------- UI API
@app.get("/api/items", dependencies=[Depends(user_or_token)])
def items(batch_id: int | None = None, q: str = "", project_id: int | None = None):
    return {"items": _enrich(db.list_items(batch_id, q, project_id)), "batches": db.list_batches()}


def _enrich(rows: list[dict]) -> list[dict]:
    """Attach label-photo ids and Client / Site / Project / Room text to scan rows."""
    label_photos: dict[int, list[int]] = {}
    for r in db.conn.execute("SELECT id, batch_id FROM photos WHERE phase = 'label' ORDER BY seq"):
        label_photos.setdefault(r["batch_id"], []).append(r["id"])
    rooms = {r["id"]: r["name"] for r in db.conn.execute("SELECT id, name FROM rooms")}
    ctx_cache: dict[int, dict | None] = {}
    for it in rows:
        it["photos"] = label_photos.get(it.get("batch_id"), [])
        pid = it.get("project_id")
        if pid:
            if pid not in ctx_cache:
                ctx_cache[pid] = sites.project_ctx(pid)
            ctx = ctx_cache[pid]
            it["project"] = " / ".join(x for x in [ctx["client"], ctx["site"], ctx["project"]]) if ctx else ""
        else:
            it["project"] = ""
        it["room"] = rooms.get(it.get("room_id"), "")
    return rows


@app.patch("/api/items/{item_id}", dependencies=[Depends(require_user)])
def patch_item(item_id: int, patch: ItemPatch):
    item = db.update_item(item_id, patch.model_dump(exclude_none=True))
    if not item:
        raise HTTPException(404, "No such item")
    return item


@app.post("/api/items/delete", dependencies=[Depends(require_user)])
def delete_items(req: DeleteReq):
    return {"deleted": db.delete_items(req.ids)}


@app.post("/api/items", dependencies=[Depends(require_user)])
def add_manual(dev: Device):
    return db.add_batch("web (manual)", dev.location, "", [dev.model_dump()])


@app.get("/export.xlsx", dependencies=[Depends(user_or_token)])
def export(batch_id: int | None = None, q: str = "", project_id: int | None = None):
    rows = list(reversed(_enrich(db.list_items(batch_id, q, project_id))))  # oldest first reads nicer in Excel
    name = f"barcode-scans-{datetime.now():%Y%m%d-%H%M}" + (f"-batch{batch_id}" if batch_id else "") + ".xlsx"
    return Response(build_xlsx(rows, PUBLIC_URL),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


def _server_url(request: Request) -> str:
    if PUBLIC_URL:
        return PUBLIC_URL
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    host = request.headers.get("x-forwarded-host", request.headers.get("host", request.url.netloc))
    return f"{proto}://{host}"


@app.get("/api/pair", dependencies=[Depends(require_user)])
def pair_info(request: Request):
    url = _server_url(request)
    return {"url": url, "payload": json.dumps({"mbs": 1, "url": url, "token": API_TOKEN})}


@app.get("/pair.svg", dependencies=[Depends(require_user)])
def pair_qr(request: Request):
    """QR the phone scans to configure itself (server URL + token). Treat it like a password."""
    payload = json.dumps({"mbs": 1, "url": _server_url(request), "token": API_TOKEN})
    img = qrcode.make(payload, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2)
    buf = io.BytesIO()
    img.save(buf)
    return Response(buf.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------- photos
@app.post("/api/v1/photos", dependencies=[Depends(user_or_token)])
async def upload_photo(
    file: UploadFile = File(...),
    phase: str = Form(...),
    project_id: int | None = Form(None),
    room_id: int | None = Form(None),
    batch_id: int | None = Form(None),
    note: str = Form(""),
    source: str = Form(""),
    taken_at: str = Form(""),
):
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "Photo too large (25 MB max)")
    try:
        jpeg = normalize_jpeg(data)
    except Exception as e:  # noqa: BLE001 - Pillow raises many things
        raise HTTPException(400, f"Not an image: {e}") from e
    if phase == "label":
        if not batch_id:
            raise HTTPException(400, "Label photos need batch_id")
        b = db.conn.execute("SELECT project_id, room_id FROM batches WHERE id = ?", (batch_id,)).fetchone()
        if not b:
            raise HTTPException(404, "Unknown batch")
        project_id, room_id = b["project_id"], b["room_id"]
    elif not project_id:
        raise HTTPException(400, "Before/after photos need project_id")
    try:
        return sites.add_photo(jpeg, phase, project_id, room_id, batch_id, note, source, taken_at)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.get("/api/v1/projects/{project_id}/photos", dependencies=[Depends(user_or_token)])
def project_photos(project_id: int):
    ctx = sites.project_ctx(project_id)
    if not ctx:
        raise HTTPException(404, "No such project")
    return {"project": ctx, "photos": sites.photos(project_id=project_id)}


@app.get("/api/batches/{batch_id}/photos", dependencies=[Depends(user_or_token)])
def batch_photos(batch_id: int):
    return {"photos": sites.photos(batch_id=batch_id)}


@app.delete("/api/photos/{photo_id}", dependencies=[Depends(require_user)])
def delete_photo(photo_id: int):
    if not sites.delete_photo(photo_id):
        raise HTTPException(404, "No such photo")
    (THUMBS / f"{photo_id}.jpg").unlink(missing_ok=True)
    return {"ok": True}


def _photo_file(photo_id: int) -> tuple[dict, Path]:
    p = sites.photo(photo_id)
    if not p or not (PHOTOS_DIR / p["path"]).exists():
        raise HTTPException(404, "No such photo")
    return p, PHOTOS_DIR / p["path"]


@app.get("/photos/{photo_id}", dependencies=[Depends(user_or_token)])
def photo_full(photo_id: int, download: int = 0):
    p, path = _photo_file(photo_id)
    disp = "attachment" if download else "inline"
    return FileResponse(path, media_type="image/jpeg", filename=p["filename"], content_disposition_type=disp)


@app.get("/photos/{photo_id}/thumb", dependencies=[Depends(user_or_token)])
def photo_thumb(photo_id: int):
    _, path = _photo_file(photo_id)
    t = THUMBS / f"{photo_id}.jpg"
    if not t.exists() or t.stat().st_mtime < path.stat().st_mtime:
        THUMBS.mkdir(parents=True, exist_ok=True)
        t.write_bytes(make_thumb(path.read_bytes()))
    return FileResponse(t, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@app.get("/projects/{project_id}/report", response_class=HTMLResponse, dependencies=[Depends(require_user)])
def project_report(project_id: int):
    ctx = sites.project_ctx(project_id)
    if not ctx:
        raise HTTPException(404, "No such project")
    rooms = [dict(r) for r in db.conn.execute("SELECT * FROM rooms WHERE site_id = ? ORDER BY name", (ctx["site_id"],))]
    items = [dict(r) for r in db.conn.execute(
        "SELECT * FROM items WHERE project_id = ? ORDER BY room_id, id", (project_id,))]
    return render_report(ctx, rooms, sites.photos(project_id=project_id), items, sites.notes(project_id))


@app.get("/projects/{project_id}/photos.zip", dependencies=[Depends(require_user)])
def project_zip(project_id: int):
    import zipfile

    ctx = sites.project_ctx(project_id)
    if not ctx:
        raise HTTPException(404, "No such project")
    photos = sites.photos(project_id=project_id)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:  # JPEGs don't compress; don't waste CPU pretending
        for p in photos:
            f = PHOTOS_DIR / p["path"]
            if f.exists():
                z.write(f, arcname=p["path"])
    buf.seek(0)
    from .sites import clean
    name = " - ".join(clean(x) for x in (ctx["client"], ctx["site"], ctx["project"])) + ".zip"
    return StreamingResponse(buf, media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---------------------------------------------------------------- notes
class NoteIn(BaseModel):
    text: str
    project_id: int
    room_id: int | None = None
    source: str = ""


@app.get("/api/v1/projects/{project_id}/notes", dependencies=[Depends(user_or_token)])
def list_notes(project_id: int):
    return {"notes": sites.notes(project_id)}


@app.post("/api/v1/notes", dependencies=[Depends(user_or_token)])
def add_note(n: NoteIn):
    try:
        return sites.save_note(None, n.project_id, n.room_id, n.text, n.source)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.patch("/api/v1/notes/{note_id}", dependencies=[Depends(user_or_token)])
def edit_note(note_id: int, n: NoteIn):
    try:
        return sites.save_note(note_id, n.project_id, n.room_id, n.text, n.source)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except KeyError as e:
        raise HTTPException(404, "No such note") from e


@app.delete("/api/v1/notes/{note_id}", dependencies=[Depends(require_user)])
def remove_note(note_id: int):
    sites.delete_note(note_id)
    return {"ok": True}


@app.get("/sites", response_class=HTMLResponse)
def sites_page(request: Request):
    if not _logged_in(request):
        return RedirectResponse("/login", 303)
    return FileResponse(STATIC / "sites.html")


# ---------------------------------------------------------------- clients / sites / projects / rooms
KINDS = {"clients": "client", "sites": "site", "projects": "project", "rooms": "room"}


class NewThing(BaseModel):
    name: str
    parent_id: int | None = None   # client_id for sites, site_id for projects and rooms
    extra: str = ""                # client notes / site address


class EditThing(BaseModel):
    name: str
    extra: str | None = None
    status: str | None = None


@app.get("/api/v1/tree", dependencies=[Depends(user_or_token)])
def tree():
    return {"clients": sites.tree()}


@app.post("/api/v1/{kind}", dependencies=[Depends(user_or_token)])
def create_thing(kind: str, body: NewThing):
    if kind not in KINDS:
        raise HTTPException(404, "Unknown type")
    if KINDS[kind] != "client" and not body.parent_id:
        raise HTTPException(400, "parent_id is required")
    try:
        return sites.create(KINDS[kind], body.name, body.parent_id, body.extra)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.patch("/api/v1/{kind}/{obj_id}", dependencies=[Depends(require_user)])
def edit_thing(kind: str, obj_id: int, body: EditThing):
    if kind not in KINDS:
        raise HTTPException(404, "Unknown type")
    try:
        return sites.rename(KINDS[kind], obj_id, body.name, body.extra, body.status)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except KeyError as e:
        raise HTTPException(404, "Not found") from e


@app.delete("/api/v1/{kind}/{obj_id}", dependencies=[Depends(require_user)])
def delete_thing(kind: str, obj_id: int):
    if kind not in KINDS:
        raise HTTPException(404, "Unknown type")
    sites.delete(KINDS[kind], obj_id)
    return {"ok": True}


