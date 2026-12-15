"""
Concurrency tests for the last-active-administrator rules.

Two parts:

1. Always-run checks (SQLite): the service takes its locks in the documented
   order and the statements compile to ``SELECT ... FOR UPDATE`` on MySQL.

2. Real concurrent transactions against MySQL/MariaDB (InnoDB). Opt-in:
       WPMS_TEST_MYSQL_URL=mysql+pymysql://user:pw@127.0.0.1:3306/<name>_test
   The database name MUST end in "_test" (the tests drop and recreate all
   tables in it). They are skipped when the variable is not set, so they
   never touch a real database by accident.
"""
import os
import threading
import time
from contextlib import contextmanager

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.dialects import mysql
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

import app.services.user_admin_service as svc
from app.audit import install_audit_listener
from app.cli import seed_roles
from app.models.base import Base
from app.models.user import Role, User
from conftest import make_user

ADMIN = "ADMIN"


# ---------------------------------------------------------------------------
# 1. Always-run structural checks
# ---------------------------------------------------------------------------

def test_lock_order_for_admin_affecting_changes(db, monkeypatch):
    calls = []
    real_mutex, real_lock_user, real_ids = svc._lock_admin_mutex, svc._lock_user, svc._active_admin_ids
    monkeypatch.setattr(svc, "_lock_admin_mutex", lambda s: (calls.append("admin-mutex"), real_mutex(s))[1])
    monkeypatch.setattr(svc, "_lock_user", lambda s, i: (calls.append("user-row"), real_lock_user(s, i))[1])
    monkeypatch.setattr(svc, "_active_admin_ids",
                        lambda s, lock: (calls.append(f"count(lock={lock})"), real_ids(s, lock=lock))[1])
    a = make_user(db, "admina", [ADMIN])
    b = make_user(db, "adminb", [ADMIN])
    svc.set_status(db, a.id, {"is_active": False}, actor_id=b.id)
    assert calls[:3] == ["admin-mutex", "user-row", "count(lock=True)"]
    calls.clear()
    svc.set_status(db, a.id, {"is_active": True}, actor_id=b.id)
    svc.set_roles(db, a.id, {"roles": ["STOREKEEPER"]}, actor_id=b.id)
    assert calls[:2] == ["admin-mutex", "user-row"]


def test_lock_statements_compile_to_for_update_on_mysql():
    dialect = mysql.dialect()
    mutex = select(Role.id).where(Role.name == ADMIN).with_for_update()
    count = select(User.id).join(User.roles).where(Role.name == ADMIN, User.is_active.is_(True)).with_for_update()
    target = select(User).where(User.id == 1).with_for_update()
    for stmt in (mutex, count, target):
        assert str(stmt.compile(dialect=dialect)).rstrip().endswith("FOR UPDATE")


# ---------------------------------------------------------------------------
# 2. Real concurrent transactions (MySQL / MariaDB)
# ---------------------------------------------------------------------------

MYSQL_URL = os.getenv("WPMS_TEST_MYSQL_URL")
needs_mysql = pytest.mark.skipif(not MYSQL_URL, reason="set WPMS_TEST_MYSQL_URL to a *_test database")


@pytest.fixture
def mysql_sessions():
    url = make_url(MYSQL_URL)
    if url.get_backend_name() != "mysql" or not (url.database or "").endswith("_test"):
        pytest.fail("WPMS_TEST_MYSQL_URL must be a MySQL URL whose database name ends in '_test'")
    engine = create_engine(url, pool_size=5, max_overflow=5, pool_pre_ping=True)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False)
    install_audit_listener(factory)
    try:
        yield factory
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def _make(factory, username, roles, is_active=True):
    s = factory()
    try:
        if not s.scalar(select(func.count(Role.id))):
            seed_roles(s)
        u = make_user(s, username, roles, is_active=is_active)
        return u.id
    finally:
        s.close()


def _active_admins(factory):
    s = factory()
    try:
        return set(s.scalars(
            select(User.username).join(User.roles).where(Role.name == ADMIN, User.is_active.is_(True))
        ).all())
    finally:
        s.close()


@contextmanager
def widened_race_window(monkeypatch, seconds=0.6):
    """Pause right after the admin count is read, so both transactions
    overlap inside the critical section if nothing serialises them."""
    real = svc._active_admin_ids

    def slow(session, lock):
        result = real(session, lock=lock)
        time.sleep(seconds)
        return result
    monkeypatch.setattr(svc, "_active_admin_ids", slow)
    yield


def run_concurrently(factory, *operations):
    """Run each operation(session) in its own thread/transaction, started together."""
    barrier = threading.Barrier(len(operations))
    results = [None] * len(operations)

    def worker(i, op):
        s = factory()
        try:
            barrier.wait()
            op(s)
            results[i] = "ok"
        except svc.UserAdminError as err:
            results[i] = err.code
        except Exception as err:  # pragma: no cover - surfaced in assertion
            results[i] = f"error:{type(err).__name__}"
        finally:
            s.close()

    threads = [threading.Thread(target=worker, args=(i, op)) for i, op in enumerate(operations)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    return results


@needs_mysql
def test_two_admins_deactivating_each_other(mysql_sessions, monkeypatch):
    a = _make(mysql_sessions, "admina", [ADMIN])
    b = _make(mysql_sessions, "adminb", [ADMIN])
    with widened_race_window(monkeypatch):
        results = run_concurrently(
            mysql_sessions,
            lambda s: svc.set_status(s, a, {"is_active": False}, actor_id=b),
            lambda s: svc.set_status(s, b, {"is_active": False}, actor_id=a),
        )
    assert sorted(results) == ["LAST_ADMIN", "ok"]
    assert len(_active_admins(mysql_sessions)) == 1


@needs_mysql
def test_deactivation_racing_role_removal(mysql_sessions, monkeypatch):
    a = _make(mysql_sessions, "admina", [ADMIN])
    b = _make(mysql_sessions, "adminb", [ADMIN])
    helper = _make(mysql_sessions, "helper", ["STOREKEEPER"])
    with widened_race_window(monkeypatch):
        results = run_concurrently(
            mysql_sessions,
            lambda s: svc.set_status(s, a, {"is_active": False}, actor_id=helper),
            lambda s: svc.set_roles(s, b, {"roles": ["STOREKEEPER"]}, actor_id=helper),
        )
    assert sorted(results) == ["LAST_ADMIN", "ok"]
    assert len(_active_admins(mysql_sessions)) == 1


@needs_mysql
def test_negative_control_without_locks_the_race_is_real(mysql_sessions, monkeypatch):
    """Proves the test can detect the bug: with locking disabled, both
    changes succeed and the system is left with NO active administrator."""
    a = _make(mysql_sessions, "admina", [ADMIN])
    b = _make(mysql_sessions, "adminb", [ADMIN])
    real = svc._active_admin_ids
    monkeypatch.setattr(svc, "_lock_admin_mutex", lambda s: None)
    monkeypatch.setattr(svc, "_active_admin_ids", lambda s, lock: real(s, lock=False))
    with widened_race_window(monkeypatch):
        results = run_concurrently(
            mysql_sessions,
            lambda s: svc.set_status(s, a, {"is_active": False}, actor_id=b),
            lambda s: svc.set_status(s, b, {"is_active": False}, actor_id=a),
        )
    assert results == ["ok", "ok"]
    assert _active_admins(mysql_sessions) == set()


@needs_mysql
def test_concurrent_creation_with_same_username(mysql_sessions, monkeypatch):
    actor = _make(mysql_sessions, "admina", [ADMIN])
    real_check = svc._check_unique

    def slow_check(*args, **kwargs):
        real_check(*args, **kwargs)
        time.sleep(0.6)  # both pass the pre-check before either inserts
    monkeypatch.setattr(svc, "_check_unique", slow_check)
    payload = {"username": "same.name", "full_name": "Same", "email": "a@wpms.example",
               "password": "Concurrent-Pass-2026", "roles": ["STOREKEEPER"]}
    other = dict(payload, email="b@wpms.example")
    results = run_concurrently(
        mysql_sessions,
        lambda s: svc.create_user(s, payload, actor_id=actor),
        lambda s: svc.create_user(s, other, actor_id=actor),
    )
    assert sorted(results) == ["DUPLICATE", "ok"]  # unique index + IntegrityError -> 409
    s = mysql_sessions()
    try:
        assert s.scalar(select(func.count(User.id)).where(User.username == "same.name")) == 1
    finally:
        s.close()


@needs_mysql
def test_concurrent_edits_of_same_user_are_serialised(mysql_sessions):
    actor = _make(mysql_sessions, "admina", [ADMIN])
    target = _make(mysql_sessions, "kamal", ["STOREKEEPER"])
    results = run_concurrently(
        mysql_sessions,
        lambda s: svc.update_profile(s, target, {"full_name": "Kamal One"}, actor_id=actor),
        lambda s: svc.set_roles(s, target, {"roles": ["MERCHANDISER"]}, actor_id=actor),
    )
    assert results == ["ok", "ok"]
    s = mysql_sessions()
    try:
        u = s.get(User, target)
        assert u.full_name == "Kamal One" and u.role_names == ["MERCHANDISER"]  # neither change lost
    finally:
        s.close()
