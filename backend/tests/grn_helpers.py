"""Shared helpers for the garment style and GRN tests (fictional data only)."""
import itertools
from datetime import date
from types import SimpleNamespace

from app.models.customer import Customer

STYLES = "/api/v1/garment-styles"
GRNS = "/api/v1/grns"
TODAY = date.today().isoformat()


def make_customer(db, code="CUST-A", name="Fictional Apparel A", active=True):
    customer = Customer(code=code, company_name=name, billing_address="1 Test Road", is_active=active)
    db.add(customer)
    db.commit()
    # Plain values: the ORM object is detached once a request ends.
    return SimpleNamespace(id=customer.id, code=customer.code)


def make_style(client, customer_id, code, **extra):
    resp = client.post(STYLES, json={"customer_id": customer_id, "style_code": code, **extra})
    assert resp.status_code in (200, 201), resp.get_json()
    return resp.get_json()["data"]


_paper_counter = itertools.count(1)


def next_paper():
    """A fresh fictional paper GRN book number (leading zeros on purpose)."""
    return f"{next(_paper_counter):06d}"


def make_grn(client, customer_id, lines, **header):
    header.setdefault("paper_grn_number", next_paper())
    payload = {"customer_id": customer_id, "received_date": TODAY, **header,
               "items": [{"style_id": s, "received_qty": q} for s, q in lines]}
    resp = client.post(GRNS, json=payload)
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["data"]


def body(resp):
    return resp.get_json()
