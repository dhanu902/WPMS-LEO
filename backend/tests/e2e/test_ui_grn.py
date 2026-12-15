"""
Browser tests (Playwright) for the Garment Style master and Goods Received
Notes (Step 9.2). Opt-in: WPMS_E2E=1 (see test_ui_user_management.py).

Uses the isolated test backend (in-memory database, fictional users and
customers). Tests in this module share one backend, so each uses its own
style numbers.
"""
import os
import re
from datetime import date

import pytest

if os.getenv("WPMS_E2E") != "1":
    pytest.skip("browser tests are opt-in: set WPMS_E2E=1", allow_module_level=True)
pytest.importorskip("playwright.sync_api")

from e2e_fixtures import base_url, browser, page  # noqa: E402,F401  (pytest fixtures)

from playwright.sync_api import expect  # noqa: E402
from ui_helpers import login, logout  # noqa: E402

YEAR = date.today().year


def nav(pg, label):
    pg.get_by_role("button", name=re.compile(label)).click()


def open_styles(pg):
    nav(pg, "Garment Styles")
    pg.wait_for_selector("text=Customer style numbers, kept exactly")
    pg.wait_for_timeout(300)


def open_grns(pg):
    nav(pg, "Goods Received")
    pg.wait_for_selector("text=Garments received from customers")
    pg.wait_for_timeout(300)


def register_style(pg, customer_label, code, name=""):
    pg.get_by_role("button", name="+ Register Style").click()
    pg.select_option("#sf-customer", label=customer_label)
    pg.fill("#sf-code", code)
    if name:
        pg.fill("#sf-name", name)
    pg.locator(".modal-dialog").get_by_role("button", name="Register style").click()


def test_register_style_and_reuse_existing(page):
    login(page, "clerk")
    page.wait_for_selector(".user-menu-name")
    open_styles(page)
    register_style(page, "Fictional Denim Co (CUST-E2E-A)", "dnm-Slim 501", "Slim jeans")
    page.wait_for_selector("text=Style dnm-Slim 501 saved.")
    expect(page.locator("tbody tr", has_text="dnm-Slim 501")).to_have_count(1)

    # Same number, different case/spacing: the existing style is reused.
    register_style(page, "Fictional Denim Co (CUST-E2E-A)", "  DNM-SLIM   501 ")
    page.wait_for_selector("text=already exists for Fictional Denim Co")
    expect(page.locator("tbody tr", has_text=re.compile("dnm-slim", re.IGNORECASE))).to_have_count(1)

    # Same number for another customer is a different style.
    register_style(page, "Fictional Knits Ltd (CUST-E2E-B)", "dnm-Slim 501")
    page.wait_for_selector("text=Style dnm-Slim 501 saved.")
    expect(page.locator("tbody tr", has_text="dnm-Slim 501")).to_have_count(2)


def test_create_confirm_grn_with_inline_style(page):
    login(page, "clerk")
    page.wait_for_selector(".user-menu-name")
    open_styles(page)
    register_style(page, "Fictional Denim Co (CUST-E2E-A)", "CHN-200", "Chino")
    page.wait_for_selector("text=Style CHN-200 saved.")

    open_grns(page)
    page.get_by_role("button", name="+ New GRN").click()
    page.select_option("#grn-customer", label="Fictional Denim Co (CUST-E2E-A)")
    page.fill("#grn-ref", "DN-7781")
    page.wait_for_timeout(400)  # styles of the customer load

    lines = page.locator("[data-testid=grn-line]")
    lines.nth(0).locator("select").select_option(label="CHN-200 — Chino")
    lines.nth(0).get_by_label("Quantity for line 1").fill("1.5")
    page.get_by_role("button", name="Save draft").click()
    page.wait_for_selector("text=Whole pieces only")
    page.wait_for_selector("text=Enter the paper GRN number.")   # required field
    page.fill("#grn-paper", " 004512 ")

    lines.nth(0).get_by_label("Quantity for line 1").fill("120")
    page.get_by_role("button", name="+ Add line").click()
    # The style already used on line 1 cannot be picked again.
    option = lines.nth(1).locator("option", has_text="CHN-200")
    assert option.is_disabled()

    # Register a brand-new style inline; it is selected on the line.
    lines.nth(1).get_by_role("button", name="+ New").click()
    page.fill("#sf-code", "JKT-9")
    page.locator(".modal-dialog").get_by_role("button", name="Register style").click()
    page.wait_for_selector("text=Style JKT-9 registered and selected.")
    lines.nth(1).get_by_label("Quantity for line 2").fill("80")

    page.get_by_role("button", name="Save draft").click()
    page.wait_for_selector(f"text=GRN-{YEAR}-")
    page.wait_for_selector("text=saved")
    assert page.locator("h1 .mono-strong").inner_text() == "004512"   # paper number is the heading
    number = page.locator("h1 .grn-ref-system").inner_text()
    assert re.fullmatch(rf"GRN-{YEAR}-\d{{6}}", number)

    page.get_by_role("button", name="Confirm GRN").click()
    page.wait_for_selector("text=200 pieces")
    assert "004512" in page.locator(".modal-dialog").inner_text()
    page.locator(".modal-dialog").get_by_role("button", name="Confirm GRN").click()
    page.wait_for_selector("text=Confirmed and locked.")
    assert page.get_by_role("button", name="Save draft").count() == 0
    assert page.get_by_role("button", name="Cancel draft").count() == 0
    expect(page.locator("[data-testid=grn-line]")).to_have_count(2)

    # Backend refuses edits even if the UI were bypassed.
    grn_id = page.evaluate(
        "async (n) => (await (await fetch('/api/v1/grns?q=' + n)).json()).data[0].id", number)
    status = page.evaluate("""async (id) => {
        const t = (await (await fetch('/api/v1/auth/csrf')).json()).data.csrf_token;
        const r = await fetch('/api/v1/grns/' + id + '/cancel', {method: 'POST',
            headers: {'Content-Type': 'application/json', 'X-CSRFToken': t}, body: JSON.stringify({version: 2})});
        return r.status; }""", grn_id)
    assert status == 409

    page.get_by_role("button", name=re.compile("Goods Received Notes")).first.click()
    row = page.locator("tbody tr", has_text=number)
    row.wait_for()
    assert "Confirmed" in row.inner_text() and "200" in row.inner_text() and "004512" in row.inner_text()


def test_cancel_draft(page):
    login(page, "clerk")
    page.wait_for_selector(".user-menu-name")
    open_grns(page)
    page.get_by_role("button", name="+ New GRN").click()
    page.select_option("#grn-customer", label="Fictional Knits Ltd (CUST-E2E-B)")
    page.fill("#grn-paper", "004600")
    page.get_by_role("button", name="Save draft").click()
    page.wait_for_selector("text=saved")
    page.get_by_role("button", name="Cancel draft").click()
    page.fill("#grn-cancel-reason", "Entered by mistake")
    page.locator(".modal-dialog").get_by_role("button", name="Cancel draft").click()
    page.wait_for_selector("text=Cancelled draft (kept for the record).")
    assert page.locator("text=Entered by mistake").count() == 1


def test_production_manager_is_read_only_and_finance_has_no_access(page):
    login(page, "planner")
    page.wait_for_selector(".user-menu-name")
    open_styles(page)
    assert page.get_by_role("button", name="+ Register Style").count() == 0
    assert page.get_by_role("button", name="Deactivate").count() == 0
    open_grns(page)
    assert page.get_by_role("button", name="+ New GRN").count() == 0
    page.locator("tbody tr").first.get_by_role("button", name="View").click()
    page.wait_for_selector("text=Received styles")
    assert page.get_by_role("button", name="Save draft").count() == 0
    assert page.get_by_role("button", name="Confirm GRN").count() == 0
    logout(page)

    login(page, "finance")
    page.wait_for_selector(".user-menu-name")
    assert page.get_by_role("button", name=re.compile("Goods Received")).count() == 0
    assert page.get_by_role("button", name=re.compile("Garment Styles")).count() == 0
    status = page.evaluate("async () => (await fetch('/api/v1/grns')).status")
    assert status == 403
