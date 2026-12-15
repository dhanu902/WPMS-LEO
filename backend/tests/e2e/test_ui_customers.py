"""
Browser tests (Playwright) for customer editing and activation.
Opt-in: WPMS_E2E=1 (see test_ui_user_management.py). Isolated test backend,
in-memory database, fictional customers only.
"""
import json
import os
import re

import pytest

if os.getenv("WPMS_E2E") != "1":
    pytest.skip("browser tests are opt-in: set WPMS_E2E=1", allow_module_level=True)
pytest.importorskip("playwright.sync_api")

from e2e_fixtures import base_url, browser, page  # noqa: E402,F401  (pytest fixtures)

from playwright.sync_api import expect  # noqa: E402
from ui_helpers import login, logout  # noqa: E402

FIELDS = ["company_name", "contact_person", "email", "phone", "tax_number",
          "payment_terms_days", "credit_limit", "billing_address"]


def api(pg, method, url, payload=None):
    return pg.evaluate("""async ([m, u, b]) => {
        const t = (await (await fetch('/api/v1/auth/csrf')).json()).data.csrf_token;
        const r = await fetch(u, {method: m, headers: {'Content-Type': 'application/json', 'X-CSRFToken': t},
                                  body: b ? JSON.stringify(b) : undefined});
        return await r.json(); }""", [method, url, payload])


def open_customers(pg):
    pg.reload()  # pick up customers created through the API
    pg.wait_for_selector(".user-menu-name")
    pg.get_by_role("button", name=re.compile("Garment Customers")).click()
    pg.wait_for_selector("text=Master directory of apparel exporters")


def row(pg, code):
    return pg.locator("tbody tr", has=pg.locator(f"text='{code}'"))


def form_values(pg):
    return {f: pg.locator(f".modal-dialog [name={f}]").input_value() for f in ["code", *FIELDS]}


def make(pg, code, **extra):
    data = {"code": code, "company_name": f"Fictional {code}", "billing_address": f"{code} Road\nColombo",
            "contact_person": f"Contact {code}", "email": f"{code.lower()}@example.test",
            "phone": "+94 11 000 0000", "tax_number": f"VAT-{code}", "payment_terms_days": 45,
            "credit_limit": "5000.00", **extra}
    return api(pg, "POST", "/api/v1/customers", data)["data"]


def test_edit_shows_saved_values_and_never_stale(page):
    login(page, "admin")
    page.wait_for_selector(".user-menu-name")
    a = make(page, "TEST-CUST-001")
    b = make(page, "TEST-CUST-002", payment_terms_days=15, credit_limit="250.50", phone="+94 77 999 9999")
    api(page, "PATCH", f"/api/v1/customers/{a['id']}/status", {"is_active": False})
    open_customers(page)

    for customer in (a, b, a):   # switching back and forth never shows stale values
        row(page, customer["code"]).get_by_role("button", name="Edit").click()
        page.wait_for_selector(".modal-dialog")
        values = form_values(page)
        assert values["code"] == customer["code"]
        for f in FIELDS:
            assert values[f] == str(customer[f]), f
        assert page.locator(".modal-dialog [name=code]").is_disabled()
        assert page.locator(".modal-dialog [name=is_active]").count() == 0
        page.get_by_role("button", name="Cancel").click()

    # Register opens empty, not with the last customer's values.
    page.get_by_role("button", name="+ Register Customer").click()
    assert form_values(page)["company_name"] == "" and form_values(page)["code"] == ""
    page.get_by_role("button", name="Cancel").click()

    # The inactive customer's dialog states its status.
    row(page, "TEST-CUST-001").get_by_role("button", name="Edit").click()
    assert "Inactive" in page.locator(".modal-dialog").inner_text()
    page.get_by_role("button", name="Cancel").click()


def test_save_sends_only_changed_fields(page):
    login(page, "admin")
    page.wait_for_selector(".user-menu-name")
    c = make(page, "TEST-CUST-010")
    api(page, "PATCH", f"/api/v1/customers/{c['id']}/status", {"is_active": False})
    open_customers(page)
    puts = []
    page.on("request", lambda r: puts.append(r.post_data) if r.method == "PUT" else None)

    # No change -> nothing sent.
    row(page, "TEST-CUST-010").get_by_role("button", name="Edit").click()
    page.get_by_role("button", name="Update Customer").click()
    page.wait_for_selector("text=No changes to save.")
    assert puts == []

    # Change only the phone.
    row(page, "TEST-CUST-010").get_by_role("button", name="Edit").click()
    page.fill(".modal-dialog [name=phone]", "+94 77 123 4567")
    page.get_by_role("button", name="Update Customer").click()
    page.wait_for_selector("text=Customer TEST-CUST-010 updated successfully")
    assert [json.loads(p) for p in puts] == [{"phone": "+94 77 123 4567"}]

    after = api(page, "GET", f"/api/v1/customers/{c['id']}")["data"]
    for f in FIELDS:
        expected = "+94 77 123 4567" if f == "phone" else c[f]
        assert after[f] == expected, f
    assert after["is_active"] is False   # status untouched by editing

    # Validation blocks a negative credit limit before anything is sent.
    row(page, "TEST-CUST-010").get_by_role("button", name="Edit").click()
    page.fill(".modal-dialog [name=credit_limit]", "-5")
    page.get_by_role("button", name="Update Customer").click()
    page.wait_for_selector("text=Credit limit: a non-negative amount")
    assert len(puts) == 1
    page.get_by_role("button", name="Cancel").click()


def test_activate_and_deactivate_with_confirmation(page):
    login(page, "admin")
    page.wait_for_selector(".user-menu-name")
    make(page, "TEST-CUST-020")
    open_customers(page)
    r = row(page, "TEST-CUST-020")
    r.get_by_role("button", name="Deactivate").click()
    page.wait_for_selector("text=All existing records stay available")
    page.locator(".modal-dialog").get_by_role("button", name="Cancel").click()
    expect(r.locator(".badge")).to_have_text("Active")          # cancelled: unchanged

    r.get_by_role("button", name="Deactivate").click()
    page.locator(".modal-dialog").get_by_role("button", name="Deactivate").click()
    page.wait_for_selector("text=Customer TEST-CUST-020 is now inactive.")
    expect(r.locator(".badge")).to_have_text("Inactive")
    r.get_by_role("button", name="Activate").click()
    page.locator(".modal-dialog").get_by_role("button", name="Activate").click()
    page.wait_for_selector("text=Customer TEST-CUST-020 is now active.")
    expect(r.locator(".badge")).to_have_text("Active")


def test_style_form_blocks_inactive_customers(page):
    login(page, "admin")
    page.wait_for_selector(".user-menu-name")
    customers = api(page, "GET", "/api/v1/customers")["data"]
    target = make(page, "TEST-CUST-030")
    api(page, "PATCH", f"/api/v1/customers/{target['id']}/status", {"is_active": False})

    page.get_by_role("button", name=re.compile("Garment Styles")).click()
    page.wait_for_selector("text=Customer style numbers, kept exactly")
    page.get_by_role("button", name="+ Register Style").click()
    option = page.locator("#sf-customer option", has_text="TEST-CUST-030")
    assert option.is_disabled() and "inactive" in option.inner_text()
    page.wait_for_selector("text=Inactive customers are shown greyed out")
    page.locator(".modal-dialog").get_by_role("button", name="Cancel").click()

    # Every customer inactive: explained, and registering is disabled.
    active = [c for c in customers if c["is_active"]]
    for c in active:
        api(page, "PATCH", f"/api/v1/customers/{c['id']}/status", {"is_active": False})
    page.reload()
    page.get_by_role("button", name=re.compile("Garment Styles")).click()
    page.wait_for_selector("text=Customer style numbers, kept exactly")
    page.wait_for_timeout(300)
    page.get_by_role("button", name="+ Register Style").click()
    page.wait_for_selector("text=All customers are inactive")
    assert page.locator(".modal-dialog").get_by_role("button", name="Register style").is_disabled()
    page.locator(".modal-dialog").get_by_role("button", name="Cancel").click()
    for c in active:
        api(page, "PATCH", f"/api/v1/customers/{c['id']}/status", {"is_active": True})


def test_read_only_role_has_no_edit_or_status_actions(page):
    login(page, "finance")
    page.wait_for_selector(".user-menu-name")
    open_customers(page)
    page.wait_for_selector("tbody tr")
    assert page.get_by_role("button", name="Edit").count() == 0
    assert page.get_by_role("button", name=re.compile("^(Activate|Deactivate)$")).count() == 0
    status = page.evaluate("""async () => {
        const t = (await (await fetch('/api/v1/auth/csrf')).json()).data.csrf_token;
        return (await fetch('/api/v1/customers/1/status', {method: 'PATCH',
            headers: {'Content-Type': 'application/json', 'X-CSRFToken': t},
            body: JSON.stringify({is_active: false})})).status; }""")
    assert status == 403
