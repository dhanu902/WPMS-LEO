"""Step 9.3.1A — Production Lot transaction and test hardening (SQLite).

A  responses are prepared before COMMIT; nothing touches the database after
   COMMIT; confirmed rollback vs ambiguous commit outcome
D  audit atomicity under failure injection (create / update / cancel / audit)
E  authenticated audit actor through the real API
G  transaction ownership guard
H  numeric validation
J  recursive audit sanitisation

The real-server (MySQL / MariaDB) counterparts of A and D are in
test_production_lot_concurrency.py. All data is fictional.
"""
import json
import math
from contextlib import contextmanager

import pymysql
import pytest
from sqlalchemy import event, select
from sqlalchemy.exc import IntegrityError, OperationalError

import app.audit as audit
import app.services.production_lot_service as lot_svc
from app.audit import sanitize
from app.models.customer import Customer
from app.models.grn import DocumentSequence
from app.models.production_lot import ProductionLot, ProductionLotStatusEnum
from app.models.user import AuditActionEnum, AuditLog, User
from app.services.errors import ServiceError
from conftest import make_user
from grn_helpers import body
from test_production_lots import LOTS, create, lot_audit, make_lot, world  # noqa: F401  (fixture)

Lots = lot_svc.ProductionLotService
YEAR = __import__("datetime").date.today().year


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

@pytest.fixture
def session(app):
    """The application's request-scoped session (what the routes use)."""
    return app.extensions["sqlalchemy_session"]()


@pytest.fixture
def engine(app):
    return app.extensions["sqlalchemy_engine"]


@pytest.fixture
def admin_id(client, db):
    return db.scalar(select(User.id).where(User.username == "testadmin"))


@contextmanager
def recorded_sql(engine, session=None):
    """Record every SQL statement, and those issued after the real (connection-level)
    COMMIT. Savepoint releases are not commits."""
    log = {"all": [], "after_commit": [], "commits": 0}

    def before(conn, cursor, statement, params, context, executemany):
        log["all"].append(statement)
        if log["commits"]:
            log["after_commit"].append(statement)

    def on_commit(conn):
        log["commits"] += 1

    event.listen(engine, "before_cursor_execute", before)
    event.listen(engine, "commit", on_commit)
    try:
        yield log
    finally:
        event.remove(engine, "before_cursor_execute", before)
        event.remove(engine, "commit", on_commit)


def assert_plain_json(value, path="response"):
    """Only JSON-native values: no ORM objects, dates or enums that could lazy-load."""
    if isinstance(value, dict):
        for k, v in value.items():
            assert isinstance(k, str), path
            assert_plain_json(v, f"{path}.{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            assert_plain_json(v, f"{path}[{i}]")
    else:
        assert value is None or type(value) in (str, int, float, bool), f"{path} is {type(value).__name__}"


def lot_rows(db):
    db.expire_all()
    return [(l.id, l.lot_number, l.planned_qty, l.status, l.row_version, l.lot_name, l.cancel_reason)
            for l in db.scalars(select(ProductionLot).order_by(ProductionLot.id))]


def audit_rows(db):
    db.expire_all()
    return [(a.id, a.user_id, a.entity_name, a.entity_id, a.action, a.old_state, a.new_state)
            for a in db.scalars(select(AuditLog).order_by(AuditLog.id))]


def lot_seq(db):
    db.expire_all()
    row = db.scalar(select(DocumentSequence).where(DocumentSequence.sequence_name == "LOT"))
    return None if row is None else row.next_value


def disconnect_error(statement="COMMIT"):
    return OperationalError(statement, {}, pymysql.err.OperationalError(2013, "Lost connection to MySQL server"))


def server_error(code, statement="COMMIT"):
    return OperationalError(statement, {}, pymysql.err.OperationalError(code, "server rejected"))


@contextmanager
def failing_commit(session, exc, *, really_commit=False):
    original = session.commit

    def fake():
        if really_commit:
            original()
        raise exc
    session.commit = fake
    try:
        yield
    finally:
        session.commit = original


def fail_response_build(monkeypatch):
    def boom(_session, _lot):
        raise RuntimeError("simulated failure while preparing the response")
    monkeypatch.setattr(lot_svc, "lot_detail", boom)


# ---------------------------------------------------------------------------
# A. Response prepared before COMMIT; nothing after COMMIT
# ---------------------------------------------------------------------------

def test_create_update_cancel_issue_no_sql_after_commit(world, session, engine, admin_id, db):
    with recorded_sql(engine, session) as log:
        created = Lots.create_draft(session, {"grn_item_id": world["item"], "planned_qty": 120,
                                              "lot_name": "Wash A"}, admin_id)
    assert log["after_commit"] == [] and any("INSERT INTO production_lots" in s for s in log["all"])
    assert_plain_json(created)

    with recorded_sql(engine, session) as log:
        updated = Lots.update_draft(session, created["id"], {"version": 1, "planned_qty": 130}, admin_id)
    assert log["after_commit"] == [] and any(s.startswith("UPDATE production_lots") for s in log["all"])
    assert_plain_json(updated)

    with recorded_sql(engine, session) as log:
        cancelled = Lots.cancel(session, created["id"], {"version": 2, "reason": "Re-plan"}, admin_id)
    assert log["after_commit"] == []
    assert_plain_json(cancelled)

    # The prepared responses are exactly what a fresh read returns now.
    fresh = Lots.get_lot(db, created["id"])
    for key in ("lot_number", "planned_qty", "status", "version", "cancel_reason", "created_at"):
        assert cancelled[key] == fresh[key], key
    assert updated["planned_qty"] == 130 and updated["version"] == 2
    assert updated["allocation"]["allocated_qty"] == 130 and updated["allocation"]["available_qty"] == 420
    assert cancelled["status"] == "CANCELLED" and cancelled["allocation"]["allocated_qty"] == 0
    assert created["created_by"]["id"] == admin_id and created["created_at"]


def test_api_contract_unchanged(client, world):
    """POST / PUT / cancel responses carry the same fields and values as GET detail."""
    created = make_lot(client, world["item"], 100, lot_name="Batch 1")
    detail = body(client.get(f"{LOTS}/{created['id']}"))["data"]
    assert set(created) == set(detail)
    assert {k: v for k, v in created.items()} == detail
    updated = body(client.put(f"{LOTS}/{created['id']}", json={"version": 1, "remarks": "Rush"}))["data"]
    assert set(updated) == set(detail) and updated == body(client.get(f"{LOTS}/{created['id']}"))["data"]
    resp = client.post(f"{LOTS}/{created['id']}/cancel", json={"version": 2, "reason": "No longer needed"})
    assert resp.status_code == 200 and body(resp)["message"].endswith("cancelled")
    assert body(resp)["data"] == body(client.get(f"{LOTS}/{created['id']}"))["data"]


@pytest.mark.parametrize("operation", ["create", "update", "cancel"])
def test_failure_while_preparing_response_rolls_back_change_and_audit(operation, world, session, engine,
                                                                       admin_id, db, monkeypatch):
    base = None
    if operation != "create":
        base = Lots.create_draft(session, {"grn_item_id": world["item"], "planned_qty": 50}, admin_id)
    lots_before, audits_before, seq_before = lot_rows(db), audit_rows(db), lot_seq(db)
    fail_response_build(monkeypatch)
    with recorded_sql(engine, session) as log, pytest.raises(RuntimeError, match="preparing the response"):
        if operation == "create":
            Lots.create_draft(session, {"grn_item_id": world["item"], "planned_qty": 60}, admin_id)
        elif operation == "update":
            Lots.update_draft(session, base["id"], {"version": 1, "planned_qty": 70}, admin_id)
        else:
            Lots.cancel(session, base["id"], {"version": 1, "reason": "x"}, admin_id)
    # The business statement and the audit INSERT really ran (during flush)...
    business = "INSERT INTO production_lots" if operation == "create" else "UPDATE production_lots"
    assert any(s.startswith(business) for s in log["all"])
    assert any(s.startswith("INSERT INTO audit_logs") for s in log["all"])
    assert log["commits"] == 0
    # ...and neither survived.
    assert lot_rows(db) == lots_before
    assert audit_rows(db) == audits_before
    if seq_before is None:
        # First use: the counter row is created in its own short transaction on
        # purpose (MySQL/MariaDB; pysqlite's savepoint behaves alike). It may now
        # exist, but no value was consumed.
        assert lot_seq(db) in (None, 1)
    else:
        assert lot_seq(db) == seq_before


def test_ambiguous_commit_is_reported_as_unknown_and_not_retried(world, session, engine, admin_id, db):
    with recorded_sql(engine, session) as log, failing_commit(session, disconnect_error()):
        with pytest.raises(ServiceError) as err:
            Lots.create_draft(session, {"grn_item_id": world["item"], "planned_qty": 10}, admin_id)
    assert err.value.code == "COMMIT_OUTCOME_UNKNOWN" and err.value.status_code == 503
    assert "not known whether it was saved" in err.value.message
    assert "Nothing was saved" not in err.value.message
    assert sum(s.startswith("INSERT INTO production_lots") for s in log["all"]) == 1   # no automatic retry


def test_ambiguous_commit_when_the_commit_actually_succeeded(world, session, admin_id, db):
    """The connection drops after the server committed: the lot exists, and the
    employee is told the outcome is unknown — never that nothing was saved."""
    with failing_commit(session, disconnect_error(), really_commit=True):
        with pytest.raises(ServiceError) as err:
            Lots.create_draft(session, {"grn_item_id": world["item"], "planned_qty": 11}, admin_id)
    assert err.value.code == "COMMIT_OUTCOME_UNKNOWN"
    assert [r[2] for r in lot_rows(db)] == [11]


def test_server_rejected_commit_is_a_confirmed_rollback(world, session, admin_id, db):
    with failing_commit(session, server_error(1213)):
        with pytest.raises(ServiceError) as err:
            Lots.create_draft(session, {"grn_item_id": world["item"], "planned_qty": 12}, admin_id)
    assert err.value.code == "CONCURRENT_UPDATE" and "Nothing was saved" in err.value.message
    assert lot_rows(db) == [] and lot_seq(db) in (None, 1)
    with failing_commit(session, server_error(1180)), pytest.raises(OperationalError):
        Lots.create_draft(session, {"grn_item_id": world["item"], "planned_qty": 13}, admin_id)
    assert lot_rows(db) == []


def test_api_ambiguous_creation_response(client, world, app, monkeypatch):
    """The connection drops after the server committed: the API reports 503
    COMMIT_OUTCOME_UNKNOWN and does not claim that nothing was saved."""
    from sqlalchemy.orm import Session
    real_commit = Session.commit

    def mark(session, _ctx):
        if any(isinstance(o, ProductionLot) for o in session.new):
            session.info["test_lot_insert"] = True

    def commit_then_drop(self):
        inserted = self.info.pop("test_lot_insert", False)
        real_commit(self)
        if inserted:
            raise disconnect_error()
    event.listen(Session, "after_flush", mark)
    monkeypatch.setattr(Session, "commit", commit_then_drop)
    try:
        resp = create(client, world["item"], 15)
    finally:
        monkeypatch.undo()
        event.remove(Session, "after_flush", mark)
    assert resp.status_code == 503
    payload = body(resp)
    assert payload["code"] == "COMMIT_OUTCOME_UNKNOWN" and "not known" in payload["message"]
    assert "Nothing was saved" not in payload["message"]
    lots = body(client.get(LOTS))["data"]
    assert [l["planned_qty"] for l in lots] == [15]           # it was in fact saved: checking first matters


# ---------------------------------------------------------------------------
# D. Audit atomicity: failure in the audit insertion itself
# ---------------------------------------------------------------------------

def break_audit_rows(monkeypatch):
    real = audit._build_rows

    def broken(session):
        rows = real(session)
        for row in rows:
            row["entity_name"] = None          # violates audit_logs.entity_name NOT NULL
        return rows
    monkeypatch.setattr(audit, "_build_rows", broken)


@pytest.mark.parametrize("operation", ["create", "update", "cancel"])
def test_failed_audit_insert_prevents_the_business_change(operation, world, session, admin_id, db, monkeypatch):
    base = None
    if operation != "create":
        base = Lots.create_draft(session, {"grn_item_id": world["item"], "planned_qty": 40}, admin_id)
    lots_before, audits_before = lot_rows(db), audit_rows(db)
    break_audit_rows(monkeypatch)
    with pytest.raises(IntegrityError):
        if operation == "create":
            Lots.create_draft(session, {"grn_item_id": world["item"], "planned_qty": 41}, admin_id)
        elif operation == "update":
            Lots.update_draft(session, base["id"], {"version": 1, "planned_qty": 42}, admin_id)
        else:
            Lots.cancel(session, base["id"], {"version": 1, "reason": "x"}, admin_id)
    assert lot_rows(db) == lots_before and audit_rows(db) == audits_before


# ---------------------------------------------------------------------------
# E. Authenticated actor through the API
# ---------------------------------------------------------------------------

def user_id(db, username):
    return db.scalar(select(User.id).where(User.username == username))


def test_admin_creation_is_attributed_to_admin(client, world, db, admin_id):
    lot = make_lot(client, world["item"], 75, lot_name="Admin lot")
    [row] = lot_audit(db, lot["id"])
    assert (row.user_id, row.action, row.entity_id) == (admin_id, AuditActionEnum.INSERT, str(lot["id"]))
    assert row.new_state["planned_qty"] == 75 and row.new_state["status"] == "DRAFT"
    assert row.new_state["lot_number"] == lot["lot_number"] and row.new_state["created_by_id"] == admin_id
    assert row.old_state is None


def test_production_manager_create_edit_cancel_attribution(client, client_for, world, db, monkeypatch):
    pm = client_for(["PRODUCTION_MANAGER"], username="pm1")
    pm_id = user_id(db, "pm1")

    # The actor is read from Flask-Login's cache only: no SQL may run while resolving it,
    # even though the service's initial rollback has expired the signed-in user object.
    statements_inside_actor = []
    real_actor = audit._actor_id
    engine = client.application.extensions["sqlalchemy_engine"]
    inside = {"on": False}

    def watch(conn, cursor, statement, *args):
        if inside["on"]:
            statements_inside_actor.append(statement)

    def actor_probe():
        inside["on"] = True
        try:
            return real_actor()
        finally:
            inside["on"] = False
    monkeypatch.setattr(audit, "_actor_id", actor_probe)
    event.listen(engine, "before_cursor_execute", watch)
    try:
        lot = body(pm.post(LOTS, json={"grn_item_id": world["item"], "planned_qty": 200, "lot_name": "PM"}))["data"]
        pm.put(f"{LOTS}/{lot['id']}", json={"version": 1, "planned_qty": 210, "lot_name": "PM edited"})
        resp = pm.post(f"{LOTS}/{lot['id']}/cancel", json={"version": 2, "reason": "Customer withdrew"})
    finally:
        event.remove(engine, "before_cursor_execute", watch)
    assert resp.status_code == 200
    assert statements_inside_actor == []

    insert, update, transition = lot_audit(db, lot["id"])
    for row in (insert, update, transition):
        assert row.user_id == pm_id and row.entity_id == str(lot["id"])
    assert insert.action == AuditActionEnum.INSERT and insert.new_state["created_by_id"] == pm_id
    assert update.action == AuditActionEnum.UPDATE
    assert update.old_state == {"planned_qty": 200, "lot_name": "PM", "row_version": 1, "updated_by_id": None}
    assert update.new_state == {"planned_qty": 210, "lot_name": "PM edited", "row_version": 2, "updated_by_id": pm_id}
    assert transition.action == AuditActionEnum.STATUS_TRANSITION
    assert transition.old_state["status"] == "DRAFT" and transition.new_state["status"] == "CANCELLED"
    assert transition.new_state["cancel_reason"] == "Customer withdrew"
    assert transition.new_state["cancelled_by_id"] == pm_id and transition.new_state["row_version"] == 3


@pytest.mark.parametrize("role", ["FLOOR_OPERATOR", "QUALITY_INSPECTOR", "STOREKEEPER", "MERCHANDISER"])
def test_unauthorised_roles_cannot_write_and_leave_no_audit(client, client_for, world, db, role):
    lot = make_lot(client, world["item"], 20)
    other = client_for([role])
    before_lots, before_audit = lot_rows(db), audit_rows(db)
    assert other.post(LOTS, json={"grn_item_id": world["item"], "planned_qty": 5}).status_code == 403
    assert other.put(f"{LOTS}/{lot['id']}", json={"version": 1, "planned_qty": 6}).status_code == 403
    assert other.post(f"{LOTS}/{lot['id']}/cancel", json={"version": 1, "reason": "x"}).status_code == 403
    assert lot_rows(db) == before_lots and audit_rows(db) == before_audit


def test_actor_ids_in_request_bodies_are_refused(client, world, db):
    resp = create(client, world["item"], 5, created_by_id=999)
    assert resp.status_code == 400 and body(resp)["code"] == "IMMUTABLE_FIELD"
    lot = make_lot(client, world["item"], 5)
    for field in ("updated_by_id", "created_by_id", "cancelled_by_id"):
        resp = client.put(f"{LOTS}/{lot['id']}", json={"version": 1, field: 999})
        assert resp.status_code == 400 and body(resp)["code"] == "IMMUTABLE_FIELD", field
    assert all(r[1] is not None and r[1] != 999 for r in audit_rows(db) if r[2] == "production_lots")


def test_service_without_request_context_records_no_fabricated_actor(world, session, admin_id, db):
    """Outside a web request there is no authenticated employee: user_id stays NULL."""
    lot = Lots.create_draft(session, {"grn_item_id": world["item"], "planned_qty": 9}, admin_id)
    [row] = lot_audit(db, lot["id"])
    assert row.user_id is None and row.new_state["created_by_id"] == admin_id


# ---------------------------------------------------------------------------
# G. Transaction ownership guard
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("kind", ["pending", "flushed", "dirty"])
@pytest.mark.parametrize("operation", ["create", "update", "cancel"])
def test_unsaved_caller_work_is_neither_committed_nor_discarded(kind, operation, world, session, admin_id, db):
    base = Lots.create_draft(session, {"grn_item_id": world["item"], "planned_qty": 30}, admin_id)
    lots_before = lot_rows(db)
    customer = session.get(Customer, world["a"])
    marker = Customer(code="CUST-PENDING", company_name="Pending Work Ltd", billing_address="1 Road")
    if kind == "dirty":
        customer.company_name = "Edited By Caller"
    else:
        session.add(marker)
        if kind == "flushed":
            session.flush()
    with pytest.raises(lot_svc.TransactionOwnershipError):
        if operation == "create":
            Lots.create_draft(session, {"grn_item_id": world["item"], "planned_qty": 1}, admin_id)
        elif operation == "update":
            Lots.update_draft(session, base["id"], {"version": 1, "planned_qty": 31}, admin_id)
        else:
            Lots.cancel(session, base["id"], {"version": 1, "reason": "x"}, admin_id)
    # Not discarded: the caller's work is still there, untouched...
    if kind == "pending":
        assert marker in session.new
    elif kind == "flushed":
        assert session.scalar(select(Customer).where(Customer.code == "CUST-PENDING")) is marker
    else:
        assert customer in session.dirty and customer.company_name == "Edited By Caller"
    # ...nothing about the lot changed, and the caller can still commit its own work.
    assert lot_rows(db) == lots_before
    session.commit()
    db.expire_all()
    if kind == "dirty":
        assert db.get(Customer, world["a"]).company_name == "Edited By Caller"
    else:
        assert db.scalar(select(Customer).where(Customer.code == "CUST-PENDING")) is not None


def test_ownership_guard_does_not_block_read_only_transactions(world, session, admin_id):
    session.scalar(select(User).where(User.id == admin_id))       # read-only transaction open
    assert Lots.create_draft(session, {"grn_item_id": world["item"], "planned_qty": 3}, admin_id)["status"] == "DRAFT"


def test_after_rollback_and_commit_the_guard_resets(world, session, admin_id):
    session.add(Customer(code="CUST-TMP", company_name="Tmp", billing_address="x"))
    session.flush()
    session.rollback()
    assert Lots.create_draft(session, {"grn_item_id": world["item"], "planned_qty": 4}, admin_id)["status"] == "DRAFT"


# ---------------------------------------------------------------------------
# H. Numeric validation
# ---------------------------------------------------------------------------

def raw_post(client, url, text):
    return client.post(url, data=text, content_type="application/json")


@pytest.mark.parametrize("value", [True, False, None, "", "  ", -5, "-5", 0, "0", 1.5, "1.5", "1e3", "+5",
                                   "²", "５", "٣", "9" * 5000, "1" * 25, 1_000_001, "1000001", 10 ** 30, [], {}])
def test_planned_qty_rejections_are_controlled(client, world, value):
    resp = create(client, world["item"], value)
    assert resp.status_code == 400, (value, body(resp))
    assert body(resp)["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity", "1e400"])
def test_non_finite_json_numbers_are_controlled(client, world, literal):
    resp = raw_post(client, LOTS, f'{{"grn_item_id": {world["item"]}, "planned_qty": {literal}}}')
    assert resp.status_code == 400, body(resp)
    resp = raw_post(client, LOTS, f'{{"grn_item_id": {literal}, "planned_qty": 5}}')
    assert resp.status_code == 400, body(resp)


@pytest.mark.parametrize("value", [5, "5", " 7 ", 8.0])
def test_valid_quantities_still_accepted(client, world, value):
    resp = create(client, world["item"], value)
    assert resp.status_code == 201, body(resp)
    assert body(resp)["data"]["planned_qty"] == int(str(value).strip().split(".")[0])


@pytest.mark.parametrize("value", [2 ** 63, str(2 ** 70), "²", 1e20, -1, 0])
def test_identifier_bounds(client, world, value):
    resp = create(client, value, 5)
    assert resp.status_code == 400, body(resp)


def test_version_bounds_and_path_and_query_bounds(client, world):
    lot = make_lot(client, world["item"], 5)
    for version in (2 ** 31, 2 ** 63, "99999999999999999999", float("1e300"), "²", True):
        resp = client.put(f"{LOTS}/{lot['id']}", json={"version": version, "planned_qty": 6})
        assert resp.status_code == 400, (version, body(resp))
        resp = client.post(f"{LOTS}/{lot['id']}/cancel", json={"version": version, "reason": "x"})
        assert resp.status_code == 400, (version, body(resp))
    huge = 2 ** 64
    assert client.get(f"{LOTS}/{huge}").status_code == 404
    assert client.put(f"{LOTS}/{huge}", json={"version": 1}).status_code == 404
    assert client.post(f"{LOTS}/{huge}/cancel", json={"version": 1, "reason": "x"}).status_code == 404
    for query in ("customer_id=²", f"customer_id={2 ** 31}", f"grn_item_id={2 ** 64}", "page=1000000000000",
                  "page=²", "page_size=x"):
        assert client.get(f"{LOTS}?{query}").status_code == 400, query
        assert client.get(f"{LOTS}/available-items?{query}").status_code == 400, query
    assert client.get(f"{LOTS}?customer_id={world['a']}&page=2").status_code == 200


def test_whole_unit():
    w = lot_svc._whole
    assert w(5, "f") == 5 and w("12", "f") == 12 and w(3.0, "f") == 3 and w(" 4 ", "f") == 4
    for bad in (True, None, math.nan, math.inf, -math.inf, 2.5, "²", "１", "-1", "", object()):
        with pytest.raises(ServiceError):
            w(bad, "f")
    with pytest.raises(ServiceError) as err:
        w("9" * 4400, "f", maximum=10)          # beyond Python's int() digit limit: still a 400
    assert "between" in err.value.message


# ---------------------------------------------------------------------------
# J. Recursive audit sanitisation
# ---------------------------------------------------------------------------

def test_sanitize_removes_sensitive_keys_in_nested_lists_and_tuples():
    data = {
        "items": [{"password": "p", "qty": 1}, ({"api_token": "t", "ok": True}, "x"), [{"client_secret": 1}]],
        "meta": {"csrf_token": "c", "inner": [{"cookie": "k", "keep": 2}]},
        "roles": ["ADMIN", "PRODUCTION_MANAGER"],
        "password_changed": True,
        "when": __import__("datetime").date(2026, 12, 1),
    }
    clean = sanitize(data)
    assert clean == {
        "items": [{"qty": 1}, [{"ok": True}, "x"], [{}]],
        "meta": {"inner": [{"keep": 2}]},
        "roles": ["ADMIN", "PRODUCTION_MANAGER"],
        "password_changed": True,
        "when": "2026-12-01",
    }
    text = json.dumps(clean)
    for key in ("password\"", "api_token", "client_secret", "csrf_token", "cookie"):
        assert key not in text


def test_sanitize_keeps_existing_formats():
    from decimal import Decimal
    assert sanitize({"qty": 5, "kg": Decimal("1.50"), "status": ProductionLotStatusEnum.DRAFT,
                     "names": ("a", "b"), "none": None}) == {
        "qty": 5, "kg": "1.50", "status": "DRAFT", "names": ["a", "b"], "none": None}
    assert sanitize(None) is None


def test_failed_creation_with_existing_counter_consumes_no_number(world, session, admin_id, db, monkeypatch):
    first = Lots.create_draft(session, {"grn_item_id": world["item"], "planned_qty": 5}, admin_id)
    assert first["lot_number"] == f"LOT-{YEAR}-000001" and lot_seq(db) == 2
    fail_response_build(monkeypatch)
    with pytest.raises(RuntimeError):
        Lots.create_draft(session, {"grn_item_id": world["item"], "planned_qty": 6}, admin_id)
    monkeypatch.undo()
    assert lot_seq(db) == 2                                    # increment rolled back
    second = Lots.create_draft(session, {"grn_item_id": world["item"], "planned_qty": 7}, admin_id)
    assert second["lot_number"] == f"LOT-{YEAR}-000002"
    assert second["allocation"]["allocated_qty"] == 12         # the failed 6 reserved nothing
