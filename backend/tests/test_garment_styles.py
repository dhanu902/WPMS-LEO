"""Garment style master (Step 9.2): normalisation, reuse, scoping, lifecycle, RBAC."""
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models.customer import GarmentStyle, normalize_style_code
from app.models.user import AuditActionEnum, AuditLog
from grn_helpers import STYLES, body, make_customer, make_grn, make_style


# -- normalisation policy ----------------------------------------------------

@pytest.mark.parametrize("raw,key", [
    ("abc-001", "ABC-001"),
    ("  ABC-001  ", "ABC-001"),
    ("Abc-001", "ABC-001"),
    ("abc   001", "ABC 001"),
    ("abc\t001", "ABC 001"),
    ("00123", "00123"),          # leading zeros kept
    ("A/B.C-1", "A/B.C-1"),      # punctuation kept
])
def test_normalize_style_code(raw, key):
    assert normalize_style_code(raw) == key


def test_punctuation_and_leading_zeros_are_significant():
    keys = {normalize_style_code(c) for c in ("ABC001", "ABC-001", "ABC-01", "ABC 001", "0ABC-001")}
    assert len(keys) == 5


# -- create / reuse ----------------------------------------------------------

def test_style_stored_as_entered_not_generated(client, db):
    c = make_customer(db)
    resp = client.post(STYLES, json={"customer_id": c.id, "style_code": "  dnm-Slim 501 ",
                                     "style_name": "Slim jeans"})
    assert resp.status_code == 201
    data = body(resp)["data"]
    assert data["style_code"] == "dnm-Slim 501"   # outer spaces trimmed only; case kept
    assert data["style_name"] == "Slim jeans"
    assert data["is_active"] is True
    assert data["customer_code"] == "CUST-A"
    assert body(resp)["meta"]["reused"] is False


@pytest.mark.parametrize("variant", ["ABC-001", "abc-001", " Abc-001 ", "abc-001  "])
def test_reentering_existing_style_reuses_it(client, db, variant):
    c = make_customer(db)
    first = make_style(client, c.id, "abc-001")
    resp = client.post(STYLES, json={"customer_id": c.id, "style_code": variant})
    assert resp.status_code == 200
    assert body(resp)["meta"]["reused"] is True
    assert body(resp)["data"]["id"] == first["id"]
    assert body(resp)["data"]["style_code"] == "abc-001"   # original number untouched
    assert len(db.scalars(select(GarmentStyle)).all()) == 1


def test_different_punctuation_creates_distinct_styles(client, db):
    c = make_customer(db)
    ids = {make_style(client, c.id, code)["id"] for code in ("ABC-001", "ABC001", "ABC-01")}
    assert len(ids) == 3


def test_same_style_number_for_different_customers(client, db):
    a = make_customer(db, "CUST-A")
    b = make_customer(db, "CUST-B", "Fictional Apparel B")
    sa = make_style(client, a.id, "DNM-501")
    sb = make_style(client, b.id, "DNM-501")
    assert sa["id"] != sb["id"]
    listed = body(client.get(f"{STYLES}?customer_id={b.id}"))["data"]
    assert [s["id"] for s in listed] == [sb["id"]]


def test_reusing_inactive_style_requires_reactivation(client, db):
    c = make_customer(db)
    s = make_style(client, c.id, "OLD-1")
    assert client.patch(f"{STYLES}/{s['id']}/status", json={"is_active": False}).status_code == 200
    resp = client.post(STYLES, json={"customer_id": c.id, "style_code": "old-1"})
    assert resp.status_code == 409 and body(resp)["code"] == "STYLE_INACTIVE"
    assert body(resp)["errors"]["style_id"] == s["id"]


def test_database_enforces_normalised_uniqueness(db):
    c = make_customer(db)
    db.add(GarmentStyle(customer_id=c.id, style_code="X-1", style_code_key="X-1"))
    db.commit()
    db.add(GarmentStyle(customer_id=c.id, style_code="x-1", style_code_key="X-1"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


@pytest.mark.parametrize("payload,field", [
    ({"style_code": ""}, "style_code"),
    ({"style_code": "   "}, "style_code"),
    ({"style_code": "A" * 61}, "style_code"),
    ({"style_code": "BAD\x00CODE"}, "style_code"),
    ({"style_code": "OK", "standard_unit_weight_kg": "abc"}, "standard_unit_weight_kg"),
    ({"style_code": "OK", "standard_unit_weight_kg": "-1"}, "standard_unit_weight_kg"),
    ({"style_code": "OK", "style_name": "N" * 151}, "style_name"),
])
def test_style_validation(client, db, payload, field):
    c = make_customer(db)
    resp = client.post(STYLES, json={"customer_id": c.id, **payload})
    assert resp.status_code == 400
    assert field in (body(resp)["errors"] or {})


def test_unknown_or_inactive_customer(client, db):
    assert client.post(STYLES, json={"customer_id": 999, "style_code": "X"}).status_code == 404
    c = make_customer(db, active=False)
    resp = client.post(STYLES, json={"customer_id": c.id, "style_code": "X"})
    assert resp.status_code == 409 and body(resp)["code"] == "CUSTOMER_INACTIVE"


# -- update / lifecycle ------------------------------------------------------

def test_update_style_details_and_number_when_unused(client, db):
    c = make_customer(db)
    s = make_style(client, c.id, "TMP-1")
    resp = client.put(f"{STYLES}/{s['id']}", json={"style_code": "TMP-2", "style_name": "Chino",
                                                   "garment_type": "Trousers"})
    assert resp.status_code == 200
    data = body(resp)["data"]
    assert (data["style_code"], data["style_name"], data["garment_type"]) == ("TMP-2", "Chino", "Trousers")
    assert data["in_use"] is False


def test_style_number_locked_once_used_on_a_grn(client, db):
    c = make_customer(db)
    s = make_style(client, c.id, "USED-1")
    make_grn(client, c.id, [(s["id"], 10)])
    resp = client.put(f"{STYLES}/{s['id']}", json={"style_code": "USED-2"})
    assert resp.status_code == 409 and body(resp)["code"] == "STYLE_IN_USE"
    # Other details remain editable.
    assert client.put(f"{STYLES}/{s['id']}", json={"style_name": "Renamed"}).status_code == 200
    assert body(client.get(f"{STYLES}/{s['id']}"))["data"]["in_use"] is True


def test_style_number_change_cannot_duplicate(client, db):
    c = make_customer(db)
    make_style(client, c.id, "A-1")
    b = make_style(client, c.id, "B-1")
    resp = client.put(f"{STYLES}/{b['id']}", json={"style_code": "a-1"})
    assert resp.status_code == 409 and body(resp)["code"] == "DUPLICATE_STYLE"


def test_style_customer_is_immutable(client, db):
    a = make_customer(db, "CUST-A")
    b = make_customer(db, "CUST-B", "Other")
    s = make_style(client, a.id, "X-1")
    resp = client.put(f"{STYLES}/{s['id']}", json={"customer_id": b.id})
    assert resp.status_code == 400
    assert body(client.get(f"{STYLES}/{s['id']}"))["data"]["customer_id"] == a.id


def test_deactivate_and_reactivate(client, db):
    c = make_customer(db)
    s = make_style(client, c.id, "LIFE-1")
    resp = client.patch(f"{STYLES}/{s['id']}/status", json={"is_active": False})
    assert resp.status_code == 200 and body(resp)["data"]["is_active"] is False
    assert [x["id"] for x in body(client.get(f"{STYLES}?status=inactive"))["data"]] == [s["id"]]
    assert body(client.get(f"{STYLES}?status=active"))["data"] == []
    resp = client.patch(f"{STYLES}/{s['id']}/status", json={"is_active": True})
    assert body(resp)["data"]["is_active"] is True
    assert client.patch(f"{STYLES}/{s['id']}/status", json={"is_active": "no"}).status_code == 400


def test_styles_cannot_be_deleted(client, db):
    c = make_customer(db)
    s = make_style(client, c.id, "KEEP-1")
    assert client.delete(f"{STYLES}/{s['id']}").status_code == 405
    assert db.get(GarmentStyle, s["id"]) is not None


def test_search_and_paging(client, db):
    c = make_customer(db)
    for i in range(5):
        make_style(client, c.id, f"SRCH-{i}")
    make_style(client, c.id, "OTHER")
    resp = client.get(f"{STYLES}?q=srch&page_size=2&page=2")
    assert resp.status_code == 200
    assert body(resp)["meta"] == {"total": 5, "page": 2, "page_size": 2}
    assert len(body(resp)["data"]) == 2
    assert client.get(f"{STYLES}?page=0").status_code == 400


def test_style_changes_are_audited(client, db):
    c = make_customer(db)
    s = make_style(client, c.id, "AUD-1")
    client.patch(f"{STYLES}/{s['id']}/status", json={"is_active": False})
    rows = db.scalars(select(AuditLog).where(AuditLog.entity_name == "garment_styles",
                                             AuditLog.entity_id == str(s["id"]))).all()
    actions = [r.action for r in rows]
    assert actions == [AuditActionEnum.INSERT, AuditActionEnum.STATUS_TRANSITION]
    assert rows[0].user_id is not None


def test_legacy_customer_style_route_uses_same_rules(client, db):
    c = make_customer(db)
    resp = client.post(f"/api/v1/customers/{c.id}/styles", json={"style_code": "leg-1"})
    assert resp.status_code == 201 and body(resp)["data"]["style_code"] == "leg-1"
    again = client.post(f"/api/v1/customers/{c.id}/styles", json={"style_code": "LEG-1"})
    assert again.status_code == 200 and body(again)["meta"]["reused"] is True


# -- RBAC --------------------------------------------------------------------

@pytest.mark.parametrize("roles,read,write", [
    (["ADMIN"], 200, 201),
    (["STOREKEEPER"], 200, 201),
    (["PRODUCTION_MANAGER"], 200, 403),
    (["MERCHANDISER"], 200, 403),
    (["FINANCE_OFFICER"], 403, 403),
    (["FLOOR_OPERATOR"], 403, 403),
])
def test_style_permissions(client_for, db, roles, read, write):
    c = make_customer(db)
    user = client_for(roles)
    assert user.get(STYLES).status_code == read
    assert user.post(STYLES, json={"customer_id": c.id, "style_code": "R-1"}).status_code == write


def test_read_only_roles_cannot_change_status_or_edit(client, client_for, db):
    c = make_customer(db)
    s = make_style(client, c.id, "RO-1")
    pm = client_for(["PRODUCTION_MANAGER"])
    assert pm.put(f"{STYLES}/{s['id']}", json={"style_name": "x"}).status_code == 403
    assert pm.patch(f"{STYLES}/{s['id']}/status", json={"is_active": False}).status_code == 403


@pytest.mark.parametrize("roles,status", [
    (["STOREKEEPER"], 200), (["PRODUCTION_MANAGER"], 200), (["MERCHANDISER"], 200),
    (["FINANCE_OFFICER"], 200),
    # Floor operators may read production lots (Step 9.3.1), whose filters need
    # this minimal lookup; they still have no access to customer details.
    (["FLOOR_OPERATOR"], 200),
])
def test_customer_lookup_permissions_and_minimal_fields(client_for, db, roles, status):
    make_customer(db)
    resp = client_for(roles).get("/api/v1/lookups/customers")
    assert resp.status_code == status
    if status == 200:
        assert set(body(resp)["data"][0]) == {"id", "code", "company_name", "is_active"}
