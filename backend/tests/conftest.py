"""
Shared test fixtures.

* Every test gets a brand-new in-memory SQLite database (no state leaks
  between tests) and a reset rate limiter.
* Security stays ON: CSRF, rate limiting and authentication are exercised
  exactly as in development. Clients log in through the real API.
* ``client`` is an authenticated ADMIN client (so the existing CRUD tests
  keep working unchanged); ``anonymous_client`` is not logged in;
  ``client_for(["ROLE", ...])`` logs in a user holding the given roles.

All users and passwords are fictional.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app import create_app  # noqa: E402
from app.cli import seed_roles  # noqa: E402
from app.extensions import limiter  # noqa: E402
from app.models.base import Base  # noqa: E402
from app.models.user import Role, User  # noqa: E402
from sqlalchemy import select  # noqa: E402

TEST_PASSWORD = "Fictional-Test-Passw0rd!"


@pytest.fixture(scope="session")
def app():
    return create_app("testing")


@pytest.fixture(autouse=True)
def _fresh_database(app):
    sessions = app.extensions["sqlalchemy_session"]
    engine = app.extensions["sqlalchemy_engine"]
    sessions.remove()
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    limiter.reset()
    yield
    sessions.remove()


@pytest.fixture
def db(app):
    sess = app.extensions["sqlalchemy_session"]()
    yield sess
    sess.rollback()
    sess.close()


# Backwards-compatible name used by earlier tests.
@pytest.fixture
def session(db):
    return db


def make_user(db, username, roles=(), *, password=TEST_PASSWORD, is_active=True, email=None):
    """Create a user directly in the test database (roles are seeded if needed)."""
    seed_roles(db)
    role_objs = [db.scalar(select(Role).where(Role.name == r)) for r in roles]
    user = User(
        username=username,
        email=email or f"{username}@example.test",
        full_name=f"Test {username.title()}",
        is_active=is_active,
    )
    user.set_password(password)
    user.roles.extend(role_objs)
    db.add(user)
    db.commit()
    return user


def fetch_csrf(client):
    resp = client.get("/api/v1/auth/csrf")
    assert resp.status_code == 200
    token = resp.get_json()["data"]["csrf_token"]
    client.environ_base["HTTP_X_CSRFTOKEN"] = token
    return token


def api_login(client, username, password=TEST_PASSWORD):
    """Log in through the real endpoint, keeping the CSRF header current."""
    fetch_csrf(client)
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    if resp.status_code == 200:
        client.environ_base["HTTP_X_CSRFTOKEN"] = resp.get_json()["data"]["csrf_token"]
    return resp


@pytest.fixture
def client_for(app, db):
    counter = {"n": 0}

    def _make(roles, *, username=None):
        counter["n"] += 1
        name = username or f"user{counter['n']}"
        make_user(db, name, roles)
        c = app.test_client()
        resp = api_login(c, name)
        assert resp.status_code == 200, resp.get_json()
        return c

    return _make


@pytest.fixture
def client(client_for):
    """Authenticated ADMIN client (with CSRF header) for CRUD regression tests."""
    return client_for(["ADMIN"], username="testadmin")


@pytest.fixture
def anonymous_client(app):
    return app.test_client()
