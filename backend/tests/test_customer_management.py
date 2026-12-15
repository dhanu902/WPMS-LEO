"""Customer editing and activation (fix for the edit-form data-loss bug).

* PUT /customers/<id> is a partial update: absent fields never change.
* Code and status are not changed by ordinary edits.
* PATCH /customers/<id>/status is the only way to (de)activate.
* Inactive customers keep their history but get no new styles or GRNs.
"""
import pytest
from sqlalchemy import select

from app.models.customer import Customer
from app.models.grn import Grn
from app.models.user import AuditActionEnum, AuditLog
from grn_helpers import GRNS, STYLES, TODAY, body, make_grn, make_style, next_paper

BASE = "/api/v1/customers"
FULL = {
    "code": "TEST-CUST-001", "company_name": "Fictional Test Co", "contact_person": "Ann Example",
    "email": "ann@example.test", "phone": "+94 11 000 0000", "billing_address": "9 Test Lane\nColombo",
    "tax_number": "VAT-1", "payment_terms_days": 45, "credit_limit": "5000.00",
}
DETAIL_FIELDS = ["code", "company_name", "contact_person", "email", "phone", "billing_address",
                 "tax_number", "payment_terms_days", "credit_limit", "is_active"]


def create(client, **overrides):
    resp = client.post(BASE, json={**FULL, **overrides})
    assert resp.status_code == 201, body(resp)
    return body(resp)["data"]


def snapshot(client, cid):
    data = body(client.get(f"{BASE}/{cid}"))["data"]
    return {k: data[k] for k in DETAIL_FIELDS}


def status(client, cid, value):
    return client.patch(f"{BASE}/{cid}/status", json={"is_active": value})


def customer_audit(db, cid):
    return db.scalars(select(AuditLog).where(AuditLog.entity_name == "customers",
                                             AuditLog.entity_id == str(cid)).order_by(AuditLog.id)).all()


# -- partial update ----------------------------------------------------------

@pytest.mark.parametrize("field,value", [
    ("company_name", "Fictional Test Co (Pvt) Ltd"),
    ("contact_person", "Ben Example"),
    ("email", "ben@example.test"),
    ("phone", "+94 77 111 1111"),
    ("billing_address", "10 Other Road\nKandy"),
    ("tax_number", "VAT-2"),
    ("payment_terms_days", 60),
    ("credit_limit", "7500.50"),
])
def test_editing_one_field_leaves_all_others_unchanged(client, field, value):
    c = create(client)
    before = snapshot(client, c["id"])
    resp = client.put(f"{BASE}/{c['id']}", json={field: value})
    assert resp.status_code == 200, body(resp)
    after = snapshot(client, c["id"])
    expected = dict(before, **{field: value})
    assert after == expected


def test_empty_update_changes_nothing_and_writes_no_audit(client, db):
    c = create(client)
    before = snapshot(client, c["id"])
    n = len(customer_audit(db, c["id"]))
    assert client.put(f"{BASE}/{c['id']}", json={}).status_code == 200
    assert client.put(f"{BASE}/{c['id']}", json={"company_name": FULL["company_name"]}).status_code == 200
    assert snapshot(client, c["id"]) == before
    assert len(customer_audit(db, c["id"])) == n


@pytest.mark.parametrize("field", ["contact_person", "email", "phone", "tax_number"])
@pytest.mark.parametrize("cleared", [None, "", "   "])
def test_optional_fields_can_be_cleared(client, field, cleared):
    c = create(client)
    assert client.put(f"{BASE}/{c['id']}", json={field: cleared}).status_code == 200
    assert snapshot(client, c["id"])[field] is None


@pytest.mark.parametrize("payload,field", [
    ({"company_name": ""}, "company_name"),
    ({"company_name": None}, "company_name"),
    ({"billing_address": "   "}, "billing_address"),
    ({"company_name": "X" * 151}, "company_name"),
    ({"contact_person": "X" * 101}, "contact_person"),
    ({"email": "x" * 115 + "@ex.io"}, "email"),
    ({"email": "not-an-email"}, "email"),
    ({"phone": "1" * 31}, "phone"),
    ({"tax_number": "T" * 51}, "tax_number"),
    ({"billing_address": "A" * 1001}, "billing_address"),
    ({"payment_terms_days": -1}, "payment_terms_days"),
    ({"payment_terms_days": 3651}, "payment_terms_days"),
    ({"payment_terms_days": 1.5}, "payment_terms_days"),
    ({"payment_terms_days": "abc"}, "payment_terms_days"),
    ({"payment_terms_days": True}, "payment_terms_days"),
    ({"credit_limit": "-0.01"}, "credit_limit"),
    ({"credit_limit": "1.005"}, "credit_limit"),
    ({"credit_limit": "1e20"}, "credit_limit"),
    ({"credit_limit": "NaN"}, "credit_limit"),
    ({"credit_limit": None}, "credit_limit"),
    ({"contact_person": 123}, "contact_person"),
    ({"company_name": "Bad\x00Name"}, "company_name"),
])
def test_update_validation_rejects_and_changes_nothing(client, db, payload, field):
    c = create(client)
    before = snapshot(client, c["id"])
    resp = client.put(f"{BASE}/{c['id']}", json=payload)
    assert resp.status_code == 400, payload
    assert field in body(resp)["errors"]
    assert snapshot(client, c["id"]) == before


@pytest.mark.parametrize("payload", [
    {"code": "", "company_name": "", "billing_address": ""},                  # missing required
    {**FULL, "code": "C" * 21},
    {**FULL, "code": "BAD\tCODE"},
    {**FULL, "credit_limit": "-5"},
    {**FULL, "payment_terms_days": -3},
    {**FULL, "is_active": "false"},
])
def test_create_validation(client, payload):
    assert client.post(BASE, json=payload).status_code == 400


def test_create_defaults_and_duplicate_code(client):
    c = client.post(BASE, json={"code": "min-1", "company_name": "Minimal", "billing_address": "Addr"})
    data = body(c)["data"]
    assert (data["code"], data["payment_terms_days"], data["credit_limit"], data["is_active"]) == (
        "MIN-1", 30, "0.00", True)
    dup = client.post(BASE, json={"code": " Min-1 ", "company_name": "Other", "billing_address": "Addr"})
    assert dup.status_code == 409 and body(dup)["code"] == "DUPLICATE_CUSTOMER"


def test_code_is_immutable(client):
    c = create(client)
    resp = client.put(f"{BASE}/{c['id']}", json={"code": "NEW-CODE"})
    assert resp.status_code == 400 and "code" in body(resp)["errors"]
    # Sending the unchanged code (older clients) is tolerated.
    assert client.put(f"{BASE}/{c['id']}", json={"code": "test-cust-001", "phone": "123"}).status_code == 200
    assert snapshot(client, c["id"])["code"] == "TEST-CUST-001"


def test_ordinary_edit_cannot_change_status(client):
    c = create(client)
    resp = client.put(f"{BASE}/{c['id']}", json={"is_active": False, "phone": "999"})
    assert resp.status_code == 400 and body(resp)["code"] == "USE_STATUS_ENDPOINT"
    assert snapshot(client, c["id"])["is_active"] is True and snapshot(client, c["id"])["phone"] == FULL["phone"]
    # Unchanged status in the payload (older clients) is tolerated.
    assert client.put(f"{BASE}/{c['id']}", json={"is_active": True, "phone": "999"}).status_code == 200


def test_reproduced_bug_payload_no_longer_wipes_data(client):
    """The old form sent every field from stale defaults. The new form sends
    only changes; and the backend refuses the stale payload's blank code /
    status flip instead of silently wiping the contact details."""
    c = create(client)
    status(client, c["id"], False)
    stale = {"code": "", "company_name": "Edited", "contact_person": "", "email": "", "phone": "",
             "billing_address": "9 Test Lane", "tax_number": "", "payment_terms_days": 30,
             "credit_limit": "0.00", "is_active": True}
    resp = client.put(f"{BASE}/{c['id']}", json=stale)
    assert resp.status_code == 400 and body(resp)["code"] == "USE_STATUS_ENDPOINT"
    after = snapshot(client, c["id"])
    assert after["contact_person"] == "Ann Example" and after["is_active"] is False


# -- not found -----------------------------------------------------------------

@pytest.mark.parametrize("method,url,payload", [
    ("get", f"{BASE}/999", None),
    ("put", f"{BASE}/999", {"phone": "1"}),
    ("patch", f"{BASE}/999/status", {"is_active": False}),
    ("delete", f"{BASE}/999", None),
])
def test_nonexistent_customer_404(client, method, url, payload):
    kwargs = {"json": payload} if payload is not None else {}
    assert getattr(client, method)(url, **kwargs).status_code == 404


# -- status ----------------------------------------------------------------------

@pytest.mark.parametrize("value", ["false", "true", 0, 1, None, "", []])
def test_status_requires_strict_boolean(client, value):
    c = create(client)
    resp = status(client, c["id"], value)
    assert resp.status_code == 400 and "is_active" in body(resp)["errors"]
    assert client.patch(f"{BASE}/{c['id']}/status", json={}).status_code == 400
    assert snapshot(client, c["id"])["is_active"] is True


def test_deactivate_and_reactivate_keep_details_and_are_audited(client, db):
    c = create(client)
    before = snapshot(client, c["id"])
    resp = status(client, c["id"], False)
    assert resp.status_code == 200 and body(resp)["data"]["is_active"] is False
    assert body(resp)["message"] == "Customer deactivated"
    assert snapshot(client, c["id"]) == dict(before, is_active=False)
    assert status(client, c["id"], False).status_code == 200      # idempotent, no extra audit row
    resp = status(client, c["id"], True)
    assert body(resp)["data"]["is_active"] is True
    assert snapshot(client, c["id"]) == before

    rows = [r for r in customer_audit(db, c["id"]) if r.action == AuditActionEnum.STATUS_TRANSITION]
    assert [(r.old_state["is_active"], r.new_state["is_active"]) for r in rows] == [(True, False), (False, True)]
    assert all(r.user_id is not None for r in rows)


def test_field_edits_are_audited_with_old_values(client, db):
    c = create(client)
    client.put(f"{BASE}/{c['id']}", json={"phone": "+94 77 222 2222"})
    row = [r for r in customer_audit(db, c["id"]) if r.action == AuditActionEnum.UPDATE][-1]
    assert row.old_state == {"phone": FULL["phone"]} and row.new_state == {"phone": "+94 77 222 2222"}


def test_legacy_delete_is_soft_deactivation(client, db):
    c = create(client)
    assert client.delete(f"{BASE}/{c['id']}").status_code == 200
    assert snapshot(client, c["id"])["is_active"] is False
    assert db.get(Customer, c["id"]) is not None


@pytest.mark.parametrize("roles,expected", [
    (["ADMIN"], 200), (["MERCHANDISER"], 200),
    (["PRODUCTION_MANAGER"], 403), (["FINANCE_OFFICER"], 403), (["STOREKEEPER"], 403),
    (["FLOOR_OPERATOR"], 403),
])
def test_status_and_edit_permissions(client, client_for, roles, expected):
    c = create(client)
    user = client_for(roles)
    assert user.patch(f"{BASE}/{c['id']}/status", json={"is_active": False}).status_code == expected
    assert user.put(f"{BASE}/{c['id']}", json={"phone": "1"}).status_code == expected


def test_status_requires_csrf_and_login(app, client, anonymous_client):
    c = create(client)
    assert anonymous_client.patch(f"{BASE}/{c['id']}/status", json={"is_active": False}).status_code == 401
    no_csrf = app.test_client()
    from conftest import api_login
    api_login(no_csrf, "testadmin")
    no_csrf.environ_base.pop("HTTP_X_CSRFTOKEN", None)
    resp = no_csrf.patch(f"{BASE}/{c['id']}/status", json={"is_active": False})
    assert resp.status_code == 400 and body(resp)["code"] == "CSRF_FAILED"
    assert snapshot(client, c["id"])["is_active"] is True


# -- history of inactive customers -----------------------------------------------

def test_inactive_customer_history_stays_accessible_and_new_work_is_blocked(client, client_for, db):
    c = create(client)
    style = make_style(client, c["id"], "HIST-1")
    grn = make_grn(client, c["id"], [(style["id"], 25)])
    confirmed = body(client.post(f"{GRNS}/{grn['id']}/confirm", json={"version": 1}))["data"]
    draft = make_grn(client, c["id"], [(style["id"], 5)])

    assert status(client, c["id"], False).status_code == 200

    # History: GRN detail unchanged, lists still include it, style still listed.
    after = body(client.get(f"{GRNS}/{grn['id']}"))["data"]
    for key in ("grn_number", "status", "version", "items", "confirmed_at", "total_qty"):
        assert after[key] == confirmed[key]
    assert after["customer_is_active"] is False
    assert grn["id"] in [g["id"] for g in body(client.get(f"{GRNS}?customer_id={c['id']}"))["data"]]
    assert [s["id"] for s in body(client.get(f"{STYLES}?customer_id={c['id']}"))["data"]] == [style["id"]]
    pm = client_for(["PRODUCTION_MANAGER"])
    assert pm.get(f"{GRNS}/{grn['id']}").status_code == 200
    lookup = body(client.get("/api/v1/lookups/customers"))["data"]
    assert any(x["id"] == c["id"] and x["is_active"] is False for x in lookup)
    assert all(x["id"] != c["id"] for x in body(client.get("/api/v1/lookups/customers?active_only=true"))["data"])

    # New work is refused by the backend.
    new_style = client.post(STYLES, json={"customer_id": c["id"], "style_code": "HIST-2"})
    assert new_style.status_code == 409 and body(new_style)["code"] == "CUSTOMER_INACTIVE"
    new_grn = client.post(GRNS, json={"paper_grn_number": next_paper(), "customer_id": c["id"], "received_date": TODAY,
                                      "items": [{"style_id": style["id"], "received_qty": 1}]})
    assert new_grn.status_code == 409 and body(new_grn)["code"] == "CUSTOMER_INACTIVE"
    resp = client.post(f"{GRNS}/{draft['id']}/confirm", json={"version": 1})
    assert resp.status_code == 409 and body(resp)["code"] == "CUSTOMER_INACTIVE"

    # Database row of the confirmed GRN untouched.
    row = db.get(Grn, grn["id"])
    assert row.status.value == "CONFIRMED" and row.customer_id == c["id"]

    # Reactivation restores normal work.
    status(client, c["id"], True)
    assert client.post(STYLES, json={"customer_id": c["id"], "style_code": "HIST-2"}).status_code == 201
