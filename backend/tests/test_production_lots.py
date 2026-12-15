"""Production Lots (Step 9.3.1): allocation rules, lifecycle, queries, security, audit.

All data is fictional; every test runs on its own in-memory database.
"""
import time

import pytest
from sqlalchemy import select

from app.models.grn import Grn, GrnItem
from app.models.production_lot import ProductionLot
from app.models.user import AuditActionEnum, AuditLog, User
from app.security.permissions import AUTH_TIME_KEY
from conftest import api_login, make_user
from grn_helpers import GRNS, STYLES, TODAY, body, make_customer, make_grn, make_style

LOTS = "/api/v1/production-lots"
ITEMS = f"{LOTS}/available-items"
SUMMARY = f"{LOTS}/summary"


# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------

def confirm(client, grn):
    resp = client.post(f"{GRNS}/{grn['id']}/confirm", json={"version": grn["version"]})
    assert resp.status_code == 200, body(resp)
    return body(resp)["data"]


@pytest.fixture
def world(client, db):
    """Customer A: confirmed GRN 000125 with TEST-A100 x550 and TEST-A200 x100.
    Customer B: confirmed GRN with its own style 'TEST-A100' x80 (same code, other customer).
    Plus a draft GRN and a cancelled GRN for customer A."""
    a = make_customer(db, "CUST-A", "Fictional Apparel A")
    b = make_customer(db, "CUST-B", "Fictional Apparel B")
    a100 = make_style(client, a.id, "TEST-A100", style_name="Denim A100")
    a200 = make_style(client, a.id, "TEST-A200")
    b100 = make_style(client, b.id, "TEST-A100")
    g1 = confirm(client, make_grn(client, a.id, [(a100["id"], 550), (a200["id"], 100)],
                                  paper_grn_number="000125"))
    g2 = confirm(client, make_grn(client, b.id, [(b100["id"], 80)], paper_grn_number="000126"))
    draft = make_grn(client, a.id, [(a100["id"], 40)], paper_grn_number="000127")
    cancelled = make_grn(client, a.id, [(a100["id"], 30)], paper_grn_number="000128")
    cancelled = body(client.post(f"{GRNS}/{cancelled['id']}/cancel", json={"version": 1, "reason": "x"}))["data"]
    item = {i["style_code"] + ("" if g is g1 else "-B"): i["id"]
            for g in (g1, g2) for i in g["items"]}
    return {
        "a": a.id, "b": b.id, "a100": a100["id"], "a200": a200["id"], "b100": b100["id"],
        "item": item["TEST-A100"], "item200": item["TEST-A200"], "item_b": item["TEST-A100-B"],
        "draft_item": draft["items"][0]["id"], "cancelled_item": cancelled["items"][0]["id"],
        "grn": g1, "grn_b": g2,
    }


def create(client, item_id, qty, **extra):
    return client.post(LOTS, json={"grn_item_id": item_id, "planned_qty": qty, **extra})


def make_lot(client, item_id, qty, **extra):
    resp = create(client, item_id, qty, **extra)
    assert resp.status_code == 201, body(resp)
    return body(resp)["data"]


def update(client, lot, **changes):
    return client.put(f"{LOTS}/{lot['id']}", json={"version": lot["version"], **changes})


def cancel(client, lot, reason="Customer changed instructions", **extra):
    payload = {"version": lot["version"], **extra}
    if reason is not None:
        payload["reason"] = reason
    return client.post(f"{LOTS}/{lot['id']}/cancel", json=payload)


def item_row(client, item_id):
    rows = body(client.get(f"{ITEMS}?allocation=all&grn_item_id={item_id}"))["data"]
    assert len(rows) == 1
    return rows[0]


def lot_audit(db, lot_id):
    return db.scalars(select(AuditLog).where(AuditLog.entity_name == "production_lots",
                                             AuditLog.entity_id == str(lot_id)).order_by(AuditLog.id)).all()


# ---------------------------------------------------------------------------
# Creation and allocation
# ---------------------------------------------------------------------------

def test_create_valid_draft_lot(client, world):
    resp = create(client, world["item"], 300, lot_name="Stone wash part", customer_instructions="Light blue",
                  remarks="first batch")
    assert resp.status_code == 201
    lot = body(resp)["data"]
    assert lot["lot_number"].startswith("LOT-") and len(lot["lot_number"]) == 15
    assert (lot["status"], lot["version"], lot["planned_qty"]) == ("DRAFT", 1, 300)
    assert (lot["paper_grn_number"], lot["style_code"], lot["customer_code"]) == ("000125", "TEST-A100", "CUST-A")
    assert lot["lot_name"] == "Stone wash part" and lot["customer_instructions"] == "Light blue"
    assert lot["created_by"]["username"] == "testadmin" and lot["updated_by"] is None
    assert lot["allocation"] == {
        "received_qty": 550, "allocated_qty": 300, "available_qty": 250,
        "allocation_status": "PARTIALLY_ALLOCATED", "draft_lot_count": 1, "max_planned_qty": 550,
    }
    assert "credit_limit" not in str(lot)


def test_lot_numbers_are_sequential_and_yearly(client, world, db):
    first = make_lot(client, world["item"], 1)["lot_number"]
    second = make_lot(client, world["item"], 1)["lot_number"]
    assert int(second[-6:]) == int(first[-6:]) + 1
    from datetime import date
    from app.services import document_sequence_service as seq
    assert seq.next_number(db, "LOT", "LOT", date(2031, 1, 1)) == "LOT-2031-000001"
    db.rollback()


def test_multiple_lots_partial_and_exact_full_allocation(client, world):
    make_lot(client, world["item"], 300)
    make_lot(client, world["item"], 200)
    row = item_row(client, world["item"])
    assert (row["allocated_qty"], row["available_qty"], row["allocation_status"], row["lot_count"]) == (
        500, 50, "PARTIALLY_ALLOCATED", 2)
    make_lot(client, world["item"], 50)                       # exactly the remainder
    row = item_row(client, world["item"])
    assert (row["available_qty"], row["allocation_status"]) == (0, "FULLY_ALLOCATED")


def test_over_allocation_rejected(client, world):
    make_lot(client, world["item"], 500)
    resp = create(client, world["item"], 51)
    assert resp.status_code == 409 and body(resp)["code"] == "INSUFFICIENT_AVAILABLE_QTY"
    assert body(resp)["errors"]["available_qty"] == 50
    assert create(client, world["item"], 551 - 500 - 1).status_code == 201   # 50 still fits
    assert create(client, world["item"], 1).status_code == 409
    assert item_row(client, world["item"])["allocated_qty"] == 550


@pytest.mark.parametrize("qty", [0, -5, 1.5, "abc", "", None, True, "2.0", 1_000_001])
def test_invalid_quantities_rejected(client, world, qty):
    resp = create(client, world["item"], qty)
    assert resp.status_code == 400 and "planned_qty" in body(resp)["errors"]


def test_whole_number_forms_accepted(client, world):
    assert body(create(client, world["item"], "15"))["data"]["planned_qty"] == 15
    assert body(create(client, world["item"], 3.0))["data"]["planned_qty"] == 3


@pytest.mark.parametrize("item_id,status", [(999999, 404), ("abc", 400), (None, 400), (0, 400)])
def test_invalid_or_missing_source_item(client, world, item_id, status):
    resp = client.post(LOTS, json={"grn_item_id": item_id, "planned_qty": 1})
    assert resp.status_code == status


@pytest.mark.parametrize("key", ["draft_item", "cancelled_item"])
def test_unconfirmed_grns_are_ineligible(client, world, key):
    resp = create(client, world[key], 1)
    assert resp.status_code == 409 and body(resp)["code"] == "GRN_NOT_CONFIRMED"
    ids = [r["grn_item_id"] for r in body(client.get(f"{ITEMS}?allocation=all"))["data"]]
    assert world[key] not in ids


def test_system_fields_cannot_be_supplied_on_create(client, world):
    for extra in ({"lot_number": "LOT-1999-000001"}, {"status": "CANCELLED"}, {"version": 3}):
        resp = create(client, world["item"], 1, **extra)
        assert resp.status_code == 400 and body(resp)["code"] == "IMMUTABLE_FIELD"


@pytest.mark.parametrize("field,limit", [("lot_name", 150), ("customer_instructions", 5000), ("remarks", 500)])
def test_text_limits(client, world, field, limit):
    assert create(client, world["item"], 1, **{field: "x" * limit}).status_code == 201
    resp = create(client, world["item"], 1, **{field: "x" * (limit + 1)})
    assert resp.status_code == 400 and field in body(resp)["errors"]


def test_invalid_body(client, world):
    assert client.post(LOTS, data="nope", content_type="application/json").status_code == 400
    assert client.post(LOTS, json=[1, 2]).status_code == 400


def test_inactive_customer_or_style_still_allowed_with_flags(client, world):
    client.patch(f"{STYLES}/{world['a100']}/status", json={"is_active": False})
    client.patch(f"/api/v1/customers/{world['a']}/status", json={"is_active": False})
    row = item_row(client, world["item"])
    assert row["customer_is_active"] is False and row["style_is_active"] is False
    lot = make_lot(client, world["item"], 10)
    assert lot["customer_is_active"] is False and lot["style_is_active"] is False
    # Nothing was reactivated as a side effect.
    assert body(client.get(f"{STYLES}/{world['a100']}"))["data"]["is_active"] is False
    assert body(client.get(f"/api/v1/customers/{world['a']}"))["data"]["is_active"] is False


def test_customer_specific_style_isolation(client, world):
    make_lot(client, world["item"], 550)                       # customer A's TEST-A100 fully allocated
    row_b = item_row(client, world["item_b"])                   # customer B's TEST-A100 untouched
    assert (row_b["customer_code"], row_b["available_qty"]) == ("CUST-B", 80)
    assert make_lot(client, world["item_b"], 80)["customer_code"] == "CUST-B"


def test_original_grn_is_not_changed(client, world, db):
    before = body(client.get(f"{GRNS}/{world['grn']['id']}"))["data"]
    lot = make_lot(client, world["item"], 300)
    update(client, lot, planned_qty=200)
    cancel(client, body(client.get(f"{LOTS}/{lot['id']}"))["data"])
    after = body(client.get(f"{GRNS}/{world['grn']['id']}"))["data"]
    assert after == before
    assert db.get(GrnItem, world["item"]).received_qty == 550


# ---------------------------------------------------------------------------
# Draft modification
# ---------------------------------------------------------------------------

def test_modify_draft_quantity_and_texts(client, world):
    lot = make_lot(client, world["item"], 300, lot_name="A", remarks="r")
    resp = update(client, lot, planned_qty=350, lot_name="B")
    assert resp.status_code == 200, body(resp)
    data = body(resp)["data"]
    assert (data["planned_qty"], data["lot_name"], data["remarks"], data["version"]) == (350, "B", "r", 2)
    assert data["updated_by"]["username"] == "testadmin"
    # Omitted fields kept; null/"" clears an optional field.
    data = body(update(client, data, remarks=None, customer_instructions=""))["data"]
    assert (data["lot_name"], data["remarks"], data["customer_instructions"]) == ("B", None, None)


def test_modify_respects_other_lots(client, world):
    lot1 = make_lot(client, world["item"], 300)
    make_lot(client, world["item"], 200)
    assert body(client.get(f"{LOTS}/{lot1['id']}"))["data"]["allocation"]["max_planned_qty"] == 350
    resp = update(client, lot1, planned_qty=351)
    assert resp.status_code == 409 and body(resp)["code"] == "INSUFFICIENT_AVAILABLE_QTY"
    assert update(client, lot1, planned_qty=350).status_code == 200
    assert item_row(client, world["item"])["available_qty"] == 0


def test_no_change_update_keeps_version(client, world, db):
    lot = make_lot(client, world["item"], 300, lot_name="Same")
    n = len(lot_audit(db, lot["id"]))
    data = body(update(client, lot, planned_qty=300, lot_name="Same"))["data"]
    assert data["version"] == 1 and len(lot_audit(db, lot["id"])) == n


@pytest.mark.parametrize("field,value", [("grn_item_id", "other"), ("lot_number", "LOT-2026-999999"),
                                         ("status", "CANCELLED"), ("cancel_reason", "x"), ("created_by_id", 9)])
def test_immutable_fields(client, world, field, value):
    lot = make_lot(client, world["item"], 10)
    if value == "other":
        value = world["item200"]
    resp = update(client, lot, **{field: value})
    assert resp.status_code == 400 and body(resp)["code"] == "IMMUTABLE_FIELD"
    after = body(client.get(f"{LOTS}/{lot['id']}"))["data"]
    assert (after["grn_item_id"], after["lot_number"], after["status"]) == (world["item"], lot["lot_number"], "DRAFT")


def test_unchanged_immutable_values_tolerated(client, world):
    lot = make_lot(client, world["item"], 10)
    resp = update(client, lot, grn_item_id=world["item"], lot_number=lot["lot_number"], status="DRAFT", remarks="ok")
    assert resp.status_code == 200 and body(resp)["data"]["remarks"] == "ok"


def test_stale_version_rejected_repeatedly(client, world):
    lot = make_lot(client, world["item"], 10)
    assert update(client, lot, planned_qty=11).status_code == 200
    for qty in (12, 13):
        resp = update(client, lot, planned_qty=qty)           # still version 1
        assert resp.status_code == 409 and body(resp)["code"] == "STALE_VERSION"
    assert body(client.get(f"{LOTS}/{lot['id']}"))["data"]["planned_qty"] == 11
    assert client.put(f"{LOTS}/{lot['id']}", json={"planned_qty": 5}).status_code == 400   # version required


def test_missing_lot(client, world):
    assert client.get(f"{LOTS}/999").status_code == 404
    assert client.put(f"{LOTS}/999", json={"version": 1}).status_code == 404
    assert client.post(f"{LOTS}/999/cancel", json={"version": 1, "reason": "x"}).status_code == 404
    assert client.delete(f"{LOTS}/1").status_code == 405


# ---------------------------------------------------------------------------
# Cancellation
# ---------------------------------------------------------------------------

def test_cancel_releases_quantity_and_keeps_history(client, world, db):
    lot = make_lot(client, world["item"], 550)
    assert create(client, world["item"], 1).status_code == 409
    resp = cancel(client, lot, reason="  Customer split the order  ")
    assert resp.status_code == 200
    data = body(resp)["data"]
    assert data["status"] == "CANCELLED" and data["cancel_reason"] == "Customer split the order"
    assert data["cancelled_by"]["username"] == "testadmin" and data["cancelled_at"]
    assert data["planned_qty"] == 550 and data["allocation"]["max_planned_qty"] is None
    assert item_row(client, world["item"])["available_qty"] == 550
    again = make_lot(client, world["item"], 550)
    assert again["lot_number"] != lot["lot_number"]           # numbers never reused
    assert db.get(ProductionLot, lot["id"]) is not None


@pytest.mark.parametrize("reason", [None, "", "    "])
def test_cancel_requires_reason(client, world, reason):
    lot = make_lot(client, world["item"], 10)
    resp = cancel(client, lot, reason=reason)
    assert resp.status_code == 400 and "reason" in body(resp)["errors"]
    assert body(client.get(f"{LOTS}/{lot['id']}"))["data"]["status"] == "DRAFT"


def test_cancelled_lot_cannot_be_edited_or_reactivated(client, world):
    lot = make_lot(client, world["item"], 10)
    data = body(cancel(client, lot))["data"]
    for resp in (update(client, data, planned_qty=5), update(client, data, status="DRAFT"),
                 cancel(client, data)):
        assert resp.status_code in (400, 409)
    assert body(update(client, data, remarks="x"))["code"] == "LOT_NOT_DRAFT"
    assert body(cancel(client, data))["code"] == "LOT_NOT_DRAFT"


def test_cancel_with_stale_version(client, world):
    lot = make_lot(client, world["item"], 10)
    update(client, lot, planned_qty=20)
    resp = cancel(client, lot)
    assert resp.status_code == 409 and body(resp)["code"] == "STALE_VERSION"


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------

def test_available_items_filters(client, world):
    make_lot(client, world["item"], 550)
    make_lot(client, world["item200"], 40)

    def ids(query):
        resp = client.get(f"{ITEMS}?{query}")
        assert resp.status_code == 200, body(resp)
        return {r["grn_item_id"] for r in body(resp)["data"]}

    assert ids("") == {world["item200"], world["item_b"]}               # default: open items
    assert ids("allocation=all") == {world["item"], world["item200"], world["item_b"]}
    assert ids("allocation=full") == {world["item"]}
    assert ids("allocation=partial") == {world["item200"]}
    assert ids("allocation=unallocated") == {world["item_b"]}
    assert ids(f"allocation=all&customer_id={world['b']}") == {world["item_b"]}
    assert ids("allocation=all&q=000126") == {world["item_b"]}
    assert ids("allocation=all&q=test-a200") == {world["item200"]}
    assert ids(f"allocation=all&q={world['grn']['grn_number'].lower()}") == {world["item"], world["item200"]}
    assert client.get(f"{ITEMS}?allocation=bogus").status_code == 400


def test_available_items_pagination(client, world):
    resp = client.get(f"{ITEMS}?allocation=all&page_size=2&page=2")
    assert body(resp)["meta"] == {"total": 3, "page": 2, "page_size": 2}
    assert len(body(resp)["data"]) == 1
    assert body(client.get(f"{ITEMS}?page_size=500"))["meta"]["page_size"] == 200   # bounded
    assert client.get(f"{ITEMS}?page=0").status_code == 400


def test_list_lots_search_filter_sort_paginate(client, world):
    l1 = make_lot(client, world["item"], 300, lot_name="Acid wash")
    l2 = make_lot(client, world["item"], 100)
    l3 = make_lot(client, world["item_b"], 80)
    cancel(client, l2)

    def numbers(query):
        resp = client.get(f"{LOTS}?{query}")
        assert resp.status_code == 200, body(resp)
        return [r["lot_number"] for r in body(resp)["data"]]

    assert numbers("") == [l3["lot_number"], l2["lot_number"], l1["lot_number"]]
    assert numbers("sort=oldest") == [l1["lot_number"], l2["lot_number"], l3["lot_number"]]
    assert numbers("sort=qty_desc")[0] == l1["lot_number"]
    assert numbers("status=cancelled") == [l2["lot_number"]]
    assert numbers(f"customer_id={world['b']}") == [l3["lot_number"]]
    assert numbers("q=acid") == [l1["lot_number"]]
    assert numbers("q=000126") == [l3["lot_number"]]
    assert numbers(f"q={l2['lot_number'].lower()}") == [l2["lot_number"]]
    resp = client.get(f"{LOTS}?page_size=1&page=3")
    assert body(resp)["meta"]["total"] == 3 and len(body(resp)["data"]) == 1
    assert client.get(f"{LOTS}?status=bogus").status_code == 400
    assert client.get(f"{LOTS}?sort=bogus").status_code == 400


def test_global_summary(client, world):
    empty = body(client.get(SUMMARY))["data"]
    assert (empty["confirmed_received_qty"], empty["allocated_qty"], empty["unallocated_qty"],
            empty["draft_lot_count"]) == (730, 0, 730, 0)            # 550 + 100 + 80; drafts/cancelled GRNs excluded
    make_lot(client, world["item"], 300)
    lot = make_lot(client, world["item"], 250)
    make_lot(client, world["item200"], 40)
    cancel(client, lot)
    data = body(client.get(SUMMARY))["data"]
    assert (data["confirmed_received_qty"], data["allocated_qty"], data["unallocated_qty"],
            data["draft_lot_count"], data["cancelled_lot_count"]) == (730, 340, 390, 2, 1)
    assert (data["confirmed_item_count"], data["fully_allocated_item_count"],
            data["partially_allocated_item_count"], data["unallocated_item_count"]) == (3, 0, 2, 1)


# ---------------------------------------------------------------------------
# Security
# ---------------------------------------------------------------------------

READ_ROLES = ["ADMIN", "PRODUCTION_MANAGER", "FLOOR_OPERATOR", "QUALITY_INSPECTOR", "STOREKEEPER", "MERCHANDISER"]
WRITE_ROLES = ["ADMIN", "PRODUCTION_MANAGER"]
ALL_ROLES = READ_ROLES + ["FINANCE_OFFICER"]


@pytest.mark.parametrize("role", ALL_ROLES)
def test_role_matrix(client, client_for, world, role):
    lot = make_lot(client, world["item"], 10)
    user = client_for([role])
    can_read = role in READ_ROLES
    can_write = role in WRITE_ROLES
    for url in (LOTS, ITEMS, SUMMARY, f"{LOTS}/{lot['id']}"):
        assert user.get(url).status_code == (200 if can_read else 403), url
    expected = 201 if can_write else 403
    assert create(user, world["item"], 1).status_code == expected
    assert update(user, lot, remarks="x").status_code == (200 if can_write else 403)
    fresh = body(client.get(f"{LOTS}/{lot['id']}"))["data"]
    assert cancel(user, fresh).status_code == (200 if can_write else 403)


def test_new_permissions_grant_no_grn_or_customer_writes(client_for, world):
    pm = client_for(["PRODUCTION_MANAGER"])
    assert pm.post(GRNS, json={}).status_code == 403
    assert pm.post(f"{GRNS}/{world['grn']['id']}/confirm", json={"version": 1}).status_code == 403
    assert pm.patch(f"/api/v1/customers/{world['a']}/status", json={"is_active": False}).status_code == 403
    floor = client_for(["FLOOR_OPERATOR"])
    assert floor.get("/api/v1/customers").status_code == 403          # no customer details / finance
    lookup = floor.get("/api/v1/lookups/customers")
    assert lookup.status_code == 200
    assert set(body(lookup)["data"][0]) == {"id", "code", "company_name", "is_active"}
    assert floor.get(GRNS).status_code == 403


def test_unauthenticated(anonymous_client, world):
    for method, url in (("get", LOTS), ("get", ITEMS), ("get", SUMMARY), ("get", f"{LOTS}/1"),
                        ("post", LOTS), ("put", f"{LOTS}/1"), ("post", f"{LOTS}/1/cancel")):
        assert getattr(anonymous_client, method)(url, json={}).status_code == 401


def test_csrf_required_for_writes(app, client, world):
    lot = make_lot(client, world["item"], 10)
    no_csrf = app.test_client()
    api_login(no_csrf, "testadmin")
    no_csrf.environ_base.pop("HTTP_X_CSRFTOKEN", None)
    for resp in (no_csrf.post(LOTS, json={"grn_item_id": world["item"], "planned_qty": 1}),
                 no_csrf.put(f"{LOTS}/{lot['id']}", json={"version": 1, "remarks": "x"}),
                 no_csrf.post(f"{LOTS}/{lot['id']}/cancel", json={"version": 1, "reason": "x"})):
        assert resp.status_code == 400 and body(resp)["code"] == "CSRF_FAILED"
    assert body(client.get(f"{LOTS}/{lot['id']}"))["data"]["version"] == 1


def test_temporary_password_blocks_production_lots(app, db, world):
    user = make_user(db, "tempmgr", ["PRODUCTION_MANAGER"], password="Temporary-Wash-2026!")
    user.must_change_password = True
    db.commit()
    c = app.test_client()
    assert api_login(c, "tempmgr", "Temporary-Wash-2026!").status_code == 200
    for method, url in (("get", LOTS), ("post", LOTS)):
        resp = getattr(c, method)(url, json={"grn_item_id": world["item"], "planned_qty": 1})
        assert resp.status_code == 403 and body(resp)["code"] == "PASSWORD_CHANGE_REQUIRED"


def test_expired_session_rejected(app, client_for, world):
    user = client_for(["PRODUCTION_MANAGER"])
    assert user.get(LOTS).status_code == 200
    with user.session_transaction() as s:
        s[AUTH_TIME_KEY] = time.time() - app.permanent_session_lifetime.total_seconds() - 5
    resp = user.post(LOTS, json={"grn_item_id": world["item"], "planned_qty": 1})
    assert resp.status_code == 401 and body(resp)["code"] == "SESSION_EXPIRED"


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------

def test_audit_create_update_cancel(client, world, db):
    lot = make_lot(client, world["item"], 300, lot_name="A")
    data = body(update(client, lot, planned_qty=250))["data"]
    cancel(client, data, reason="Plan dropped")
    rows = lot_audit(db, lot["id"])
    assert [r.action for r in rows] == [AuditActionEnum.INSERT, AuditActionEnum.UPDATE,
                                        AuditActionEnum.STATUS_TRANSITION]
    admin_id = db.scalar(select(User.id).where(User.username == "testadmin"))
    assert all(r.user_id == admin_id for r in rows)
    insert, upd, trans = rows
    assert insert.new_state["planned_qty"] == 300 and insert.new_state["lot_number"] == lot["lot_number"]
    assert upd.old_state["planned_qty"] == 300 and upd.new_state["planned_qty"] == 250
    assert upd.old_state["row_version"] == 1 and upd.new_state["row_version"] == 2
    assert trans.old_state["status"] == "DRAFT" and trans.new_state["status"] == "CANCELLED"
    assert trans.new_state["cancel_reason"] == "Plan dropped"


def test_failed_operations_write_no_audit(client, world, db):
    lot = make_lot(client, world["item"], 500)
    before = db.scalar(select(AuditLog.id).order_by(AuditLog.id.desc()).limit(1))
    create(client, world["item"], 51)                      # over-allocation
    update(client, lot, planned_qty=551)                   # too much
    update(client, {**lot, "version": 9}, planned_qty=10)  # stale
    cancel(client, lot, reason="")                         # no reason
    create(client, world["draft_item"], 1)                 # unconfirmed GRN
    after = db.scalar(select(AuditLog.id).order_by(AuditLog.id.desc()).limit(1))
    assert after == before


def test_rollback_discards_business_change_and_audit(app, world, db):
    """A failure after the flush (here: during commit) leaves neither the lot nor its audit row.
    An exception raised from COMMIT cannot prove that nothing was saved, so it
    is reported as COMMIT_OUTCOME_UNKNOWN (never as "nothing was saved")."""
    from app.services.errors import ServiceError
    from app.services.production_lot_service import ProductionLotService
    session = app.extensions["sqlalchemy_session"]()
    admin_id = db.scalar(select(User.id).where(User.username == "testadmin"))
    original_commit = session.commit

    def failing_commit():
        raise RuntimeError("simulated failure at commit")
    session.commit = failing_commit
    try:
        with pytest.raises(ServiceError) as err:
            ProductionLotService.create_draft(session, {"grn_item_id": world["item"], "planned_qty": 5}, admin_id)
        assert err.value.code == "COMMIT_OUTCOME_UNKNOWN" and err.value.status_code == 503
    finally:
        session.commit = original_commit
    db.expire_all()
    assert db.scalar(select(ProductionLot).limit(1)) is None
    assert db.scalar(select(AuditLog).where(AuditLog.entity_name == "production_lots").limit(1)) is None
