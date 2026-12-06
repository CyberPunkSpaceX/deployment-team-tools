"""Deployment Team Tools web app.

Humans log in (admin or deployer), pick Client > Site > Global or Project, and work there:
barcode scans, before/after photos, notes, client report. Phones pair per device and act as
the user they were paired for. Deployers only ever see their assigned clients/projects.
"""
import asyncio
import io
import json
import hashlib
import re
import os
import secrets
import threading
import time
import zipfile
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urlencode

import qrcode
import qrcode.image.svg
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.sessions import SessionMiddleware

from .auth import Auth, Principal
from .db import DB
from .export import build_xlsx
from .media import make_thumb, normalize_jpeg
from .report import render_report
from .seed import load_sample, remove_sample
from .sharepoint import GraphError, SharePoint, data_uri
from .sites import Sites, clean
from .timelog import TimeLog
from .signoff import SignOffs
from .labels import LAYOUT_NAMES, build_labels
from .inventory import SAMPLE_CLIENT, InvError, Inventory
from .once import Once, valid_ref

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
STATIC = Path(__file__).parent / "static"
VERSION = os.environ.get("APP_VERSION", "dev")


def _secret(name: str) -> str:
    """Read NAME from env, else a generated file in DATA_DIR."""
    if os.environ.get(name):
        return os.environ[name].strip()
    p = DATA_DIR / f".{name.lower()}"
    if not p.exists():
        p.write_text(secrets.token_urlsafe(32))
        p.chmod(0o600)
    return p.read_text().strip()


DATA_DIR.mkdir(parents=True, exist_ok=True)
db = DB(DATA_DIR / "scanner.db")
PHOTOS_DIR = Path(os.environ.get("PHOTOS_DIR", str(DATA_DIR / "photos")))
sites = Sites(db, PHOTOS_DIR)
timelog = TimeLog(db)
signoffs = SignOffs(db)
once = Once(db)
auth = Auth(db)  # admin/admin on a fresh install, must be changed at first login
THUMBS = DATA_DIR / "thumbs"
MAX_UPLOAD = 25 * 1024 * 1024
SESSION_SECRET = _secret("SESSION_SECRET")
PUBLIC_URL = os.environ.get("PUBLIC_URL", "").rstrip("/")

app = FastAPI(title="Deployment Team Tools", version=VERSION, docs_url="/api/docs", redoc_url=None)
app.add_middleware(SessionMiddleware, secret_key=SESSION_SECRET, same_site="lax",
                   https_only=os.environ.get("COOKIE_SECURE", "0") == "1", max_age=60 * 60 * 24 * 30)
app.mount("/static", StaticFiles(directory=STATIC), name="static")

LOCKED = "Change your password first (log in to the web app)."


# ================================================================ who is asking
def _session_principal(request: Request) -> Principal | None:
    uid = request.session.get("uid")
    if not uid:
        return None
    p = auth.principal(uid)
    u = auth.user(uid) if p else None
    if not p or request.session.get("pwv") != u["changed_at"]:
        return None  # password changed or user disabled since this session started
    return p


def _token_principal(request: Request) -> Principal | None:
    h = request.headers.get("authorization", "")
    token = h[7:].strip() if h.lower().startswith("bearer ") else request.headers.get("x-api-key", "")
    return auth.from_token(token)


def current(request: Request) -> Principal:
    """Logged-in user or paired phone. Locked out (403) until the default password is changed."""
    p = _session_principal(request) or _token_principal(request)
    if not p:
        raise HTTPException(401, "Log in or pair this phone first")
    if p.device_id and request.headers.get("x-app-version"):
        auth.note_app_version(p.device_id, request.headers["x-app-version"])
    if p.must_change:
        raise HTTPException(403, LOCKED)
    return p


def client_ref(request: Request) -> str:
    """X-Client-Ref from the phone's offline queue: same ref twice = same answer, no twin rows."""
    return valid_ref(request.headers.get("x-client-ref"))


def web_user(request: Request) -> Principal:
    p = _session_principal(request)
    if not p:
        raise HTTPException(401, "Log in first")
    if p.must_change:
        raise HTTPException(403, LOCKED)
    return p


def admin_user(p: Principal = Depends(web_user)) -> Principal:
    if not p.is_admin:
        raise HTTPException(403, "Admins only")
    return p


def can_project(p: Principal, project_id: int | None) -> bool:
    allowed = auth.allowed_projects(p)
    return allowed is None or (project_id is not None and project_id in allowed)


def need_project(p: Principal, project_id: int | None):
    if project_id is None or not sites.project_ctx(project_id):
        raise HTTPException(404, "No such project")
    if not can_project(p, project_id):
        raise HTTPException(403, "You don't have access to that project")


def _page(request: Request, file: str, admin: bool = False):
    p = _session_principal(request)
    if not p:
        return RedirectResponse("/login", 303)
    if p.must_change:
        return RedirectResponse("/change-password", 303)
    if admin and not p.is_admin:
        return RedirectResponse("/", 303)
    return FileResponse(STATIC / file)


# ================================================================ models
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


# ================================================================ pages + login
@app.get("/healthz")
def healthz():
    return {"ok": True, "version": VERSION}


@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    return _page(request, "home.html")


@app.get("/work", response_class=HTMLResponse)
def work(request: Request):
    return _page(request, "work.html")


@app.get("/scans", response_class=HTMLResponse)
def all_scans(request: Request):
    return _page(request, "index.html")


@app.get("/admin", response_class=HTMLResponse)
def admin_page(request: Request):
    return _page(request, "admin.html", admin=True)


@app.get("/sites")
def old_sites_page():
    return RedirectResponse("/", 303)


@app.get("/pair-phone", response_class=HTMLResponse)
def pair_phone_page():
    """Landing page for a pairing QR scanned with a normal camera app. The token sits in the #fragment,
    so it never reaches the server or proxy logs; the page turns it into an "Open in app" link."""
    return FileResponse(STATIC / "pair-phone.html")


@app.get("/login", response_class=HTMLResponse)
def login_page():
    return FileResponse(STATIC / "login.html")


@app.post("/login")
async def login(request: Request, username: str = Form("admin"), password: str = Form(...)):
    u = auth.login(username, password)
    if u:
        request.session.clear()
        request.session["uid"] = u["id"]
        request.session["pwv"] = u["changed_at"]
        return RedirectResponse("/change-password" if u["must_change"] else "/", 303)
    await asyncio.sleep(1)  # brute-forcers can wait like the rest of us
    return RedirectResponse("/login?bad=1", 303)


@app.get("/change-password", response_class=HTMLResponse)
def change_password_page(request: Request):
    if not _session_principal(request):
        return RedirectResponse("/login", 303)
    return FileResponse(STATIC / "change-password.html")


@app.post("/change-password")
def change_password(request: Request, current_pw: str = Form(..., alias="current"), new: str = Form(...),
                    confirm: str = Form(...)):
    p = _session_principal(request)
    if not p:
        return RedirectResponse("/login", 303)
    err = auth.change_password(p.user_id, current_pw, new, confirm)
    if err:
        return RedirectResponse(f"/change-password?err={quote(err)}", 303)
    request.session["pwv"] = auth.user(p.user_id)["changed_at"]  # keep this session; others are void
    return RedirectResponse("/?changed=1", 303)


@app.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", 303)


@app.get("/api/me")
def me(p: Principal = Depends(web_user)):
    return {"id": p.user_id, "username": p.username, "role": p.role}


# ================================================================ tree (filtered per user)
def visible_tree(p: Principal) -> list[dict]:
    tree = sites.tree()
    allowed = auth.allowed_projects(p)
    if allowed is None:
        return tree
    full = auth.allowed_clients_full(p) or set()
    out = []
    for c in tree:
        whole = c["id"] in full
        c_sites = []
        for s in c["sites"]:
            s["projects"] = [pr for pr in s["projects"] if pr["id"] in allowed]
            if whole or s["projects"]:
                c_sites.append(s)
        if c_sites:
            c["sites"] = c_sites
            c["full_access"] = whole
            out.append(c)
    return out


@app.get("/api/v1/tree")
def tree(p: Principal = Depends(current)):
    return {"clients": visible_tree(p), "role": p.role}


KINDS = {"clients": "client", "sites": "site", "projects": "project", "rooms": "room"}


class NewThing(BaseModel):
    name: str
    parent_id: int | None = None   # client_id for sites, site_id for projects and rooms
    extra: str = ""                # client notes / site address


class EditThing(BaseModel):
    name: str
    extra: str | None = None
    status: str | None = None


def _site_client(site_id: int | None) -> int | None:
    r = db.conn.execute("SELECT client_id FROM sites WHERE id = ?", (site_id,)).fetchone()
    return r[0] if r else None


# ================================================================ scans
@app.get("/api/v1/ping")
def ping(p: Principal = Depends(current)):
    return {"ok": True, "app": "deployment-team-tools", "version": VERSION, "user": p.username, "role": p.role}


@app.post("/api/v1/scans")
def post_scans(batch: ScanBatch, p: Principal = Depends(current), ref: str = Depends(client_ref)):
    if (prev := once.get(p.user_id, ref)) is not None:
        return prev
    devices = [d for d in batch.devices if any([d.serial, d.mac, d.model, d.part_number, d.upc, d.other, d.notes])]
    if not devices:
        raise HTTPException(400, "No devices with any codes in this batch")
    if batch.project_id:
        need_project(p, batch.project_id)
    location = batch.location
    if batch.project_id and not location:
        ctx = sites.project_ctx(batch.project_id)
        room = sites._one("SELECT name FROM rooms WHERE id = ?", batch.room_id) if batch.room_id else None
        location = " / ".join(x for x in [ctx["client"], ctx["site"], room["name"] if room else ""] if x)
    source = batch.source or p.username
    result = db.add_batch(source, location, batch.note, [d.model_dump() for d in devices])
    # Friendly version of result["duplicates"] for the phone's "already scanned at…" warning
    result["warnings"] = [{"item_id": new_id, "seen": _seen(p, old)} for new_id, old in result["duplicates"].items()]
    with db.lock, db.conn:
        db.conn.execute("UPDATE batches SET project_id = ?, room_id = ?, user_id = ? WHERE id = ?",
                        (batch.project_id, batch.room_id, p.user_id, result["batch_id"]))
        db.conn.execute("UPDATE items SET project_id = ?, room_id = ? WHERE batch_id = ?",
                        (batch.project_id, batch.room_id, result["batch_id"]))
    return once.put(p.user_id, ref, "scan", result)


def _visible_items(p: Principal, rows: list[dict]) -> list[dict]:
    allowed = auth.allowed_projects(p)
    if allowed is None:
        return rows
    return [r for r in rows if r.get("project_id") in allowed or
            (r.get("project_id") is None and r.get("batch_user_id") == p.user_id)]


def _site_projects(site_id: int) -> set[int]:
    return {r[0] for r in db.conn.execute("SELECT id FROM projects WHERE site_id = ?", (site_id,))}


def _query_items(p: Principal, batch_id=None, q="", project_id=None, site_id=None) -> list[dict]:
    if project_id is not None:
        need_project(p, project_id)
    rows = db.list_items(batch_id, q, project_id)
    if site_id is not None:
        ids = _site_projects(site_id)
        rows = [r for r in rows if r.get("project_id") in ids]
    return _enrich(_visible_items(p, rows))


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


def _seen(p: Principal, ids: list[int]) -> list[dict]:
    """'Already scanned at…' for a set of item ids, without leaking clients the user can't see."""
    rooms = {r["id"]: r["name"] for r in db.conn.execute("SELECT id, name FROM rooms")}
    out = []
    for r in db.seen_elsewhere(ids):
        if r["project_id"] and not can_project(p, r["project_id"]):
            where = "another client's project (you don't have access)"
        elif r["project_id"]:
            ctx = sites.project_ctx(r["project_id"]) or {}
            where = " / ".join(x for x in [ctx.get("client"), ctx.get("site"), ctx.get("project"),
                                           rooms.get(r["room_id"], "")] if x)
        else:
            where = r["location"] or "no project"
        out.append({"item_id": r["id"], "where": where, "when": r["created_at"][:10], "model": r["model"],
                    "serial": r["serial"], "mac": r["mac"]})
    return out


class CheckDevice(BaseModel):
    serial: str = Field("", max_length=200)
    mac: str = Field("", max_length=200)


class CheckReq(BaseModel):
    devices: list[CheckDevice] = Field(..., max_length=500)


@app.post("/api/v1/check")
def check_devices(req: CheckReq, p: Principal = Depends(current)):
    """Phone asks before sending: which of these serials/MACs are already in the system, and where."""
    hits = []
    for i, d in enumerate(req.devices):
        ids = db.find_duplicates(d.serial, d.mac)
        if ids:
            hits.append({"index": i, "serial": d.serial, "mac": d.mac, "seen": _seen(p, ids)})
    return {"hits": hits}


@app.get("/api/items")
def items(batch_id: int | None = None, q: str = "", project_id: int | None = None, site_id: int | None = None,
          p: Principal = Depends(current)):
    rows = _query_items(p, batch_id, q, project_id, site_id)
    for r in rows:
        if r.get("duplicate"):
            r["dup_seen"] = _seen(p, db.find_duplicates(r["serial"], r["mac"], exclude=r["id"]))
    batch_ids = {r["batch_id"] for r in rows}
    batches = [b for b in db.list_batches() if p.is_admin or b["id"] in batch_ids]
    return {"items": rows, "batches": batches}


@app.get("/api/labels/layouts")
def label_layouts(_: Principal = Depends(current)):
    return {"layouts": [{"id": k, "name": v} for k, v in LAYOUT_NAMES.items()]}


@app.get("/labels.pdf")
def labels_pdf(ids: str = "", q: str = "", project_id: int | None = None, site_id: int | None = None, layout: str = "letter-30",
               header: str = "", qr: int = 1, skip: int = 0, outline: int = 0, p: Principal = Depends(current)):
    """Labels for chosen rows (ids=1,2,3) or everything in a project/site the user can see."""
    rows = list(reversed(_query_items(p, None, q, project_id, site_id)))   # oldest first = scan order
    if ids:
        want = {int(x) for x in ids.split(",") if x.strip().isdigit()}
        rows = [r for r in rows if r["id"] in want]
    try:
        pdf = build_labels(rows[:2000], layout, header.strip()[:60], bool(qr), skip, bool(outline))
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": 'inline; filename="labels.pdf"'})


def _need_item(p: Principal, item_id: int):
    row = next((r for r in db.list_items() if r["id"] == item_id), None)
    if not row or not _visible_items(p, [row]):
        raise HTTPException(404, "No such item")


@app.patch("/api/items/{item_id}")
def patch_item(item_id: int, patch: ItemPatch, p: Principal = Depends(web_user)):
    _need_item(p, item_id)
    return db.update_item(item_id, patch.model_dump(exclude_none=True))


@app.post("/api/items/delete")
def delete_items(req: DeleteReq, p: Principal = Depends(web_user)):
    for i in req.ids:
        _need_item(p, i)
    return {"deleted": db.delete_items(req.ids)}


class ManualRow(Device):
    project_id: int | None = None


@app.post("/api/items")
def add_manual(dev: ManualRow, p: Principal = Depends(web_user)):
    row = Device(**{**dev.model_dump(exclude={"project_id"}), "notes": dev.notes or "added by hand"})
    return post_scans(ScanBatch(source=f"web ({p.username})", location=dev.location, project_id=dev.project_id,
                                devices=[row]), p)


@app.get("/export.xlsx")
def export(batch_id: int | None = None, q: str = "", project_id: int | None = None, site_id: int | None = None,
           p: Principal = Depends(current)):
    rows = list(reversed(_query_items(p, batch_id, q, project_id, site_id)))  # oldest first reads nicer in Excel
    tag = f"-project{project_id}" if project_id else f"-site{site_id}" if site_id else f"-batch{batch_id}" if batch_id else ""
    name = f"barcode-scans-{datetime.now():%Y%m%d-%H%M}{tag}.xlsx"
    return Response(build_xlsx(rows, PUBLIC_URL),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ================================================================ phones
def _server_url(request: Request) -> str:
    if PUBLIC_URL:
        return PUBLIC_URL
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    host = request.headers.get("x-forwarded-host", request.headers.get("host", request.url.netloc))
    return f"{proto}://{host}"


class PairReq(BaseModel):
    name: str = "Phone"
    user_id: int | None = None   # admins may pair a phone for someone else


# Short pairing codes: typed into the app when scanning isn't an option. In memory on purpose
# (single replica, 10-minute life, one use); a restart just means "make a new QR".
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"   # no 0/O, 1/I/L
CODE_TTL = 600
_codes: dict[str, tuple[str, float]] = {}
_code_fails: list[float] = []
_code_lock = threading.Lock()


def _new_code(token: str) -> str:
    code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
    with _code_lock:
        t = time.time()
        for k in [k for k, (_, exp) in _codes.items() if exp < t]:
            _codes.pop(k, None)
        _codes[code] = (token, t + CODE_TTL)
    return f"{code[:4]}-{code[4:]}"


class ClaimReq(BaseModel):
    code: str = Field(..., max_length=32)


@app.post("/api/v1/pair/claim")
def claim_code(req: ClaimReq, request: Request):
    """Swap a short pairing code for the phone's token. No login: the code is the secret."""
    code = "".join(ch for ch in req.code.upper() if ch.isalnum())
    with _code_lock:
        t = time.time()
        _code_fails[:] = [f for f in _code_fails if f > t - 600]
        if len(_code_fails) >= 20:
            raise HTTPException(429, "Too many wrong codes. Wait 10 minutes and make a new QR.")
        hit = _codes.pop(code, None)
        if not hit or hit[1] < t:
            _code_fails.append(t)
            raise HTTPException(404, "That code is wrong or expired (codes last 10 minutes). Make a new one with 📱 Pair my phone.")
    return {"url": _server_url(request), "token": hit[0]}


@app.post("/api/pair")
def pair(req: PairReq, request: Request, p: Principal = Depends(web_user)):
    """Create a phone token and return a QR (SVG) holding url + token. The token is shown only now."""
    uid = req.user_id if (req.user_id and p.is_admin) else p.user_id
    if not auth.user(uid):
        raise HTTPException(404, "No such user")
    dev, token = auth.pair_device(uid, req.name)
    # An https link (not raw JSON) so a normal camera app opens a helpful page instead of gibberish.
    payload = f"{_server_url(request)}/pair-phone#{token}"
    img = qrcode.make(payload, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2)
    buf = io.BytesIO()
    img.save(buf)
    app_link = "dtt://pair?" + urlencode({"url": _server_url(request), "token": token})
    return {"device": dev, "url": _server_url(request), "svg": buf.getvalue().decode(), "app_link": app_link,
            "code": _new_code(token)}


@app.get("/api/devices")
def my_devices(p: Principal = Depends(web_user)):
    return {"devices": auth.list_devices(None if p.is_admin else p.user_id)}


@app.post("/api/devices/{device_id}/revoke")
def revoke(device_id: int, p: Principal = Depends(web_user)):
    d = auth.device(device_id)
    if not d or (not p.is_admin and d["user_id"] != p.user_id):
        raise HTTPException(404, "No such phone")
    auth.revoke_device(device_id)
    return {"ok": True}


# ================================================================ admin: users
class NewUser(BaseModel):
    username: str
    display_name: str = ""
    role: str = "deployer"
    temp_password: str
    client_ids: list[int] = Field(default_factory=list)
    project_ids: list[int] = Field(default_factory=list)


class EditUser(BaseModel):
    role: str | None = None
    display_name: str | None = None
    active: bool | None = None
    client_ids: list[int] | None = None
    project_ids: list[int] | None = None
    reset_password: str | None = None


@app.get("/api/admin/users")
def list_users(_: Principal = Depends(admin_user)):
    return {"users": auth.list_users()}


@app.post("/api/admin/users")
def create_user(u: NewUser, _: Principal = Depends(admin_user)):
    try:
        new = auth.create_user(u.username, u.display_name, u.role, u.temp_password)
        auth.update_user(new["id"], client_ids=u.client_ids, project_ids=u.project_ids)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"id": new["id"]}


@app.patch("/api/admin/users/{user_id}")
def edit_user(user_id: int, u: EditUser, p: Principal = Depends(admin_user)):
    if user_id == p.user_id and (u.active is False or (u.role and u.role != "admin")):
        raise HTTPException(400, "You can't demote or disable yourself. Have another admin do it.")
    try:
        auth.update_user(user_id, **u.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except KeyError as e:
        raise HTTPException(404, "No such user") from e
    return {"ok": True}


# ================================================================ photos
@app.post("/api/v1/photos")
async def upload_photo(
    file: UploadFile = File(...),
    phase: str = Form(...),
    project_id: int | None = Form(None),
    room_id: int | None = Form(None),
    batch_id: int | None = Form(None),
    note: str = Form(""),
    source: str = Form(""),
    taken_at: str = Form(""),
    task_id: int | None = Form(None),    # photo proof: attaches to the task and ticks it off
    p: Principal = Depends(current),
    ref: str = Depends(client_ref),
):
    if (prev := once.get(p.user_id, ref)) is not None:
        return prev
    task = sites.task(task_id) if task_id else None
    if task_id and (not task or task["project_id"] != project_id):
        raise HTTPException(400, "That task isn't in this project")
    if phase == "label":
        if not batch_id:
            raise HTTPException(400, "Label photos need batch_id")
        b = db.conn.execute("SELECT project_id, room_id, user_id FROM batches WHERE id = ?", (batch_id,)).fetchone()
        if not b:
            raise HTTPException(404, "Unknown batch")
        if not (p.is_admin or b["user_id"] == p.user_id or (b["project_id"] and can_project(p, b["project_id"]))):
            raise HTTPException(403, "Not your batch")
        project_id, room_id = b["project_id"], b["room_id"]
    elif not project_id:
        raise HTTPException(400, "Before/after photos need project_id")
    else:
        need_project(p, project_id)
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "Photo too large (25 MB max)")
    try:
        jpeg = normalize_jpeg(data)
    except Exception as e:  # noqa: BLE001 - Pillow raises many things
        raise HTTPException(400, f"Not an image: {e}") from e
    try:
        ph = sites.add_photo(jpeg, phase, project_id, room_id, batch_id, note, source or p.username, taken_at)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if task:
        ph["task"] = sites.update_task(task["id"], {"done": True, "photo_id": ph["id"]}, source or p.username)
    return once.put(p.user_id, ref, "photo", ph)


@app.get("/api/v1/projects/{project_id}/photos")
def project_photos(project_id: int, p: Principal = Depends(current)):
    need_project(p, project_id)
    return {"project": sites.project_ctx(project_id), "photos": sites.photos(project_id=project_id)}


def _photo_file(p: Principal, photo_id: int) -> tuple[dict, Path]:
    ph = sites.photo(photo_id)
    if not ph or not (PHOTOS_DIR / ph["path"]).exists():
        raise HTTPException(404, "No such photo")
    if not p.is_admin:
        ok = ph["project_id"] and can_project(p, ph["project_id"])
        if not ok and ph["batch_id"]:
            b = db.conn.execute("SELECT user_id FROM batches WHERE id = ?", (ph["batch_id"],)).fetchone()
            ok = bool(b and b["user_id"] == p.user_id)
        if not ok:
            raise HTTPException(404, "No such photo")
    return ph, PHOTOS_DIR / ph["path"]


@app.delete("/api/photos/{photo_id}")
def delete_photo(photo_id: int, p: Principal = Depends(web_user)):
    _photo_file(p, photo_id)
    sites.delete_photo(photo_id)
    (THUMBS / f"{photo_id}.jpg").unlink(missing_ok=True)
    return {"ok": True}


class PhotoNote(BaseModel):
    note: str = Field("", max_length=2000)


@app.patch("/api/photos/{photo_id}")
def photo_note(photo_id: int, body: PhotoNote, p: Principal = Depends(current)):
    """Caption a photo ("rack 3 is full, needs a second PDU"); shows under it in the client report."""
    _photo_file(p, photo_id)
    with db.lock, db.conn:
        db.conn.execute("UPDATE photos SET note = ? WHERE id = ?", (body.note.strip(), photo_id))
    return {"ok": True, "note": body.note.strip()}


@app.post("/api/photos/{photo_id}/markup")
async def photo_markup(photo_id: int, file: UploadFile = File(...), p: Principal = Depends(current)):
    """Arrows and circles drawn on the photo. The original is kept; DELETE puts it back."""
    _photo_file(p, photo_id)
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "Image too large (25 MB max)")
    try:
        jpeg = normalize_jpeg(data)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"Not an image: {e}") from e
    ph = sites.set_markup(photo_id, jpeg)
    (THUMBS / f"{photo_id}.jpg").unlink(missing_ok=True)
    return ph


@app.delete("/api/photos/{photo_id}/markup")
def photo_markup_clear(photo_id: int, p: Principal = Depends(current)):
    _photo_file(p, photo_id)
    ph = sites.clear_markup(photo_id)
    (THUMBS / f"{photo_id}.jpg").unlink(missing_ok=True)
    return ph


@app.get("/photos/{photo_id}/original")
def photo_original(photo_id: int, p: Principal = Depends(current)):
    _, path = _photo_file(p, photo_id)
    orig = sites.original_path(photo_id)
    return FileResponse(orig if orig.exists() else path, media_type="image/jpeg")


@app.get("/photos/{photo_id}")
def photo_full(photo_id: int, download: int = 0, p: Principal = Depends(current)):
    ph, path = _photo_file(p, photo_id)
    disp = "attachment" if download else "inline"
    return FileResponse(path, media_type="image/jpeg", filename=ph["filename"], content_disposition_type=disp)


@app.get("/photos/{photo_id}/thumb")
def photo_thumb(photo_id: int, p: Principal = Depends(current)):
    _, path = _photo_file(p, photo_id)
    t = THUMBS / f"{photo_id}.jpg"
    if not t.exists() or t.stat().st_mtime < path.stat().st_mtime:
        THUMBS.mkdir(parents=True, exist_ok=True)
        t.write_bytes(make_thumb(path.read_bytes()))
    return FileResponse(t, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@app.get("/projects/{project_id}/report", response_class=HTMLResponse)
def project_report(project_id: int, time: int = 1, p: Principal = Depends(web_user)):
    need_project(p, project_id)
    ctx = sites.project_ctx(project_id)
    rooms = [dict(r) for r in db.conn.execute("SELECT * FROM rooms WHERE site_id = ? ORDER BY name", (ctx["site_id"],))]
    items_ = [dict(r) for r in db.conn.execute("SELECT * FROM items WHERE project_id = ? ORDER BY room_id, id", (project_id,))]
    return render_report(ctx, rooms, sites.photos(project_id=project_id), items_, sites.notes(project_id),
                         tasks=sites.tasks(project_id),
                         time=timelog.totals(timelog.entries(project_id)) if time else None,
                         signoff=_signoff_for_report(project_id))


@app.get("/projects/{project_id}/photos.zip")
def project_zip(project_id: int, p: Principal = Depends(web_user)):
    need_project(p, project_id)
    ctx = sites.project_ctx(project_id)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:  # JPEGs don't compress; don't waste CPU pretending
        for ph in sites.photos(project_id=project_id):
            f = PHOTOS_DIR / ph["path"]
            if f.exists():
                z.write(f, arcname=ph["path"])
    buf.seek(0)
    name = " - ".join(clean(x) for x in (ctx["client"], ctx["site"], ctx["project"])) + ".zip"
    return StreamingResponse(buf, media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ================================================================ notes
class NoteIn(BaseModel):
    text: str
    project_id: int
    room_id: int | None = None
    source: str = ""


@app.get("/api/v1/projects/{project_id}/notes")
def list_notes(project_id: int, p: Principal = Depends(current)):
    need_project(p, project_id)
    return {"notes": sites.notes(project_id)}


@app.get("/api/v1/sites/{site_id}/overview")
def site_overview(site_id: int, p: Principal = Depends(current)):
    """Global view of one site: every project the user can see, with counts and notes combined."""
    projects = [pr for c in visible_tree(p) for s in c["sites"] if s["id"] == site_id for pr in s["projects"]]
    notes = []
    for pr in projects:
        for n in sites.notes(pr["id"]):
            n["project"] = pr["name"]
            notes.append(n)
    notes.sort(key=lambda n: n["updated_at"], reverse=True)
    return {"projects": projects, "notes": notes}


@app.post("/api/v1/notes")
def add_note(n: NoteIn, p: Principal = Depends(current), ref: str = Depends(client_ref)):
    if (prev := once.get(p.user_id, ref)) is not None:
        return prev
    need_project(p, n.project_id)
    try:
        return once.put(p.user_id, ref, "note",
                        sites.save_note(None, n.project_id, n.room_id, n.text, n.source or p.username))
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.patch("/api/v1/notes/{note_id}")
def edit_note(note_id: int, n: NoteIn, p: Principal = Depends(current)):
    need_project(p, n.project_id)
    old = sites._one("SELECT project_id FROM notes WHERE id = ?", note_id)
    if not old:
        raise HTTPException(404, "No such note")
    need_project(p, old["project_id"])
    try:
        return sites.save_note(note_id, n.project_id, n.room_id, n.text, n.source or p.username)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


# ================================================================ tasks
class TaskIn(BaseModel):
    project_id: int
    title: str = Field(..., max_length=300)
    details: str = Field("", max_length=4000)
    assignee: str = Field("", max_length=100)
    due_date: str = ""
    room_id: int | None = None
    done: bool = False
    photo_id: int | None = None


class TaskEdit(BaseModel):
    title: str | None = Field(None, max_length=300)
    details: str | None = Field(None, max_length=4000)
    assignee: str | None = Field(None, max_length=100)
    due_date: str | None = None
    room_id: int | None = None
    done: bool | None = None
    photo_id: int | None = None


def _task(p: Principal, task_id: int) -> dict:
    t = sites.task(task_id)
    if not t:
        raise HTTPException(404, "No such task")
    need_project(p, t["project_id"])
    return t


@app.get("/api/v1/projects/{project_id}/tasks")
def list_tasks(project_id: int, p: Principal = Depends(current)):
    need_project(p, project_id)
    return {"tasks": sites.tasks(project_id)}


@app.post("/api/v1/tasks")
def add_task(t: TaskIn, p: Principal = Depends(current), ref: str = Depends(client_ref)):
    if (prev := once.get(p.user_id, ref)) is not None:
        return prev
    need_project(p, t.project_id)
    try:
        return once.put(p.user_id, ref, "task", sites.add_task(t.project_id, t.model_dump(exclude={"project_id"}), p.username))
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.patch("/api/v1/tasks/{task_id}")
def edit_task(task_id: int, t: TaskEdit, p: Principal = Depends(current)):
    _task(p, task_id)
    try:
        return sites.update_task(task_id, t.model_dump(exclude_unset=True), p.username)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.delete("/api/v1/tasks/{task_id}")
def delete_task(task_id: int, p: Principal = Depends(current)):
    _task(p, task_id)
    sites.delete_task(task_id)
    return {"ok": True}


# ================================================================ time on site + travel
class TimerStart(BaseModel):
    kind: str = "work"
    day: str = ""                       # user's local date
    odo_start: float | None = None
    at: str = ""                        # when it really started (phone was offline); ISO 8601, '' = now


class TimerStop(BaseModel):
    km: float | None = None
    odo_end: float | None = None
    note: str | None = Field(None, max_length=1000)
    at: str = ""                        # when it really stopped (phone was offline); ISO 8601, '' = now


class TimeIn(BaseModel):
    project_id: int
    kind: str = "work"
    day: str = ""
    minutes: int = 0
    km: float = 0
    note: str = Field("", max_length=1000)


class TimeEdit(BaseModel):
    kind: str | None = None
    day: str | None = None
    minutes: int | None = None
    km: float | None = None
    note: str | None = Field(None, max_length=1000)


def _entry(p: Principal, eid: int) -> dict:
    e = timelog._one(eid)
    if not e:
        raise HTTPException(404, "No such time entry")
    need_project(p, e["project_id"])
    if not p.is_admin and e["user_id"] != p.user_id:
        raise HTTPException(403, "That's someone else's time")
    return e


def _ctx_name(pid: int) -> str:
    c = sites.project_ctx(pid)
    return f"{c['client']} / {c['site']} / {c['project']}" if c else ""


@app.get("/api/v1/projects/{project_id}/time")
def list_time(project_id: int, p: Principal = Depends(current)):
    need_project(p, project_id)
    entries = timelog.entries(project_id)
    return {"entries": entries, "totals": timelog.totals(entries)}


@app.get("/api/v1/me/timer")
def my_timer(p: Principal = Depends(current)):
    """The caller's running timer, on any project (so the phone can show 'you're still on the clock')."""
    e = timelog.running(p.user_id)
    if e:
        e["project"] = _ctx_name(e["project_id"])
    return {"running": e}


@app.post("/api/v1/projects/{project_id}/timer")
def start_timer(project_id: int, body: TimerStart, p: Principal = Depends(current), ref: str = Depends(client_ref)):
    if (prev := once.get(p.user_id, ref)) is not None:
        return prev
    need_project(p, project_id)
    try:
        return once.put(p.user_id, ref, "timer", timelog.start(
            project_id, body.kind, p.user_id, p.username, body.day, body.odo_start,
            "phone" if p.device_id else "web", at=body.at))
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.post("/api/v1/time/{eid}/stop")
def stop_timer(eid: int, body: TimerStop, p: Principal = Depends(current), ref: str = Depends(client_ref)):
    if (prev := once.get(p.user_id, ref)) is not None:
        return prev
    _entry(p, eid)
    try:
        return once.put(p.user_id, ref, "timer-stop", timelog.stop(eid, body.km, body.odo_end, body.note, at=body.at))
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.post("/api/v1/time")
def add_time(t: TimeIn, p: Principal = Depends(current), ref: str = Depends(client_ref)):
    if (prev := once.get(p.user_id, ref)) is not None:
        return prev
    need_project(p, t.project_id)
    try:
        return once.put(p.user_id, ref, "time", timelog.add(
            t.project_id, t.kind, t.day, t.minutes, t.km, t.note, p.user_id, p.username,
            "phone" if p.device_id else "web"))
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.patch("/api/v1/time/{eid}")
def edit_time(eid: int, t: TimeEdit, p: Principal = Depends(current)):
    _entry(p, eid)
    try:
        return timelog.edit(eid, t.model_dump(exclude_unset=True))
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.delete("/api/v1/time/{eid}")
def delete_time(eid: int, p: Principal = Depends(current)):
    _entry(p, eid)
    timelog.delete(eid)
    return {"ok": True}


@app.get("/projects/{project_id}/time.xlsx")
def time_xlsx(project_id: int, p: Principal = Depends(current)):
    need_project(p, project_id)
    ctx = sites.project_ctx(project_id)
    name = " - ".join(clean(x) for x in (ctx["client"], ctx["site"], ctx["project"])) + " - Time and travel.xlsx"
    return Response(timelog.xlsx(ctx, timelog.entries(project_id)),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


# ================================================================ client sign-off
class SignIn(BaseModel):
    name: str = Field(..., max_length=120)
    title: str = Field("", max_length=120)
    comment: str = Field("", max_length=2000)
    image: str = Field(..., max_length=3_000_000)    # data:image/png;base64,...
    mark_done: bool = False


def _signoff_for_report(pid: int, inline: bool = False) -> dict | None:
    s = signoffs.latest(pid)
    if not s:
        return None
    s["src"] = data_uri(s.pop("png"), "image/png") if inline else f"/api/v1/signoffs/{s['id']}.png"
    return s


@app.get("/api/v1/projects/{project_id}/signoffs")
def list_signoffs(project_id: int, p: Principal = Depends(current)):
    need_project(p, project_id)
    return {"signoffs": signoffs.list(project_id)}


@app.post("/api/v1/projects/{project_id}/signoffs")
def add_signoff(project_id: int, body: SignIn, p: Principal = Depends(current), ref: str = Depends(client_ref)):
    if (prev := once.get(p.user_id, ref)) is not None:
        return prev
    need_project(p, project_id)
    try:
        s = signoffs.add(project_id, body.name, body.title, body.comment, body.image, p.username,
                         "phone" if p.device_id else "web")
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if body.mark_done:
        sites.rename("project", project_id, sites.project_ctx(project_id)["project"], None, "done")
    return once.put(p.user_id, ref, "signoff", s)


@app.get("/api/v1/signoffs/{sid}.png")
def signoff_png(sid: int, p: Principal = Depends(current)):
    s = signoffs.get(sid)
    if not s:
        raise HTTPException(404, "No such sign-off")
    need_project(p, s["project_id"])
    return Response(s["png"], media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})


@app.delete("/api/v1/signoffs/{sid}")
def delete_signoff(sid: int, p: Principal = Depends(web_user)):
    s = signoffs.get(sid)
    if not s:
        raise HTTPException(404, "No such sign-off")
    need_project(p, s["project_id"])
    if not p.is_admin:
        raise HTTPException(403, "Only an admin can remove a client's signature")
    signoffs.delete(sid)
    return {"ok": True}


# ================================================================ checklist templates
class TemplateIn(BaseModel):
    name: str = Field(..., max_length=100)
    items: str = Field(..., max_length=20000)   # one task per line


class ApplyTemplate(BaseModel):
    template_id: int
    room_id: int | None = None


@app.get("/api/v1/templates")
def list_templates(_: Principal = Depends(current)):
    return {"templates": sites.templates()}


@app.post("/api/v1/projects/{project_id}/apply-template")
def apply_template(project_id: int, body: ApplyTemplate, p: Principal = Depends(current), ref: str = Depends(client_ref)):
    if (prev := once.get(p.user_id, ref)) is not None:
        return prev
    need_project(p, project_id)
    try:
        return once.put(p.user_id, ref, "template",
                        sites.apply_template(body.template_id, project_id, body.room_id, p.username))
    except KeyError as e:
        raise HTTPException(404, "No such template") from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.post("/api/admin/templates")
def add_template(t: TemplateIn, _: Principal = Depends(admin_user)):
    try:
        return sites.save_template(None, t.name, t.items)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.patch("/api/admin/templates/{tid}")
def edit_template(tid: int, t: TemplateIn, _: Principal = Depends(admin_user)):
    try:
        return sites.save_template(tid, t.name, t.items)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except KeyError as e:
        raise HTTPException(404, "No such template") from e


@app.delete("/api/admin/templates/{tid}")
def delete_template(tid: int, _: Principal = Depends(admin_user)):
    sites.delete_template(tid)
    return {"ok": True}


# ================================================================ admin: sample data
@app.post("/api/admin/sample")
def sample_load(p: Principal = Depends(admin_user)):
    return load_sample(db, sites, p.user_id)


@app.delete("/api/admin/sample")
def sample_remove(_: Principal = Depends(admin_user)):
    return {"removed": remove_sample(db, sites)}


# ================================================================ phone app updates
APP_DIR = DATA_DIR / "app"
_VER = re.compile(r"(\d+)\.(\d+)\.(\d+)")


def _latest_app() -> dict:
    try:
        return json.loads((APP_DIR / "latest.json").read_text())
    except (OSError, ValueError):
        return {}


@app.get("/api/v1/app/latest")
def app_latest(_: Principal = Depends(current)):
    """What the phone compares its own version with. Empty version = no APK uploaded yet."""
    info = _latest_app()
    return {"version": info.get("version"), "size": info.get("size"), "uploaded_at": info.get("uploaded_at"),
            "url": "/api/v1/app/download" if info else None}


@app.get("/api/v1/app/download")
def app_download(_: Principal = Depends(current)):
    info = _latest_app()
    f = APP_DIR / "latest.apk"
    if not info or not f.exists():
        raise HTTPException(404, "No app uploaded yet (Admin portal → 📲 Phone app).")
    return FileResponse(f, media_type="application/vnd.android.package-archive",
                        filename=f"DeploymentTeamTools-{info['version']}.apk")


@app.post("/api/admin/app")
async def app_upload(file: UploadFile = File(...), version: str = Form(""), _: Principal = Depends(admin_user)):
    data = await file.read()
    if data[:2] != b"PK" or len(data) < 100_000:
        raise HTTPException(400, "That doesn't look like an APK. Pick the .apk file from the GitHub release.")
    m = _VER.search(version or "") or _VER.search(file.filename or "")
    if not m:
        raise HTTPException(400, "Couldn't tell the version. Keep the release file name (DeploymentTeamTools-1.0.21.apk) or type the version.")
    APP_DIR.mkdir(parents=True, exist_ok=True)
    tmp = APP_DIR / "latest.apk.part"
    tmp.write_bytes(data)
    tmp.replace(APP_DIR / "latest.apk")
    info = {"version": m.group(0), "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
            "uploaded_at": datetime.now().isoformat(timespec="seconds"), "filename": file.filename}
    (APP_DIR / "latest.json").write_text(json.dumps(info))
    return info


# ================================================================ admin: SharePoint mirror
def _project_files(pid: int) -> list[tuple[str, str, bytes]]:
    """What a project looks like in SharePoint besides its photos: scans sheet, notes, client report."""
    ctx = sites.project_ctx(pid)
    if not ctx:
        return []
    tag = " - ".join(clean(x) for x in (ctx["client"], ctx["site"], ctx["project"]))
    out: list[tuple[str, str, bytes]] = []
    rows = list(reversed(_enrich(db.list_items(None, "", pid))))
    if rows:
        out.append(("scans", f"Scans - {tag}.xlsx", build_xlsx(rows, PUBLIC_URL)))
    notes = sites.notes(pid)
    rooms = [dict(r) for r in db.conn.execute("SELECT * FROM rooms WHERE site_id = ? ORDER BY name", (ctx["site_id"],))]
    if notes:
        rn = {r["id"]: r["name"] for r in rooms}
        txt = "\n\n".join(f"[{n['updated_at'][:16].replace('T', ' ')}] {rn.get(n['room_id'], 'General')} ({n['source']})\n{n['text']}"
                           for n in sorted(notes, key=lambda n: n["created_at"]))
        out.append(("notes", f"Notes - {tag}.txt", txt.encode()))
    entries = timelog.entries(pid)
    if entries:
        out.append(("time", f"Time and travel - {tag}.xlsx", timelog.xlsx(ctx, entries)))
    photos = sites.photos(project_id=pid)
    tasks = sites.tasks(pid)
    if photos or notes or rows or tasks:
        def src(ph):
            try:
                return data_uri(make_thumb((PHOTOS_DIR / ph["path"]).read_bytes(), 1000))
            except OSError:
                return ""
        items_ = [dict(r) for r in db.conn.execute("SELECT * FROM items WHERE project_id = ? ORDER BY room_id, id", (pid,))]
        html = render_report(ctx, rooms, photos, items_, notes, img_src=src, tasks=tasks,
                             time=timelog.totals(timelog.entries(pid)),
                             signoff=_signoff_for_report(pid, inline=True))
        out.append(("report", f"Client report - {tag}.html", html.encode()))
    return out


sharepoint = SharePoint(db, sites, PHOTOS_DIR, DATA_DIR / ".sharepoint_client_secret", _project_files)
inventory = Inventory(db, DATA_DIR)
if os.environ.get("DTT_SYNC", "1") == "1":
    sharepoint.start()


class SPConfig(BaseModel):
    tenant_id: str | None = None
    client_id: str | None = None
    client_secret: str | None = None   # write-only: never sent back
    site_url: str | None = None
    library: str | None = None
    folder: str | None = None
    enabled: bool | None = None


@app.get("/api/admin/sharepoint")
def sp_get(_: Principal = Depends(admin_user)):
    return sharepoint.public_config()


@app.post("/api/admin/sharepoint")
def sp_save(cfg: SPConfig, _: Principal = Depends(admin_user)):
    data = cfg.model_dump(exclude={"client_secret"})
    if cfg.enabled is not None:
        data["enabled"] = "1" if cfg.enabled else "0"
    return sharepoint.save_config(data, cfg.client_secret)


@app.post("/api/admin/sharepoint/test")
def sp_test(_: Principal = Depends(admin_user)):
    try:
        return sharepoint.test()
    except GraphError as e:
        raise HTTPException(400, f"SharePoint said no: {e}") from e
    except Exception as e:  # noqa: BLE001 - DNS, proxy, typo'd URL...
        raise HTTPException(400, f"Couldn't reach Microsoft: {e}") from e


@app.post("/api/admin/sharepoint/sync")
def sp_sync(_: Principal = Depends(admin_user)):
    if not sharepoint.ready():
        raise HTTPException(400, "Fill in and enable the SharePoint settings first.")
    sharepoint.sync_now()
    return {"queued": True}


# ================================================================ push scans to NetBox / ITFlow
class InvConfig(BaseModel):
    netbox_url: str | None = None
    netbox_role: str | None = None
    netbox_status: str | None = None
    netbox_manufacturer: str | None = None
    netbox_create_types: bool | None = None
    itflow_url: str | None = None
    itflow_type: str | None = None
    itflow_status: str | None = None
    netbox_token: str | None = Field(None, max_length=500)   # write-only
    itflow_key: str | None = Field(None, max_length=500)     # write-only


class PushReq(BaseModel):
    project_id: int
    target: str                       # netbox | itflow
    ids: list[int] | None = None      # default: every scan in the project
    netbox_site_id: int | None = None
    netbox_role_id: int | None = None
    itflow_client_id: int | None = None
    itflow_type: str = ""
    dry_run: bool = True


@app.get("/api/admin/inventory")
def inv_config(_: Principal = Depends(admin_user)):
    return inventory.public_config()


@app.post("/api/admin/inventory")
def inv_save(c: InvConfig, _: Principal = Depends(admin_user)):
    data = c.model_dump(exclude={"netbox_token", "itflow_key"})
    try:
        return inventory.save_config(data, c.netbox_token, c.itflow_key)
    except InvError as e:
        raise HTTPException(400, str(e)) from e


@app.post("/api/admin/inventory/test")
def inv_test(_: Principal = Depends(admin_user)):
    return inventory.test()


@app.get("/api/inventory/options")
def inv_options(project_id: int, target: str, p: Principal = Depends(admin_user)):
    ctx = sites.project_ctx(project_id)
    if not ctx:
        raise HTTPException(404, "No such project")
    try:
        if target == "netbox":
            return inventory.netbox_options(ctx["site"])
        if target == "itflow":
            return inventory.itflow_options(ctx["client"])
    except InvError as e:
        raise HTTPException(502, str(e)) from e
    raise HTTPException(400, "target must be netbox or itflow")


@app.post("/api/inventory/push")
def inv_push(r: PushReq, p: Principal = Depends(admin_user)):
    """Preview (dry_run) or push a project's scans. Admins only: this writes to other systems."""
    ctx = sites.project_ctx(r.project_id)
    if not ctx:
        raise HTTPException(404, "No such project")
    if ctx["client"] == SAMPLE_CLIENT and not r.dry_run:
        raise HTTPException(400, "That's the fake sample client. It stays out of NetBox and ITFlow.")
    rows = list(reversed(_query_items(p, None, "", r.project_id, None)))
    if r.ids:
        rows = [x for x in rows if x["id"] in set(r.ids)]
    label = f"{ctx['client']} / {ctx['site']} / {ctx['project']}"
    try:
        if r.target == "netbox":
            plan = inventory.netbox_push(rows, r.netbox_site_id or 0, r.netbox_role_id or 0, label, r.dry_run)
        elif r.target == "itflow":
            plan = inventory.itflow_push(rows, r.itflow_client_id or 0, r.itflow_type, label, r.dry_run)
        else:
            raise HTTPException(400, "target must be netbox or itflow")
    except InvError as e:
        raise HTTPException(502, str(e)) from e
    counts: dict[str, int] = {}
    for x in plan:
        counts[x["action"]] = counts.get(x["action"], 0) + 1
    return {"rows": plan, "counts": counts, "dry_run": r.dry_run}


# ================================================================ generic CRUD (must stay last: catch-all paths)
@app.post("/api/v1/{kind}")
def create_thing(kind: str, body: NewThing, p: Principal = Depends(current), ref: str = Depends(client_ref)):
    if kind not in KINDS or kind in ("photos", "scans", "notes"):
        raise HTTPException(404, "Unknown type")
    if (prev := once.get(p.user_id, ref)) is not None:
        return prev
    k = KINDS[kind]
    if k != "client" and not body.parent_id:
        raise HTTPException(400, "parent_id is required")
    if not p.is_admin:
        # Deployers: no new clients/sites. Projects only under clients they fully own.
        # Rooms on any site where they can see at least one project.
        if k in ("client", "site"):
            raise HTTPException(403, "Only an admin can create clients and sites")
        client_id = _site_client(body.parent_id)
        if k == "project" and client_id not in (auth.allowed_clients_full(p) or set()):
            raise HTTPException(403, "Ask an admin to create projects for this client")
        if k == "room":
            visible_sites = {s["id"] for c in visible_tree(p) for s in c["sites"]}
            if body.parent_id not in visible_sites:
                raise HTTPException(403, "You don't have access to that site")
    try:
        return once.put(p.user_id, ref, "create", sites.create(k, body.name, body.parent_id, body.extra))
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.patch("/api/v1/{kind}/{obj_id}")
def edit_thing(kind: str, obj_id: int, body: EditThing, p: Principal = Depends(current)):
    if kind not in KINDS:
        raise HTTPException(404, "Unknown type")
    if not p.is_admin:
        # Deployers may mark their own projects done/active, nothing else
        if not (kind == "projects" and can_project(p, obj_id) and body.status is not None):
            raise HTTPException(403, "Only an admin can rename or edit that")
        cur = sites._one("SELECT name FROM projects WHERE id = ?", obj_id)
        body = EditThing(name=cur["name"], status=body.status)
    try:
        return sites.rename(KINDS[kind], obj_id, body.name, body.extra, body.status)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except KeyError as e:
        raise HTTPException(404, "Not found") from e


@app.delete("/api/v1/{kind}/{obj_id}")
def delete_thing(kind: str, obj_id: int, p: Principal = Depends(web_user)):
    if kind == "notes":
        n = sites._one("SELECT project_id FROM notes WHERE id = ?", obj_id)
        if not n:
            raise HTTPException(404, "No such note")
        need_project(p, n["project_id"])
        sites.delete_note(obj_id)
        return {"ok": True}
    if kind not in KINDS:
        raise HTTPException(404, "Unknown type")
    if not p.is_admin:
        raise HTTPException(403, "Admins only")
    sites.delete(KINDS[kind], obj_id)
    return {"ok": True}
