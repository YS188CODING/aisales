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
from sqlmodel import Session, select  # noqa: E402

from aisales import auth  # noqa: E402
from aisales.db import engine  # noqa: E402
from aisales.main import app  # noqa: E402
from aisales.models import Customer, Lead  # noqa: E402
from scripts import seed_demo  # noqa: E402

PASSWORD = "demo1234"


@pytest.fixture(autouse=True)
def fresh_db():
    seed_demo.main(reset=True)
    auth._FAILS.clear()
    yield


def login(email: str) -> TestClient:
    c = TestClient(app)
    c.__enter__()
    r = c.post("/auth/login", data={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return c


@pytest.fixture
def lin():
    return login("lin@demo.com")


@pytest.fixture
def zhou():
    return login("zhou@demo.com")


@pytest.fixture
def nguyen():
    return login("nguyen@demo.com")


@pytest.fixture
def chen():
    return login("chen@demo.com")


@pytest.fixture
def admin():
    return login("admin@demo.com")


def lead_id(name: str) -> int:
    with Session(engine) as s:
        return s.exec(select(Lead).where(Lead.name == name)).one().id


def customer_id(name: str) -> int:
    with Session(engine) as s:
        return s.exec(select(Customer).where(Customer.name == name)).one().id
