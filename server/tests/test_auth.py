"""Runs in a fresh process-less way: builds its own Auth on a temp DB to test the gate logic."""
import tempfile
from pathlib import Path

from app.auth import Auth, check_pw, hash_pw
from app.db import DB


def test_hash_roundtrip():
    h = hash_pw("hunter22hunter22")
    assert check_pw("hunter22hunter22", h) and not check_pw("nope", h)
    assert not check_pw("x", "garbage")


def test_default_and_change_rules():
    a = Auth(DB(Path(tempfile.mkdtemp()) / "t.db"))
    assert a.must_change and a.verify("admin", "admin") and a.verify("ADMIN", "admin")
    assert not a.verify("root", "admin")
    v1 = a.version
    assert a.change("wrong", "x" * 12, "x" * 12) == "Current password is wrong."
    assert "match" in a.change("admin", "abcdefghijkl", "abcdefghijkx")
    assert "10" in a.change("admin", "short", "short")
    assert a.change("admin", "admin", "admin") is not None
    assert a.change("admin", "a much better one", "a much better one") is None
    assert not a.must_change and a.version != v1
    assert a.verify("admin", "a much better one") and not a.verify("admin", "admin")


def test_gate_blocks_everything_until_changed(monkeypatch):
    from fastapi.testclient import TestClient

    import app.main as m
    fresh = Auth(DB(Path(tempfile.mkdtemp()) / "g.db"))
    monkeypatch.setattr(m, "auth", fresh)
    c = TestClient(m.app)
    H = {"Authorization": "Bearer tok"}
    assert c.get("/api/v1/ping", headers=H).status_code == 403          # phone API locked
    assert c.get("/healthz").status_code == 200                          # health stays open
    assert c.get("/", follow_redirects=False).headers["location"] == "/change-password"
    r = c.post("/login", data={"username": "admin", "password": "admin"}, follow_redirects=False)
    assert r.headers["location"] == "/change-password"
    assert c.get("/api/items").status_code == 403                        # logged in but still locked
    assert c.get("/export.xlsx").status_code == 403
    assert c.get("/sites", follow_redirects=False).headers["location"] == "/change-password"
    assert c.post("/change-password", data={"current": "admin", "new": "admin", "confirm": "admin"},
                  follow_redirects=False).headers["location"].startswith("/change-password?err=")
    assert fresh.must_change
    r = c.post("/change-password", data={"current": "admin", "new": "deploy all the things", "confirm": "deploy all the things"},
               follow_redirects=False)
    assert r.headers["location"] == "/?changed=1"
    assert c.get("/api/items").status_code == 200                        # this session survives the change
    assert c.get("/api/v1/ping", headers=H).status_code == 200
    other = TestClient(m.app)                                            # old password no longer works
    assert other.post("/login", data={"username": "admin", "password": "admin"}, follow_redirects=False).headers["location"] == "/login?bad=1"
