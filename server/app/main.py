"""Deployment Team Tools web app (tool #1: barcode scans).

The phone posts scans to /api/v1/scans with a bearer token. Humans log in with a
password, review/edit rows, and export everything to Excel.
"""
import hmac
import io
import json
import os
import secrets
from datetime import datetime
from pathlib import Path

import qrcode
import qrcode.image.svg
from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.sessions import SessionMiddleware

from .db import DB
from .export import build_xlsx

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
ADMIN_PASSWORD = _secret("ADMIN_PASSWORD", generate=True)
API_TOKEN = _secret("API_TOKEN", generate=True)
SESSION_SECRET = _secret("SESSION_SECRET", generate=True)
PUBLIC_URL = os.environ.get("PUBLIC_URL", "").rstrip("/")

app = FastAPI(title="Deployment Team Tools", version=VERSION, docs_url="/api/docs", redoc_url=None)
app.add_middleware(SessionMiddleware, secret_key=SESSION_SECRET, same_site="lax",
                   https_only=os.environ.get("COOKIE_SECURE", "0") == "1", max_age=60 * 60 * 24 * 30)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


# ---------------------------------------------------------------- auth
def require_user(request: Request):
    if not request.session.get("user"):
        raise HTTPException(401, "Log in first")


def require_token(request: Request):
    auth = request.headers.get("authorization", "")
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else request.headers.get("x-api-key", "")
    if not token or not hmac.compare_digest(token, API_TOKEN):
        raise HTTPException(401, "Bad or missing API token")


def user_or_token(request: Request):
    if request.session.get("user"):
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
    if not request.session.get("user"):
        return RedirectResponse("/login", 303)
    return FileResponse(STATIC / "index.html")


@app.get("/login", response_class=HTMLResponse)
def login_page():
    return FileResponse(STATIC / "login.html")


@app.post("/login")
def login(request: Request, password: str = Form(...)):
    if hmac.compare_digest(password.encode(), ADMIN_PASSWORD.encode()):
        request.session["user"] = "admin"
        return RedirectResponse("/", 303)
    return RedirectResponse("/login?bad=1", 303)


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
    result = db.add_batch(batch.source, batch.location, batch.note,
                          [d.model_dump() for d in devices])
    return result


# ---------------------------------------------------------------- UI API
@app.get("/api/items", dependencies=[Depends(user_or_token)])
def items(batch_id: int | None = None, q: str = ""):
    return {"items": db.list_items(batch_id, q), "batches": db.list_batches()}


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
def export(batch_id: int | None = None, q: str = ""):
    rows = list(reversed(db.list_items(batch_id, q)))  # oldest first reads nicer in Excel
    name = f"barcode-scans-{datetime.now():%Y%m%d-%H%M}" + (f"-batch{batch_id}" if batch_id else "") + ".xlsx"
    return Response(build_xlsx(rows),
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
