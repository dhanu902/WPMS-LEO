"""Goods Received Notes (Step 9.2): numbering, validation, lifecycle, integrity, audit, RBAC."""
import re
from datetime import date, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models.grn import Grn, GrnItem, GrnStatusEnum
from app.models.user import AuditActionEnum, AuditLog
from app.services.grn_service import format_grn_number, next_grn_number
from grn_helpers import GRNS, STYLES, TODAY, body, make_customer, make_grn, make_style, next_paper


@pytest.fixture
def setup(client, db):
    """Customer A with two styles, customer B with one style."""
    a = make_customer(db, "CUST-A", "Fictional Apparel A")
    b = make_customer(db, "CUST-B", "Fictional Apparel B")
    s1 = make_style(client, a.id, "A-STYLE-1")
    s2 = make_style(client, a.id, "A-STYLE-2")
    sb = make_style(client, b.id, "B-STYLE-1")
    return {"a": a.id, "b": b.id, "s1": s1["id"], "s2": s2["id"], "sb": sb["id"]}


def confirm(client, grn, **extra):
    return client.post(f"{GRNS}/{grn['id']}/confirm", json={"version": grn["version"], **extra})


def cancel(client, grn, **extra):
    return client.post(f"{GRNS}/{grn['id']}/cancel", json={"version": grn["version"], **extra})


# -- numbering ---------------------------------------------------------------

def test_grn_number_format_and_sequence(client, setup):
    first = make_grn(client, setup["a"], [(setup["s1"], 5)])
    second = make_grn(client, setup["a"], [(setup["s1"], 5)])
    year = date.today().year
    assert first["grn_number"] == f"GRN-{year}-000001"
    assert second["grn_number"] == f"GRN-{year}-000002"
    assert re.fullmatch(r"GRN-\d{4}-\d{6}", first["grn_number"])


def test_client_cannot_choose_grn_number(client, setup):
    grn = make_grn(client, setup["a"], [(setup["s1"], 1)], grn_number="GRN-1999-999999")
    assert grn["grn_number"] != "GRN-1999-999999"


def test_counter_restarts_each_year(db):
    assert next_grn_number(db, date(2026, 12, 31)) == "GRN-2026-000001"
    assert next_grn_number(db, date(2026, 12, 31)) == "GRN-2026-000002"
    assert next_grn_number(db, date(2027, 1, 1)) == "GRN-2027-000001"
    db.commit()
    assert format_grn_number(2026, 42) == "GRN-2026-000042"


def test_grn_number_unique_in_database(client, db, setup):
    grn = make_grn(client, setup["a"], [(setup["s1"], 1)])
    db.add(Grn(grn_number=grn["grn_number"], customer_id=setup["a"], received_date=date.today(),
               status=GrnStatusEnum.DRAFT, row_version=1, created_by_id=grn["created_by"]["id"]))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


# -- create draft ------------------------------------------------------------

def test_create_draft_with_multiple_lines(client, setup):
    grn = make_grn(client, setup["a"], [(setup["s1"], 120), (setup["s2"], 80)],
                   customer_reference="PO-778", vehicle_number="WP-CAB-1234", remarks="Fictional delivery")
    assert grn["status"] == "DRAFT" and grn["version"] == 1
    assert grn["item_count"] == 2 and grn["total_qty"] == 200
    assert [i["style_code"] for i in grn["items"]] == ["A-STYLE-1", "A-STYLE-2"]
    assert grn["created_by"]["username"] == "testadmin"
    assert grn["customer_reference"] == "PO-778"


def test_draft_may_be_saved_without_lines(client, setup):
    resp = client.post(GRNS, json={"paper_grn_number": next_paper(), "customer_id": setup["a"], "received_date": TODAY, "items": []})
    assert resp.status_code == 201 and body(resp)["data"]["item_count"] == 0


def test_duplicate_style_in_one_grn_rejected(client, setup):
    resp = client.post(GRNS, json={"paper_grn_number": next_paper(), "customer_id": setup["a"], "received_date": TODAY, "items": [
        {"style_id": setup["s1"], "received_qty": 1}, {"style_id": setup["s1"], "received_qty": 2}]})
    assert resp.status_code == 400
    assert "Duplicate style" in body(resp)["errors"]["items"]["1"]


@pytest.mark.parametrize("qty", [0, -5, 1.5, "abc", "", None, True, 1_000_001, "12.0"])
def test_quantity_must_be_positive_whole_number(client, setup, qty):
    resp = client.post(GRNS, json={"paper_grn_number": next_paper(), "customer_id": setup["a"], "received_date": TODAY,
                                   "items": [{"style_id": setup["s1"], "received_qty": qty}]})
    assert resp.status_code == 400, qty
    assert "0" in body(resp)["errors"]["items"]


@pytest.mark.parametrize("qty,stored", [(7, 7), ("15", 15), (3.0, 3), (1_000_000, 1_000_000)])
def test_whole_number_quantities_accepted(client, setup, qty, stored):
    resp = client.post(GRNS, json={"paper_grn_number": next_paper(), "customer_id": setup["a"], "received_date": TODAY,
                                   "items": [{"style_id": setup["s1"], "received_qty": qty}]})
    assert resp.status_code == 201
    assert body(resp)["data"]["items"][0]["received_qty"] == stored


def test_style_of_another_customer_rejected(client, setup):
    resp = client.post(GRNS, json={"paper_grn_number": next_paper(), "customer_id": setup["a"], "received_date": TODAY,
                                   "items": [{"style_id": setup["sb"], "received_qty": 1}]})
    assert resp.status_code == 400
    assert "not found for this customer" in body(resp)["errors"]["items"]["0"]


def test_inactive_style_rejected(client, setup):
    client.patch(f"{STYLES}/{setup['s2']}/status", json={"is_active": False})
    resp = client.post(GRNS, json={"paper_grn_number": next_paper(), "customer_id": setup["a"], "received_date": TODAY,
                                   "items": [{"style_id": setup["s2"], "received_qty": 1}]})
    assert resp.status_code == 400 and "inactive" in body(resp)["errors"]["items"]["0"]


@pytest.mark.parametrize("received", [None, "", "2026-13-01", "yesterday",
                                      (date.today() + timedelta(days=1)).isoformat()])
def test_received_date_validation(client, setup, received):
    resp = client.post(GRNS, json={"paper_grn_number": next_paper(), "customer_id": setup["a"], "received_date": received, "items": []})
    assert resp.status_code == 400 and "received_date" in body(resp)["errors"]


def test_customer_must_exist_and_be_active(client, db, setup):
    assert client.post(GRNS, json={"paper_grn_number": next_paper(), "customer_id": 999, "received_date": TODAY}).status_code == 404
    inactive = make_customer(db, "CUST-X", "Inactive", active=False)
    resp = client.post(GRNS, json={"paper_grn_number": next_paper(), "customer_id": inactive.id, "received_date": TODAY})
    assert resp.status_code == 409 and body(resp)["code"] == "CUSTOMER_INACTIVE"


def test_header_field_lengths(client, setup):
    resp = client.post(GRNS, json={"paper_grn_number": next_paper(), "customer_id": setup["a"], "received_date": TODAY,
                                   "vehicle_number": "V" * 31})
    assert resp.status_code == 400 and "vehicle_number" in body(resp)["errors"]


# -- edit draft --------------------------------------------------------------

def test_update_draft_add_update_remove_lines(client, setup):
    grn = make_grn(client, setup["a"], [(setup["s1"], 10)])
    kept_id = grn["items"][0]["id"]
    resp = client.put(f"{GRNS}/{grn['id']}", json={
        "version": grn["version"], "customer_id": setup["a"], "received_date": TODAY, "remarks": "edited",
        "items": [{"id": kept_id, "style_id": setup["s1"], "received_qty": 12},
                  {"style_id": setup["s2"], "received_qty": 3}],
    })
    assert resp.status_code == 200, body(resp)
    data = body(resp)["data"]
    assert data["version"] == 2 and data["remarks"] == "edited"
    assert [(i["id"] == kept_id, i["received_qty"]) for i in data["items"]] == [(True, 12), (False, 3)]

    resp = client.put(f"{GRNS}/{grn['id']}", json={
        "version": 2, "customer_id": setup["a"], "received_date": TODAY,
        "items": [{"style_id": setup["s2"], "received_qty": 3, "id": data["items"][1]["id"]}],
    })
    assert [i["style_code"] for i in body(resp)["data"]["items"]] == ["A-STYLE-2"]


def test_swapping_styles_between_lines(client, setup):
    grn = make_grn(client, setup["a"], [(setup["s1"], 1), (setup["s2"], 2)])
    l1, l2 = grn["items"]
    resp = client.put(f"{GRNS}/{grn['id']}", json={
        "version": 1, "customer_id": setup["a"], "received_date": TODAY,
        "items": [{"id": l1["id"], "style_id": setup["s2"], "received_qty": 1},
                  {"id": l2["id"], "style_id": setup["s1"], "received_qty": 2}],
    })
    assert resp.status_code == 200, body(resp)
    assert sorted((i["style_code"], i["received_qty"]) for i in body(resp)["data"]["items"]) == [
        ("A-STYLE-1", 2), ("A-STYLE-2", 1)]


def test_changing_customer_replaces_lines(client, setup):
    grn = make_grn(client, setup["a"], [(setup["s1"], 1)])
    resp = client.put(f"{GRNS}/{grn['id']}", json={
        "version": 1, "customer_id": setup["b"], "received_date": TODAY,
        "items": [{"id": grn["items"][0]["id"], "style_id": setup["sb"], "received_qty": 4}],
    })
    assert resp.status_code == 200, body(resp)
    data = body(resp)["data"]
    assert data["customer_code"] == "CUST-B" and data["items"][0]["style_code"] == "B-STYLE-1"


def test_stale_version_rejected(client, setup):
    grn = make_grn(client, setup["a"], [(setup["s1"], 1)])
    payload = {"customer_id": setup["a"], "received_date": TODAY,
               "items": [{"style_id": setup["s1"], "received_qty": 2}]}
    assert client.put(f"{GRNS}/{grn['id']}", json={**payload, "version": 1}).status_code == 200
    resp = client.put(f"{GRNS}/{grn['id']}", json={**payload, "version": 1})
    assert resp.status_code == 409 and body(resp)["code"] == "STALE_VERSION"
    assert client.put(f"{GRNS}/{grn['id']}", json=payload).status_code == 400  # version required


def test_line_from_another_grn_rejected(client, setup):
    g1 = make_grn(client, setup["a"], [(setup["s1"], 1)])
    g2 = make_grn(client, setup["a"], [(setup["s2"], 1)])
    resp = client.put(f"{GRNS}/{g2['id']}", json={
        "version": 1, "customer_id": setup["a"], "received_date": TODAY,
        "items": [{"id": g1["items"][0]["id"], "style_id": setup["s1"], "received_qty": 9}]})
    assert resp.status_code == 400
    assert body(client.get(f"{GRNS}/{g1['id']}"))["data"]["items"][0]["received_qty"] == 1


# -- confirm / cancel --------------------------------------------------------

def test_confirm_locks_grn(client, setup):
    grn = make_grn(client, setup["a"], [(setup["s1"], 10)])
    resp = confirm(client, grn)
    assert resp.status_code == 200
    data = body(resp)["data"]
    assert data["status"] == "CONFIRMED" and data["confirmed_by"]["username"] == "testadmin"
    assert data["confirmed_at"] and data["version"] == 2

    edit = client.put(f"{GRNS}/{grn['id']}", json={"version": 2, "customer_id": setup["a"],
                                                    "received_date": TODAY, "items": []})
    assert edit.status_code == 409 and body(edit)["code"] == "GRN_ALREADY_CONFIRMED"
    assert body(cancel(client, data))["code"] == "GRN_ALREADY_CONFIRMED"
    assert client.delete(f"{GRNS}/{grn['id']}").status_code == 405
    assert body(client.get(f"{GRNS}/{grn['id']}"))["data"]["items"][0]["received_qty"] == 10


def test_double_confirm_rejected(client, setup):
    grn = make_grn(client, setup["a"], [(setup["s1"], 10)])
    assert confirm(client, grn).status_code == 200
    again = confirm(client, grn)  # same (old) version, e.g. a double click
    assert again.status_code == 409 and body(again)["code"] == "GRN_ALREADY_CONFIRMED"
    again = client.post(f"{GRNS}/{grn['id']}/confirm", json={"version": 2})
    assert again.status_code == 409 and body(again)["code"] == "GRN_ALREADY_CONFIRMED"


def test_confirm_requires_lines_and_version(client, setup):
    empty = make_grn(client, setup["a"], [])
    resp = confirm(client, empty)
    assert resp.status_code == 400 and body(resp)["code"] == "GRN_EMPTY"
    assert client.post(f"{GRNS}/{empty['id']}/confirm", json={}).status_code == 400
    assert body(client.get(f"{GRNS}/{empty['id']}"))["data"]["status"] == "DRAFT"


def test_confirm_refused_when_style_deactivated_after_drafting(client, setup):
    grn = make_grn(client, setup["a"], [(setup["s1"], 1), (setup["s2"], 1)])
    client.patch(f"{STYLES}/{setup['s2']}/status", json={"is_active": False})
    resp = confirm(client, grn)
    assert resp.status_code == 409 and body(resp)["code"] == "STYLE_INACTIVE"
    assert body(resp)["errors"]["styles"] == ["A-STYLE-2"]


def test_confirm_refused_for_inactive_customer(client, setup):
    grn = make_grn(client, setup["a"], [(setup["s1"], 1)])
    client.patch(f"/api/v1/customers/{setup['a']}/status", json={"is_active": False})
    resp = confirm(client, grn)
    assert resp.status_code == 409 and body(resp)["code"] == "CUSTOMER_INACTIVE"


def test_cancel_draft(client, setup):
    grn = make_grn(client, setup["a"], [(setup["s1"], 1)])
    resp = cancel(client, grn, reason="Entered twice")
    assert resp.status_code == 200
    data = body(resp)["data"]
    assert data["status"] == "CANCELLED" and data["cancel_reason"] == "Entered twice"
    assert data["cancelled_by"]["username"] == "testadmin"
    assert body(confirm(client, data))["code"] == "GRN_NOT_DRAFT"
    edit = client.put(f"{GRNS}/{grn['id']}", json={"version": data["version"], "customer_id": setup["a"],
                                                    "received_date": TODAY})
    assert edit.status_code == 409 and body(edit)["code"] == "GRN_NOT_DRAFT"


def test_unknown_grn(client):
    assert client.get(f"{GRNS}/999").status_code == 404
    assert client.post(f"{GRNS}/999/confirm", json={"version": 1}).status_code == 404


# -- database integrity --------------------------------------------------------

def test_db_rejects_item_with_style_of_other_customer(client, db, setup):
    grn = make_grn(client, setup["a"], [])
    db.add(GrnItem(grn_id=grn["id"], customer_id=setup["a"], style_id=setup["sb"], received_qty=1))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    db.add(GrnItem(grn_id=grn["id"], customer_id=setup["b"], style_id=setup["sb"], received_qty=1))
    with pytest.raises(IntegrityError):  # GRN belongs to customer A
        db.commit()
    db.rollback()


@pytest.mark.parametrize("qty", [0, -1, 1_000_001])
def test_db_rejects_bad_quantity(client, db, setup, qty):
    grn = make_grn(client, setup["a"], [])
    db.add(GrnItem(grn_id=grn["id"], customer_id=setup["a"], style_id=setup["s1"], received_qty=qty))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_db_rejects_duplicate_style_line(client, db, setup):
    grn = make_grn(client, setup["a"], [(setup["s1"], 1)])
    db.add(GrnItem(grn_id=grn["id"], customer_id=setup["a"], style_id=setup["s1"], received_qty=1))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_db_requires_confirmation_fields(client, db, setup):
    grn = make_grn(client, setup["a"], [(setup["s1"], 1)])
    row = db.get(Grn, grn["id"])
    row.status = GrnStatusEnum.CONFIRMED   # without confirmed_by / confirmed_at
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_customer_and_style_cannot_be_hard_deleted_when_referenced(client, db, setup):
    from app.models.customer import Customer, GarmentStyle
    make_grn(client, setup["a"], [(setup["s1"], 1)])
    db.delete(db.get(GarmentStyle, setup["s1"]))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    db.expire_all()
    db.delete(db.get(Customer, setup["a"]))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


# -- list ----------------------------------------------------------------------

def test_list_filters(client, setup):
    g1 = make_grn(client, setup["a"], [(setup["s1"], 5)], customer_reference="PO-1")
    g2 = make_grn(client, setup["b"], [(setup["sb"], 7)])
    confirm(client, g2)
    old = make_grn(client, setup["a"], [], received_date=(date.today() - timedelta(days=40)).isoformat())

    def ids(query):
        resp = client.get(f"{GRNS}?{query}")
        assert resp.status_code == 200, body(resp)
        return [g["id"] for g in body(resp)["data"]]

    assert set(ids("")) == {g1["id"], g2["id"], old["id"]}
    assert ids(f"customer_id={setup['b']}") == [g2["id"]]
    assert ids("status=confirmed") == [g2["id"]]
    assert set(ids("status=DRAFT")) == {g1["id"], old["id"]}
    assert ids(f"date_to={(date.today() - timedelta(days=30)).isoformat()}") == [old["id"]]
    assert set(ids(f"date_from={TODAY}")) == {g1["id"], g2["id"]}
    assert ids("q=po-1") == [g1["id"]]
    assert ids(f"q={g2['grn_number'].lower()}") == [g2["id"]]
    row = next(g for g in body(client.get(GRNS))["data"] if g["id"] == g1["id"])
    assert (row["item_count"], row["total_qty"], row["customer_name"]) == (1, 5, "Fictional Apparel A")
    assert client.get(f"{GRNS}?status=bogus").status_code == 400
    assert client.get(f"{GRNS}?date_from=nope").status_code == 400


# -- audit -----------------------------------------------------------------------

def test_grn_lifecycle_is_audited(client, db, setup):
    grn = make_grn(client, setup["a"], [(setup["s1"], 5)])
    confirm(client, grn)
    rows = db.scalars(select(AuditLog).where(AuditLog.entity_name == "grns",
                                             AuditLog.entity_id == str(grn["id"])).order_by(AuditLog.id)).all()
    assert [r.action for r in rows] == [AuditActionEnum.INSERT, AuditActionEnum.STATUS_TRANSITION]
    assert rows[1].old_state["status"] == "DRAFT" and rows[1].new_state["status"] == "CONFIRMED"
    assert all(r.user_id is not None for r in rows)
    items = db.scalars(select(AuditLog).where(AuditLog.entity_name == "grn_items")).all()
    assert [r.action for r in items] == [AuditActionEnum.INSERT]
    assert items[0].new_state["received_qty"] == 5


def test_cancel_is_audited_with_reason(client, db, setup):
    grn = make_grn(client, setup["a"], [])
    cancel(client, grn, reason="Wrong customer")
    row = db.scalars(select(AuditLog).where(AuditLog.entity_name == "grns",
                                            AuditLog.action == AuditActionEnum.STATUS_TRANSITION)).one()
    assert row.new_state["status"] == "CANCELLED" and row.new_state["cancel_reason"] == "Wrong customer"


def test_failed_change_leaves_no_audit(client, db, setup):
    grn = make_grn(client, setup["a"], [(setup["s1"], 5)])
    before = len(db.scalars(select(AuditLog)).all())
    confirm(client, {"id": grn["id"], "version": 99})
    assert len(db.scalars(select(AuditLog)).all()) == before


# -- RBAC ------------------------------------------------------------------------

@pytest.mark.parametrize("roles,read,write,do_confirm", [
    (["ADMIN"], 200, 201, 200),
    (["STOREKEEPER"], 200, 201, 200),
    (["PRODUCTION_MANAGER"], 200, 403, 403),
    (["MERCHANDISER"], 403, 403, 403),
    (["FINANCE_OFFICER"], 403, 403, 403),
    (["QUALITY_INSPECTOR"], 403, 403, 403),
    (["FLOOR_OPERATOR"], 403, 403, 403),
])
def test_grn_permissions(client, client_for, setup, roles, read, write, do_confirm):
    grn = make_grn(client, setup["a"], [(setup["s1"], 1)])
    user = client_for(roles)
    assert user.get(GRNS).status_code == read
    assert user.get(f"{GRNS}/{grn['id']}").status_code == read
    payload = {"customer_id": setup["a"], "received_date": TODAY,
               "items": [{"style_id": setup["s2"], "received_qty": 1}]}
    assert user.post(GRNS, json={**payload, "paper_grn_number": next_paper()}).status_code == write
    assert user.put(f"{GRNS}/{grn['id']}", json={**payload, "version": 1}).status_code in (
        (200,) if write == 201 else (403,))
    assert confirm(user, {"id": grn["id"], "version": 2 if write == 201 else 1}).status_code == do_confirm


def test_production_manager_cannot_cancel(client, client_for, setup):
    grn = make_grn(client, setup["a"], [(setup["s1"], 1)])
    assert cancel(client_for(["PRODUCTION_MANAGER"]), grn).status_code == 403
    assert body(client.get(f"{GRNS}/{grn['id']}"))["data"]["status"] == "DRAFT"


def test_anonymous_denied(anonymous_client):
    assert anonymous_client.get(GRNS).status_code == 401
    assert anonymous_client.get(STYLES).status_code == 401
