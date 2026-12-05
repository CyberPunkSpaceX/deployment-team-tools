import os
import tempfile

import pytest

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
os.environ.setdefault("API_TOKEN", "tok")

PW = "correct horse battery"


@pytest.fixture(scope="session", autouse=True)
def first_login():
    """Fresh DB = admin/admin + forced change. Do the change once so the other tests can work."""
    from fastapi.testclient import TestClient

    from app.main import app
    c = TestClient(app)
    r = c.post("/login", data={"username": "admin", "password": "admin"}, follow_redirects=False)
    assert r.headers["location"] == "/change-password"
    r = c.post("/change-password", data={"current": "admin", "new": PW, "confirm": PW}, follow_redirects=False)
    assert r.headers["location"] == "/?changed=1"
