import os
import tempfile
from pathlib import Path

_tmp = Path(tempfile.mkdtemp(prefix="zbtest_"))
os.environ["DATABASE_URL"] = "sqlite:///" + (_tmp / "test.db").as_posix()

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture(scope="session")
def client():
    from app.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def subjects(client):
    return client.get("/api/subjects").json()
