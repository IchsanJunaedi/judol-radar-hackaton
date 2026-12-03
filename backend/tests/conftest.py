import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

# Isolasi test dari setelan opsional di .env lokal.
os.environ.setdefault("PLAYWRIGHT_SCREENSHOT_ENABLED", "true")
os.environ.setdefault("TWITTERAPI_IO_KEY", "")

from app.core.config import get_settings  # noqa: E402
from app.db import models  # noqa: F401
from app.db.base import Base
from app.db.models import Role
from app.db.session import get_db, make_session_factory


@pytest.fixture(scope="session")
def factory():
    url = get_settings().test_database_url
    assert url.rstrip("/").endswith("_test"), "refusing to run tests on non-test DB"
    f = make_session_factory(url)
    engine = f.kw["bind"]
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield f
    engine.dispose()


@pytest.fixture
def db(factory):
    with factory() as s:
        s.execute(
            text(
                "TRUNCATE users, candidates, observations, audit_log, jobs, infra_edge, "
                "crawl_runs, evidence, reviews, submission_batches, submission_items, "
                "link_board_used_marks "
                "RESTART IDENTITY CASCADE"
            )
        )
        s.commit()
        yield s


@pytest.fixture
def client(factory, db):
    from app.main import create_app

    app = create_app()

    def _get_db():
        with factory() as s:
            yield s

    app.dependency_overrides[get_db] = _get_db
    return TestClient(app)


@pytest.fixture
def tokens(db):
    from app.auth.service import create_user

    out = {}
    for role in Role:
        _, tok = create_user(db, f"{role.value}1", role)
        out[role.value] = {"Authorization": f"Bearer {tok}"}
    return out
