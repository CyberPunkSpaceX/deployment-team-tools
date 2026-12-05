import os
import tempfile

import pytest

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
os.environ.setdefault("DTT_SYNC", "0")  # no background SharePoint thread in tests

PW = "correct horse battery"


@pytest.fixture(scope="session", autouse=True)
def first_login():
    """Fresh DB = admin/admin + forced change. Change it once, and pair a phone token for API tests."""
    from fastapi.testclient import TestClient

    import tests.conftest as me
    from app.main import app, auth
    c = TestClient(app)
    r = c.post("/login", data={"username": "admin", "password": "admin"}, follow_redirects=False)
    assert r.headers["location"] == "/change-password"
    r = c.post("/change-password", data={"current": "admin", "new": PW, "confirm": PW}, follow_redirects=False)
    assert r.headers["location"] == "/?changed=1"
    _, token = auth.pair_device(1, "test phone")
    me.TOKEN = token


TOKEN = ""


def H():
    import tests.conftest as me
    return {"Authorization": f"Bearer {me.TOKEN}"}
