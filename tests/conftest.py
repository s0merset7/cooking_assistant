import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from sous_chef.models import make_session_factory  # noqa: E402


@pytest.fixture
def Session(tmp_path):
    return make_session_factory(f"sqlite:///{tmp_path/'t.db'}")


@pytest.fixture
def s(Session):
    with Session() as session:
        yield session


@pytest.fixture
def client(tmp_path):
    from fastapi.testclient import TestClient
    from sous_chef.web.app import create_app
    return TestClient(create_app(f"sqlite:///{tmp_path/'web.db'}", tmp_path / 'img'), follow_redirects=False)
