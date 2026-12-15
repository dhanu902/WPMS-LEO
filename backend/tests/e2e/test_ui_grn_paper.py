"""
Browser tests (Playwright) for the physical (paper) GRN reference (Step 9.2.1).
Opt-in: WPMS_E2E=1. Isolated test backend with in-memory database; the test
server seeds two legacy GRNs without a paper number (see serve_test_app.py).
"""
import os
import re

import pytest

if os.getenv("WPMS_E2E") != "1":
    pytest.skip("browser tests are opt-in: set WPMS_E2E=1", allow_module_level=True)
pytest.importorskip("playwright.sync_api")

from e2e_fixtures import base_url, browser, page  # noqa: E402,F401  (pytest fixtures)

from playwright.sync_api import expect  # noqa: E402
from ui_helpers import login  # noqa: E402


def open_grns(pg):
    pg.reload()
    pg.wait_for_selector(".user-menu-name")
    pg.get_by_role("button", name=re.compile("Goods Received")).click()
    pg.wait_for_selector("text=Garments received from customers")
    pg.wait_for_timeout(300)


def api(pg, method, url, payload=None):
    return pg.evaluate("""async ([m, u, b]) => {
        const t = (await (await fetch('/api/v1/auth/csrf')).json()).data.csrf_token;
        const r = await fetch(u, {method: m, headers: {'Content-Type': 'application/json', 'X-CSRFToken': t},
                                  body: b ? JSON.stringify(b) : undefined});
        return await r.json(); }""", [method, url, payload])


def new_draft(pg, customer_label, paper, style_label=None):
    pg.get_by_role("button", name="+ New GRN").click()
    pg.fill("#grn-paper", paper)
    pg.select_option("#grn-customer", label=customer_label)
    pg.wait_for_timeout(400)
    if style_label:
        line = pg.locator("[data-testid=grn-line]").nth(0)
        line.locator("select").select_option(label=style_label)
        line.get_by_label("Quantity for line 1").fill("10")
    pg.get_by_role("button", name="Save draft").click()


def test_paper_number_is_required_unique_and_not_reusable(page):
    login(page, "clerk")
    page.wait_for_selector(".user-menu-name")
    open_grns(page)
    page.get_by_role("button", name="+ New GRN").click()
    page.select_option("#grn-customer", label="Fictional Knits Ltd (CUST-E2E-B)")
    page.get_by_role("button", name="Save draft").click()
    page.wait_for_selector("text=Enter the paper GRN number.")
    assert page.locator("text=Enter the preprinted GRN number from the physical GRN book.").count() == 1
    page.fill("#grn-paper", "12$")
    page.get_by_role("button", name="Save draft").click()
    page.wait_for_selector("text=letters, digits, spaces")
    page.fill("#grn-paper", "bk-000100")
    page.get_by_role("button", name="Save draft").click()
    page.wait_for_selector("text=Draft BK-000100 saved")
    assert page.locator("h1 .mono-strong").inner_text() == "BK-000100"

    # Same number (other case) for another customer is refused by the server.
    open_grns(page)
    new_draft(page, "Fictional Denim Co (CUST-E2E-A)", "BK-000100")
    page.wait_for_selector("text=Paper GRN number BK-000100 is already used")

    # Cancel the first draft; its number still cannot be reused.
    open_grns(page)
    page.locator("tbody tr", has_text="BK-000100").get_by_role("button", name="Edit").click()
    page.get_by_role("button", name="Cancel draft").click()
    page.locator(".modal-dialog").get_by_role("button", name="Cancel draft").click()
    page.wait_for_selector("text=Cancelled draft (kept for the record).")
    open_grns(page)
    new_draft(page, "Fictional Denim Co (CUST-E2E-A)", "bk-000100")
    page.wait_for_selector("text=even from cancelled GRNs")


def test_draft_correction_confirmation_and_lock(page):
    login(page, "clerk")
    page.wait_for_selector(".user-menu-name")
    open_grns(page)
    new_draft(page, "Fictional Denim Co (CUST-E2E-A)", "000201", "LEGACY-STYLE")
    page.wait_for_selector("text=Draft 000201 saved")
    page.fill("#grn-paper", "000202")              # correct a typo while still a draft
    page.get_by_role("button", name="Save draft").click()
    page.wait_for_selector("text=Draft 000202 saved.")
    assert page.locator("h1 .mono-strong").inner_text() == "000202"

    page.get_by_role("button", name="Confirm GRN").click()
    dialog = page.locator(".modal-dialog")
    assert "000202" in dialog.inner_text()
    dialog.get_by_role("button", name="Confirm GRN").click()
    page.wait_for_selector("text=Confirmed and locked.")
    assert page.locator("#grn-paper").count() == 0          # no longer editable
    assert page.locator("text=Paper GRN number").count() >= 1


def test_list_search_and_legacy_records(page):
    login(page, "clerk")
    page.wait_for_selector(".user-menu-name")
    open_grns(page)
    # Legacy GRNs are clearly marked.
    legacy_rows = page.locator("tbody tr", has=page.locator("text=No paper GRN no."))
    expect(legacy_rows).to_have_count(2)

    page.fill("input[aria-label='Search GRNs']", "000202")
    expect(page.locator("tbody tr")).to_have_count(1)
    system_no = page.locator("tbody tr .grn-ref-system").first.inner_text()
    page.fill("input[aria-label='Search GRNs']", system_no.lower())
    expect(page.locator("tbody tr")).to_have_count(1)
    assert "000202" in page.locator("tbody tr").first.inner_text()
    page.fill("input[aria-label='Search GRNs']", "")

    # Legacy confirmed GRN: readable, says the paper number was not recorded.
    page.wait_for_timeout(400)
    grns = api(page, "GET", "/api/v1/grns?q=")["data"]
    legacy_confirmed = next(g for g in grns if g["paper_grn_number"] is None and g["status"] == "CONFIRMED")
    page.locator("tbody tr", has_text=legacy_confirmed["grn_number"]).get_by_role("button", name="View").click()
    page.wait_for_selector("text=Not recorded (legacy GRN)")
    expect(page.locator("[data-testid=grn-line]")).to_have_count(1)

    # Legacy draft: cannot be confirmed until the paper number is entered.
    open_grns(page)
    legacy_draft = next(g for g in grns if g["paper_grn_number"] is None and g["status"] == "DRAFT")
    page.locator("tbody tr", has_text=legacy_draft["grn_number"]).get_by_role("button", name="Edit").click()
    page.wait_for_selector("text=enter the paper GRN number before confirming")
    assert page.get_by_role("button", name="Confirm GRN").is_disabled()
    page.fill("#grn-paper", "000300")
    page.get_by_role("button", name="Save draft").click()
    page.wait_for_selector("text=Draft 000300 saved.")
    confirm = page.get_by_role("button", name="Confirm GRN")
    expect(confirm).to_be_enabled()
    confirm.click()
    page.locator(".modal-dialog").get_by_role("button", name="Confirm GRN").click()
    page.wait_for_selector("text=Confirmed and locked.")


def test_read_only_role_sees_paper_reference_without_editing(page):
    login(page, "planner")
    page.wait_for_selector(".user-menu-name")
    open_grns(page)
    page.fill("input[aria-label='Search GRNs']", "000300")
    expect(page.locator("tbody tr")).to_have_count(1)
    page.locator("tbody tr").first.get_by_role("button", name="View").click()
    page.wait_for_selector("text=Received styles")
    assert page.locator("h1 .mono-strong").inner_text() == "000300"
    assert page.locator("#grn-paper").count() == 0
