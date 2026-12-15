"""Physical (paper) GRN book reference (Step 9.2.1).

Paper numbers are required for new GRNs and before confirmation, globally
unique (across customers, years and statuses, cancelled included),
case-insensitive, trimmed, with leading zeros and punctuation preserved,
and changeable only while the GRN is a draft.
"""
import pytest
from sqlalchemy import select

from app.models.grn import Grn
from app.models.user import AuditActionEnum, AuditLog
from app.services.grn_service import normalize_paper_grn_number
from app.services.errors import ServiceError
from grn_helpers import GRNS, TODAY, body, make_customer, make_grn, make_style


@pytest.fixture
def setup(client, db):
    a = make_customer(db, "CUST-A", "Fictional Apparel A")
    b = make_customer(db, "CUST-B", "Fictional Apparel B")
    s1 = make_style(client, a.id, "A-1")
    s2 = make_style(client, a.id, "A-2")
    sb = make_style(client, b.id, "B-1")
    return {"a": a.id, "b": b.id, "s1": s1["id"], "s2": s2["id"], "sb": sb["id"]}


def post(client, customer_id, style_id, paper, **extra):
    payload = {"customer_id": customer_id, "received_date": TODAY,
               "items": [{"style_id": style_id, "received_qty": 10}], **extra}
    if paper is not ...:
        payload["paper_grn_number"] = paper
    return client.post(GRNS, json=payload)


def put(client, grn, **changes):
    payload = {"version": grn["version"], "customer_id": grn["customer_id"], "received_date": grn["received_date"],
               "items": [{"id": i["id"], "style_id": i["style_id"], "received_qty": i["received_qty"]}
                         for i in grn["items"]], **changes}
    return client.put(f"{GRNS}/{grn['id']}", json=payload)


def make_legacy(db, grn_id):
    """Simulate a GRN recorded before paper numbers existed (migration 0005 leaves NULL)."""
    row = db.get(Grn, grn_id)
    row.paper_grn_number = None
    db.commit()


# -- normalisation -----------------------------------------------------------

@pytest.mark.parametrize("raw,stored", [
    ("000123", "000123"),
    ("  000123  ", "000123"),
    ("leo-0042", "LEO-0042"),
    ("A/2026/7", "A/2026/7"),
    ("bk 12   no.0007", "BK 12 NO.0007"),
    ("#00099", "#00099"),
    (12345, "12345"),
])
def test_normalisation(raw, stored):
    assert normalize_paper_grn_number(raw) == stored


@pytest.mark.parametrize("raw", [None, "", "   ", "\t", True, "X" * 51, "12$34", "12,34", "---", "abé", []])
def test_invalid_values(raw):
    with pytest.raises(ServiceError) as err:
        normalize_paper_grn_number(raw)
    assert "paper_grn_number" in err.value.errors


# -- create --------------------------------------------------------------------

def test_create_with_paper_number_keeps_leading_zeros(client, setup):
    resp = post(client, setup["a"], setup["s1"], " 000123 ")
    assert resp.status_code == 201
    grn = body(resp)["data"]
    assert grn["paper_grn_number"] == "000123"
    assert grn["grn_number"].startswith("GRN-")      # system number unchanged
    listed = body(client.get(GRNS))["data"][0]
    assert listed["paper_grn_number"] == "000123"


@pytest.mark.parametrize("paper", [..., None, "", "    ", "X" * 51, "12$"])
def test_create_requires_valid_paper_number(client, setup, paper):
    resp = post(client, setup["a"], setup["s1"], paper)
    assert resp.status_code == 400
    assert "paper_grn_number" in body(resp)["errors"]
    assert body(client.get(GRNS))["data"] == []


def test_duplicate_same_customer(client, setup):
    first = body(post(client, setup["a"], setup["s1"], "000500"))["data"]
    resp = post(client, setup["a"], setup["s2"], "000500")
    assert resp.status_code == 409
    assert body(resp)["code"] == "DUPLICATE_PAPER_GRN"
    assert first["grn_number"] in body(resp)["message"]


def test_duplicate_across_customers_and_case(client, setup):
    assert post(client, setup["a"], setup["s1"], "bk-000501").status_code == 201
    for paper in ("BK-000501", " bk-000501 ", "Bk-000501"):
        resp = post(client, setup["b"], setup["sb"], paper)
        assert resp.status_code == 409 and body(resp)["code"] == "DUPLICATE_PAPER_GRN", paper


def test_leading_zeros_and_punctuation_are_significant(client, setup):
    for paper in ("123", "0123", "00123", "1-23", "12.3"):
        assert post(client, setup["a"], setup["s1"], paper).status_code == 201, paper


def test_failed_duplicate_does_not_consume_a_system_number(client, setup):
    first = body(post(client, setup["a"], setup["s1"], "000600"))["data"]
    assert post(client, setup["a"], setup["s1"], "000600").status_code == 409
    second = body(post(client, setup["a"], setup["s1"], "000601"))["data"]
    assert int(second["grn_number"][-6:]) == int(first["grn_number"][-6:]) + 1


# -- edit / lifecycle ------------------------------------------------------------

def test_draft_paper_number_can_be_corrected(client, setup, db):
    grn = make_grn(client, setup["a"], [(setup["s1"], 5)], paper_grn_number="000700")
    resp = put(client, grn, paper_grn_number="000701")
    assert resp.status_code == 200, body(resp)
    data = body(resp)["data"]
    assert data["paper_grn_number"] == "000701" and data["version"] == 2
    # The released number is free again (it was never confirmed or cancelled).
    assert post(client, setup["a"], setup["s1"], "000700").status_code == 201
    # Audit records old and new paper number.
    row = db.scalars(select(AuditLog).where(AuditLog.entity_name == "grns", AuditLog.entity_id == str(grn["id"]),
                                            AuditLog.action == AuditActionEnum.UPDATE)).all()[-1]
    assert row.old_state["paper_grn_number"] == "000700" and row.new_state["paper_grn_number"] == "000701"


def test_correction_to_a_used_number_is_refused(client, setup):
    make_grn(client, setup["b"], [(setup["sb"], 5)], paper_grn_number="000710")
    grn = make_grn(client, setup["a"], [(setup["s1"], 5)], paper_grn_number="000711")
    resp = put(client, grn, paper_grn_number="000710")
    assert resp.status_code == 409 and body(resp)["code"] == "DUPLICATE_PAPER_GRN"
    assert body(client.get(f"{GRNS}/{grn['id']}"))["data"]["paper_grn_number"] == "000711"


def test_resaving_own_number_and_omitting_it_are_fine(client, setup):
    grn = make_grn(client, setup["a"], [(setup["s1"], 5)], paper_grn_number="000720")
    resp = put(client, grn, paper_grn_number="000720", remarks="same number")
    assert resp.status_code == 200
    resp = put(client, body(resp)["data"], remarks="older client without the field")
    assert resp.status_code == 200 and body(resp)["data"]["paper_grn_number"] == "000720"


@pytest.mark.parametrize("bad", [None, "", "   ", "X" * 51])
def test_draft_paper_number_cannot_be_blanked(client, setup, bad):
    grn = make_grn(client, setup["a"], [(setup["s1"], 5)], paper_grn_number="000730")
    resp = put(client, grn, paper_grn_number=bad)
    assert resp.status_code == 400 and "paper_grn_number" in body(resp)["errors"]


def test_no_change_after_confirmation(client, setup):
    grn = make_grn(client, setup["a"], [(setup["s1"], 5)], paper_grn_number="000740")
    confirmed = body(client.post(f"{GRNS}/{grn['id']}/confirm", json={"version": 1}))["data"]
    assert confirmed["status"] == "CONFIRMED" and confirmed["paper_grn_number"] == "000740"
    resp = put(client, confirmed, paper_grn_number="000741")
    assert resp.status_code == 409 and body(resp)["code"] == "GRN_ALREADY_CONFIRMED"
    assert body(client.get(f"{GRNS}/{grn['id']}"))["data"]["paper_grn_number"] == "000740"


def test_cancelled_reference_is_kept_and_cannot_be_reused(client, setup):
    grn = make_grn(client, setup["a"], [(setup["s1"], 5)], paper_grn_number="000750")
    cancelled = body(client.post(f"{GRNS}/{grn['id']}/cancel", json={"version": 1}))["data"]
    assert cancelled["status"] == "CANCELLED" and cancelled["paper_grn_number"] == "000750"
    resp = post(client, setup["b"], setup["sb"], "000750")
    assert resp.status_code == 409 and "cancelled" in body(resp)["message"]
    other = make_grn(client, setup["a"], [(setup["s1"], 5)], paper_grn_number="000751")
    assert put(client, other, paper_grn_number="000750").status_code == 409
    assert put(client, cancelled, paper_grn_number="000752").status_code == 409   # GRN_NOT_DRAFT


# -- legacy GRNs (recorded before 0005) ------------------------------------------

def test_legacy_draft_needs_paper_number_before_confirmation(client, setup, db):
    grn = make_grn(client, setup["a"], [(setup["s1"], 5)])
    make_legacy(db, grn["id"])
    resp = client.post(f"{GRNS}/{grn['id']}/confirm", json={"version": 1})
    assert resp.status_code == 400 and body(resp)["code"] == "PAPER_GRN_REQUIRED"
    assert body(client.get(f"{GRNS}/{grn['id']}"))["data"]["status"] == "DRAFT"

    # Other edits work without supplying it; supplying it then allows confirmation.
    legacy = body(client.get(f"{GRNS}/{grn['id']}"))["data"]
    assert legacy["paper_grn_number"] is None
    legacy = body(put(client, legacy, remarks="still legacy"))["data"]
    legacy = body(put(client, legacy, paper_grn_number="000800"))["data"]
    resp = client.post(f"{GRNS}/{grn['id']}/confirm", json={"version": legacy["version"]})
    assert resp.status_code == 200 and body(resp)["data"]["paper_grn_number"] == "000800"


def test_legacy_confirmed_grn_stays_accessible(client, client_for, setup, db):
    grn = make_grn(client, setup["a"], [(setup["s1"], 5)])
    confirmed = body(client.post(f"{GRNS}/{grn['id']}/confirm", json={"version": 1}))["data"]
    make_legacy(db, grn["id"])
    for user in (client, client_for(["PRODUCTION_MANAGER"]), client_for(["STOREKEEPER"])):
        detail = body(user.get(f"{GRNS}/{grn['id']}"))["data"]
        assert detail["paper_grn_number"] is None and detail["status"] == "CONFIRMED"
        assert detail["items"] == confirmed["items"]
        assert grn["id"] in [g["id"] for g in body(user.get(GRNS))["data"]]
    # Still locked: no way to add a paper number after confirmation.
    resp = put(client, body(client.get(f"{GRNS}/{grn['id']}"))["data"], paper_grn_number="000900")
    assert resp.status_code == 409


# -- search ------------------------------------------------------------------------

def test_search_by_paper_or_system_number(client, setup, db):
    g1 = make_grn(client, setup["a"], [(setup["s1"], 1)], paper_grn_number="LEO-004512")
    g2 = make_grn(client, setup["b"], [(setup["sb"], 1)], paper_grn_number="004513")
    legacy = make_grn(client, setup["a"], [(setup["s2"], 1)])
    make_legacy(db, legacy["id"])

    def ids(q):
        return {g["id"] for g in body(client.get(f"{GRNS}?q={q}"))["data"]}

    assert ids("leo-004512") == {g1["id"]}
    assert ids("00451") == {g1["id"], g2["id"]}
    assert ids(g2["grn_number"]) == {g2["id"]}
    assert ids(legacy["grn_number"].lower()) == {legacy["id"]}


# -- audit ---------------------------------------------------------------------------

def test_paper_number_in_insert_audit(client, setup, db):
    grn = make_grn(client, setup["a"], [(setup["s1"], 1)], paper_grn_number="000950")
    row = db.scalars(select(AuditLog).where(AuditLog.entity_name == "grns", AuditLog.entity_id == str(grn["id"]),
                                            AuditLog.action == AuditActionEnum.INSERT)).one()
    assert row.new_state["paper_grn_number"] == "000950"


# -- authorization (unchanged) ---------------------------------------------------------

@pytest.mark.parametrize("roles,status", [
    (["STOREKEEPER"], 200), (["ADMIN"], 200), (["PRODUCTION_MANAGER"], 403), (["MERCHANDISER"], 403),
])
def test_paper_correction_permissions(client, client_for, setup, roles, status):
    grn = make_grn(client, setup["a"], [(setup["s1"], 1)], paper_grn_number="000960")
    assert put(client_for(roles), grn, paper_grn_number="000961").status_code == status
