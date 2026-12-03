import os
import sys
import tempfile
from pathlib import Path

_DB = Path(tempfile.mkdtemp()) / "test.db"
os.environ["DATABASE_URL"] = f"sqlite:///{_DB}"
os.environ["DEMO_MODE"] = "true"
os.environ.pop("ANTHROPIC_API_KEY", None)
os.environ.pop("AI_API_KEY", None)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from aisales import auth  # noqa: E402
from aisales.main import app  # noqa: E402
from scripts import seed_demo  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db():
    seed_demo.reset()
    seed_demo.seed()
    auth._FAILS.clear()
    yield


def login(email: str) -> TestClient:
    c = TestClient(app)
    c.__enter__()
    r = c.post("/auth/login", data={"email": email, "password": seed_demo.PASSWORD})
    assert r.status_code == 200, r.text
    return c


@pytest.fixture
def anna():
    return login("anna@demo.com")


@pytest.fixture
def ben():
    return login("ben@demo.com")


@pytest.fixture
def carlos():
    return login("carlos@demo.com")


@pytest.fixture
def daniel():
    return login("daniel@demo.com")


@pytest.fixture
def grace():
    return login("grace@demo.com")


def find_account(client, name):
    rows = client.get("/api/accounts", params={"q": name}).json()["rows"]
    return next(r for r in rows if r["name"] == name)


def find_project(client, name, status="ALL"):
    return next(p for p in client.get("/api/projects", params={"status": status}).json() if p["name"] == name)
