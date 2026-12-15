"""
Concurrency tests for GRN confirmation and GRN numbering.

1. Always-run (SQLite): the lock statements compile to SELECT ... FOR UPDATE
   on MySQL.
2. Real concurrent transactions on MySQL/MariaDB (InnoDB). Opt-in with
       WPMS_TEST_MYSQL_URL=mysql+pymysql://user:pw@127.0.0.1:3306/<name>_test
   (database name MUST end in "_test"; its tables are dropped/recreated).
"""
import itertools
import os
import threading
import time
from datetime import date

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.dialects import mysql
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

import app.services.grn_service as grn_svc
from app.audit import install_audit_listener
from app.models.base import Base
from app.models.customer import Customer, GarmentStyle
from app.models.grn import DocumentSequence, Grn, GrnItem, GrnStatusEnum
from app.services.errors import ServiceError
from app.services.style_service import StyleService
from conftest import make_user


def test_lock_statements_compile_to_for_update_on_mysql():
    dialect = mysql.dialect()
    grn = select(Grn).where(Grn.id == 1).with_for_update()
    seq = select(DocumentSequence).where(DocumentSequence.sequence_name == "GRN").with_for_update()
    for stmt in (grn, seq):
        assert str(stmt.compile(dialect=dialect)).rstrip().endswith("FOR UPDATE")
    shared = select(GarmentStyle).with_for_update(read=True)
    assert "LOCK IN SHARE MODE" in str(shared.compile(dialect=dialect)) or \
        "FOR SHARE" in str(shared.compile(dialect=dialect))


MYSQL_URL = os.getenv("WPMS_TEST_MYSQL_URL")
needs_mysql = pytest.mark.skipif(not MYSQL_URL, reason="set WPMS_TEST_MYSQL_URL to a *_test database")


@pytest.fixture
def mysql_sessions():
    url = make_url(MYSQL_URL)
    # mysql+pymysql:// or mariadb+pymysql:// (both select the separate-transaction
    # sequence initialisation, see document_sequence_service.MYSQL_FAMILY).
    if url.get_backend_name() not in ("mysql", "mariadb") or not (url.database or "").endswith("_test"):
        pytest.fail("WPMS_TEST_MYSQL_URL must be a mysql+/mariadb+ URL whose database name ends in '_test'")
    engine = create_engine(url, pool_size=12, max_overflow=4, pool_pre_ping=True)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False)
    install_audit_listener(factory)
    try:
        yield factory
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


@pytest.fixture
def world(mysql_sessions):
    s = mysql_sessions()
    try:
        user_id = make_user(s, "clerk", ["STOREKEEPER"]).id
        customer = Customer(code="CUST-A", company_name="Fictional A", billing_address="1 Test Road")
        other = Customer(code="CUST-B", company_name="Fictional B", billing_address="2 Test Road")
        s.add_all([customer, other])
        s.commit()
        style, _ = StyleService.create_or_reuse(s, {"customer_id": customer.id, "style_code": "ST-1"})
        other_style, _ = StyleService.create_or_reuse(s, {"customer_id": other.id, "style_code": "ST-1"})
        return {"user": user_id, "customer": customer.id, "other": other.id,
                "style": style["id"], "other_style": other_style["id"]}
    finally:
        s.close()


def run_concurrently(factory, operations):
    barrier = threading.Barrier(len(operations))
    results = [None] * len(operations)

    def worker(i, op):
        s = factory()
        try:
            barrier.wait()
            results[i] = ("ok", op(s))
        except ServiceError as err:
            results[i] = (err.code, None)
        except Exception as err:  # pragma: no cover - surfaced in assertion
            results[i] = (f"error:{type(err).__name__}:{err}", None)
        finally:
            s.close()

    threads = [threading.Thread(target=worker, args=(i, op)) for i, op in enumerate(operations)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=90)
    return results


_papers = itertools.count(1)


def _draft(factory, world):
    s = factory()
    try:
        return grn_svc.GrnService.create_draft(s, {
            "paper_grn_number": f"P{next(_papers):06d}",
            "customer_id": world["customer"], "received_date": date.today().isoformat(),
            "items": [{"style_id": world["style"], "received_qty": 10}],
        }, world["user"])
    finally:
        s.close()


def _slow_require_draft(monkeypatch, seconds=0.6):
    real = grn_svc._require_draft

    def slow(grn):
        real(grn)
        time.sleep(seconds)
    monkeypatch.setattr(grn_svc, "_require_draft", slow)


@needs_mysql
def test_concurrent_double_confirm_only_one_wins(mysql_sessions, world, monkeypatch):
    grn = _draft(mysql_sessions, world)
    _slow_require_draft(monkeypatch)
    confirm = lambda s: grn_svc.GrnService.confirm(s, grn["id"], {"version": 1}, world["user"])  # noqa: E731
    results = run_concurrently(mysql_sessions, [confirm, confirm])
    codes = sorted(r[0] for r in results)
    assert codes == ["GRN_ALREADY_CONFIRMED", "ok"], results
    s = mysql_sessions()
    try:
        row = s.get(Grn, grn["id"])
        assert row.status == GrnStatusEnum.CONFIRMED and row.row_version == 2
    finally:
        s.close()


@needs_mysql
def test_confirm_racing_cancel(mysql_sessions, world, monkeypatch):
    grn = _draft(mysql_sessions, world)
    _slow_require_draft(monkeypatch)
    results = run_concurrently(mysql_sessions, [
        lambda s: grn_svc.GrnService.confirm(s, grn["id"], {"version": 1}, world["user"]),
        lambda s: grn_svc.GrnService.cancel(s, grn["id"], {"version": 1}, world["user"]),
    ])
    codes = [r[0] for r in results]
    assert codes.count("ok") == 1, results
    assert set(codes) - {"ok"} <= {"GRN_ALREADY_CONFIRMED", "GRN_NOT_DRAFT"}


@needs_mysql
def test_negative_control_without_row_lock_double_confirm_happens(mysql_sessions, world, monkeypatch):
    """Proves the test can detect the bug: without the row lock both succeed."""
    grn = _draft(mysql_sessions, world)
    monkeypatch.setattr(grn_svc, "_locked_grn", lambda s, i: s.get(Grn, i))
    _slow_require_draft(monkeypatch)
    confirm = lambda s: grn_svc.GrnService.confirm(s, grn["id"], {"version": 1}, world["user"])  # noqa: E731
    results = run_concurrently(mysql_sessions, [confirm, confirm])
    assert [r[0] for r in results] == ["ok", "ok"]


@needs_mysql
def test_concurrent_drafts_get_unique_consecutive_numbers(mysql_sessions, world):
    # Includes the very first GRN of the year: the counter row is created
    # concurrently by several transactions.
    n = 8
    papers = [f"N{i:06d}" for i in range(n)]
    results = run_concurrently(mysql_sessions, [
        (lambda paper: lambda s: grn_svc.GrnService.create_draft(s, {
            "paper_grn_number": paper,
            "customer_id": world["customer"], "received_date": date.today().isoformat(), "items": [],
        }, world["user"]))(p) for p in papers])
    assert all(r[0] == "ok" for r in results), results
    numbers = sorted(r[1]["grn_number"] for r in results)
    year = date.today().year
    assert numbers == [f"GRN-{year}-{i:06d}" for i in range(1, n + 1)]


@needs_mysql
def test_mysql_enforces_composite_customer_keys(mysql_sessions, world):
    grn = _draft(mysql_sessions, world)
    s = mysql_sessions()
    try:
        s.add(GrnItem(grn_id=grn["id"], customer_id=world["customer"],
                      style_id=world["other_style"], received_qty=1))
        with pytest.raises(IntegrityError):
            s.commit()
        s.rollback()
        s.add(GrnItem(grn_id=grn["id"], customer_id=world["other"],
                      style_id=world["other_style"], received_qty=1))
        with pytest.raises(IntegrityError):
            s.commit()
        s.rollback()
        s.add(GrnItem(grn_id=grn["id"], customer_id=world["customer"],
                      style_id=world["style"], received_qty=0))
        with pytest.raises(Exception):  # CHECK constraint (MariaDB / MySQL 8.0.16+)
            s.commit()
        s.rollback()
        assert s.scalar(select(func.count()).select_from(GrnItem)) == 1
    finally:
        s.close()


@needs_mysql
def test_concurrent_style_registration_reuses(mysql_sessions, world):
    register = lambda code: (lambda s: StyleService.create_or_reuse(  # noqa: E731
        s, {"customer_id": world["customer"], "style_code": code}))
    results = run_concurrently(mysql_sessions, [register("new-77"), register("NEW-77"), register(" New-77 ")])
    assert all(r[0] == "ok" for r in results), results
    ids = {r[1][0]["id"] for r in results}
    assert len(ids) == 1
    assert sorted(r[1][1] for r in results) == [False, True, True]


@needs_mysql
def test_concurrent_duplicate_paper_numbers_only_one_wins(mysql_sessions, world):
    """Same paper number submitted at the same time, for different customers
    and in different letter case: exactly one GRN is created, the others get
    409 DUPLICATE_PAPER_GRN (the UNIQUE constraint decides), and no system
    GRN number is lost."""
    def submit(customer, paper):
        return lambda s: grn_svc.GrnService.create_draft(s, {
            "paper_grn_number": paper, "customer_id": world[customer],
            "received_date": date.today().isoformat(), "items": [],
        }, world["user"])

    ops = [submit("customer" if i % 2 else "other", "bk-001234" if i % 3 else "BK-001234") for i in range(6)]
    results = run_concurrently(mysql_sessions, ops)
    codes = sorted(r[0] for r in results)
    assert codes == ["DUPLICATE_PAPER_GRN"] * 5 + ["ok"], results
    s = mysql_sessions()
    try:
        rows = s.scalars(select(Grn)).all()
        assert [(g.paper_grn_number, g.grn_number[-6:]) for g in rows] == [("BK-001234", "000001")]
    finally:
        s.close()
