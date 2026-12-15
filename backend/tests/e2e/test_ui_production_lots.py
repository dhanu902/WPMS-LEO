"""
Browser tests (Playwright) for Production Lots (Step 9.3.1).
Opt-in: WPMS_E2E=1. Isolated test backend with an in-memory database and
fictional data only. Tests in this module share one backend, so each test
creates its own GRN with its own paper number and styles.
"""
import os
import re

import pytest

if os.getenv("WPMS_E2E") != "1":
    pytest.skip("browser tests are opt-in: set WPMS_E2E=1", allow_module_level=True)
pytest.importorskip("playwright.sync_api")

from e2e_fixtures import base_url, browser, page  # noqa: E402,F401  (pytest fixtures)

from playwright.sync_api import expect  # noqa: E402
from ui_helpers import login, logout  # noqa: E402

LOTS = "/api/v1/production-lots"


def api(pg, method, url, payload=None):
    return pg.evaluate("""async ([m, u, b]) => {
        const t = (await (await fetch('/api/v1/auth/csrf')).json()).data.csrf_token;
        const r = await fetch(u, {method: m, headers: {'Content-Type': 'application/json', 'X-CSRFToken': t},
                                  body: b ? JSON.stringify(b) : undefined});
        const j = await r.json(); j._status = r.status; return j; }""", [method, url, payload])


def confirmed_grn(pg, paper, lines, customer_code="CUST-E2E-B"):
    """Create styles + a confirmed GRN through the API (signed-in admin). Returns item ids by style code."""
    customers = api(pg, "GET", "/api/v1/lookups/customers")["data"]
    cid = next(c["id"] for c in customers if c["code"] == customer_code)
    items = []
    for code, qty in lines:
        style = api(pg, "POST", "/api/v1/garment-styles", {"customer_id": cid, "style_code": code})["data"]
        items.append({"style_id": style["id"], "received_qty": qty})
    from datetime import date
    grn = api(pg, "POST", "/api/v1/grns", {"paper_grn_number": paper, "customer_id": cid,
                                            "received_date": date.today().isoformat(), "items": items})["data"]
    grn = api(pg, "POST", f"/api/v1/grns/{grn['id']}/confirm", {"version": grn["version"]})["data"]
    return {i["style_code"]: i["id"] for i in grn["items"]}


def open_lots(pg):
    pg.reload()
    pg.wait_for_selector(".user-menu-name")
    if pg.locator("#app-sidebar.sidebar--closed").count():   # narrow screens start with the menu closed
        pg.locator(".sidebar-toggle").click()
        pg.wait_for_timeout(300)
    pg.get_by_role("button", name=re.compile("Production Lots")).click()
    pg.wait_for_selector("text=Manage garment allocations and production planning.")
    pg.wait_for_selector("[data-testid=kpi-card]")
    pg.wait_for_timeout(300)


def item_row(pg, paper, style):
    return pg.locator("#panel-items tbody tr", has_text=paper).filter(has_text=style)


def search_items(pg, text):
    pg.fill("input[aria-label='Search GRN items']", text)
    pg.wait_for_timeout(500)


def kpis(pg):
    return [c.locator(".kpi-value").inner_text() for c in pg.locator("[data-testid=kpi-card]").all()]


def fmt(n):
    return f"{n:,}"


def test_allocate_partially_then_fully_with_live_summary(page):
    login(page, "admin")
    page.wait_for_selector(".user-menu-name")
    items = confirmed_grn(page, "PL-000125", [("TEST-A100", 550), ("TEST-A200", 100)])
    logout(page)

    login(page, "planner")                       # PRODUCTION_MANAGER: read + write
    page.wait_for_selector(".user-menu-name")
    open_lots(page)
    totals = api(page, "GET", f"{LOTS}/summary")["data"]
    assert kpis(page) == [fmt(totals["confirmed_received_qty"]), fmt(totals["allocated_qty"]),
                          fmt(totals["unallocated_qty"]), fmt(totals["draft_lot_count"])]

    search_items(page, "PL-000125")
    row = item_row(page, "PL-000125", "TEST-A100")
    expect(row).to_have_count(1)
    assert "Unallocated" in row.inner_text()
    row.get_by_role("button", name=re.compile("Allocate")).click()
    dialog = page.locator(".modal-dialog")
    expect(dialog.locator("[data-testid=alloc-available]")).to_have_text("550")
    page.fill("#lot-qty", "300.5")
    dialog.get_by_role("button", name="Create lot").click()
    page.wait_for_selector("text=whole number of pieces")
    page.fill("#lot-qty", "300")
    page.fill("#lot-name", "Stone wash")
    page.fill("#lot-instructions", "Light blue shade")
    assert "250 will remain unallocated" in dialog.inner_text()
    dialog.get_by_role("button", name="Create lot").click()
    page.wait_for_selector("text=(300 pcs)")
    row = item_row(page, "PL-000125", "TEST-A100")
    expect(row).to_contain_text("Partially allocated")
    expect(row).to_contain_text("250")

    # Client-side guard, then exact full allocation.
    row.get_by_role("button", name=re.compile("Allocate")).click()
    expect(page.locator("[data-testid=alloc-available]")).to_have_text("250")
    page.fill("#lot-qty", "251")
    page.locator(".modal-dialog").get_by_role("button", name="Create lot").click()
    page.wait_for_selector("text=Only 250 pieces can be allocated")
    page.fill("#lot-qty", "250")
    page.locator(".modal-dialog").get_by_role("button", name="Create lot").click()
    page.wait_for_selector("text=(250 pcs)")
    expect(item_row(page, "PL-000125", "TEST-A100")).to_have_count(0)   # no longer "available"

    page.select_option("select[aria-label='Filter by allocation']", "full")
    page.wait_for_timeout(500)
    full = item_row(page, "PL-000125", "TEST-A100")
    expect(full).to_contain_text("Fully allocated")
    assert full.get_by_role("button", name=re.compile("Allocate")).is_disabled()

    after = api(page, "GET", f"{LOTS}/summary")["data"]
    assert after["allocated_qty"] == totals["allocated_qty"] + 550
    assert kpis(page)[1] == fmt(after["allocated_qty"])


def test_server_rejects_over_allocation_and_keeps_input(page):
    login(page, "admin")
    page.wait_for_selector(".user-menu-name")
    items = confirmed_grn(page, "PL-000200", [("TEST-B100", 100)])
    open_lots(page)
    search_items(page, "PL-000200")
    item_row(page, "PL-000200", "TEST-B100").get_by_role("button", name=re.compile("Allocate")).click()
    page.fill("#lot-qty", "50")
    page.fill("#lot-remarks", "keep me")
    # Someone else allocates 80 meanwhile.
    assert api(page, "POST", LOTS, {"grn_item_id": items["TEST-B100"], "planned_qty": 80})["_status"] == 201
    page.locator(".modal-dialog").get_by_role("button", name="Create lot").click()
    page.wait_for_selector("text=Only 20 of 100 pieces are available")
    expect(page.locator("[data-testid=alloc-available]")).to_have_text("20")
    assert page.locator("#lot-qty").input_value() == "50"
    assert page.locator("#lot-remarks").input_value() == "keep me"
    page.fill("#lot-qty", "20")
    page.locator(".modal-dialog").get_by_role("button", name="Create lot").click()
    page.wait_for_selector("text=(20 pcs)")


def test_edit_stale_version_and_cancel(page):
    login(page, "admin")
    page.wait_for_selector(".user-menu-name")
    items = confirmed_grn(page, "PL-000300", [("TEST-C100", 400)])
    lot = api(page, "POST", LOTS, {"grn_item_id": items["TEST-C100"], "planned_qty": 100})["data"]
    open_lots(page)
    page.get_by_role("tab", name="Production Lots").click()
    page.fill("input[aria-label='Search production lots']", lot["lot_number"])
    page.wait_for_timeout(500)
    page.get_by_role("button", name=f"Open {lot['lot_number']}").click()
    dialog = page.locator(".modal-dialog")
    expect(dialog.locator("[data-testid=lot-planned]")).to_have_text("100")

    # Edit: someone else saves first -> stale version, input kept, choose to load latest.
    dialog.get_by_role("button", name="Edit lot").click()
    page.fill("#lot-qty", "150")
    api(page, "PUT", f"{LOTS}/{lot['id']}", {"version": 1, "planned_qty": 120})
    page.locator(".modal-dialog").get_by_role("button", name="Save changes").click()
    page.wait_for_selector("text=Someone else saved this lot")
    assert page.locator("#lot-qty").input_value() == "150"
    page.get_by_role("button", name="Discard my changes and load latest").click()
    assert page.locator("#lot-qty").input_value() == "120"
    page.fill("#lot-qty", "130")
    page.locator(".modal-dialog").get_by_role("button", name="Save changes").click()
    page.wait_for_selector(f"text=Production lot {lot['lot_number']} saved.")
    expect(page.locator("[data-testid=lot-planned]")).to_have_text("130")

    # Cancel: reason required, quantity released.
    page.locator(".modal-dialog").get_by_role("button", name="Cancel lot").click()
    assert "130 pieces" in page.locator(".modal-dialog").inner_text()
    page.locator(".modal-dialog").get_by_role("button", name="Cancel lot").click()
    page.wait_for_selector("text=Enter the reason for cancelling this lot.")
    page.fill("#lot-cancel-reason", "Customer withdrew the order")
    page.locator(".modal-dialog").get_by_role("button", name="Cancel lot").click()
    page.wait_for_selector("text=130 pcs are available again")
    expect(page.locator(".modal-dialog .badge", has_text="Cancelled")).to_have_count(1)
    assert page.locator(".modal-dialog").get_by_role("button", name="Edit lot").count() == 0
    detail = api(page, "GET", f"{LOTS}/{lot['id']}")["data"]
    assert detail["status"] == "CANCELLED" and detail["allocation"]["available_qty"] == 400


def test_inactive_style_warning_and_empty_state(page):
    login(page, "admin")
    page.wait_for_selector(".user-menu-name")
    confirmed_grn(page, "PL-000400", [("TEST-D100", 60)])
    styles = api(page, "GET", "/api/v1/garment-styles?q=TEST-D100")["data"]
    api(page, "PATCH", f"/api/v1/garment-styles/{styles[0]['id']}/status", {"is_active": False})
    open_lots(page)
    search_items(page, "PL-000400")
    row = item_row(page, "PL-000400", "TEST-D100")
    expect(row).to_contain_text("Inactive")
    row.get_by_role("button", name=re.compile("Allocate")).click()
    page.wait_for_selector("text=can still be allocated; nothing is reactivated")
    page.locator(".modal-dialog").get_by_role("button", name="Cancel").click()
    search_items(page, "NO-SUCH-THING-999")
    page.wait_for_selector("text=No GRN items match these filters.")


def test_read_only_role_and_navigation_visibility(page):
    login(page, "clerk")                          # STOREKEEPER: read only
    page.wait_for_selector(".user-menu-name")
    open_lots(page)
    assert page.get_by_role("button", name="+ Create Lot").count() == 0
    assert page.locator("#panel-items").get_by_role("button", name=re.compile("Allocate")).count() == 0
    page.get_by_role("tab", name="Production Lots").click()
    page.wait_for_selector("#panel-lots tbody tr")
    page.locator("#panel-lots tbody tr").first.get_by_role("button", name=re.compile("^Open ")).click()
    page.wait_for_selector(".modal-dialog [data-testid=lot-planned]")
    assert page.locator(".modal-dialog").get_by_role("button", name="Edit lot").count() == 0
    assert page.locator(".modal-dialog").get_by_role("button", name="Cancel lot").count() == 0
    status = api(page, "POST", LOTS, {"grn_item_id": 1, "planned_qty": 1})["_status"]
    assert status == 403
    page.locator(".modal-dialog").get_by_role("button", name="Close", exact=True).click()
    logout(page)

    login(page, "finance")
    page.wait_for_selector(".user-menu-name")
    assert page.get_by_role("button", name=re.compile("Production Lots")).count() == 0
    assert api(page, "GET", LOTS)["_status"] == 403


def test_layout_fits_common_laptop_and_narrow_widths(page):
    login(page, "planner")
    page.wait_for_selector(".user-menu-name")
    for width, height in ((1366, 768), (1920, 1080), (800, 700)):
        page.set_viewport_size({"width": width, "height": height})
        open_lots(page)
        overflow = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
        assert overflow <= 1, (width, overflow)
        # The header and the tab list stay reachable.
        expect(page.get_by_role("tab", name="Available GRN Items")).to_be_visible()


def open_lot(pg, lot):
    open_lots(pg)
    pg.get_by_role("tab", name="Production Lots").click()
    pg.fill("input[aria-label='Search production lots']", lot["lot_number"])
    pg.wait_for_timeout(500)
    pg.get_by_role("button", name=f"Open {lot['lot_number']}").click()
    expect(pg.locator(".modal-dialog [data-testid=lot-planned]")).to_have_text(fmt(lot["planned_qty"]))


def test_stale_review_applies_only_my_edits_and_detects_further_saves(page):
    """Step 9.3.1A: no blind overwrite. Someone else changes quantity and remarks;
    I changed only the lot name. After review, my name is applied on top of the
    latest version, their remarks and quantity are kept, nothing is sent until I
    press Save, and a further concurrent save is detected again."""
    login(page, "admin")
    page.wait_for_selector(".user-menu-name")
    items = confirmed_grn(page, "PL-000500", [("TEST-E100", 400)])
    lot = api(page, "POST", LOTS, {"grn_item_id": items["TEST-E100"], "planned_qty": 100, "remarks": "orig"})["data"]
    open_lot(page, lot)
    dialog = page.locator(".modal-dialog")
    dialog.get_by_role("button", name="Edit lot").click()
    page.fill("#lot-name", "Mine")
    api(page, "PUT", f"{LOTS}/{lot['id']}", {"version": 1, "planned_qty": 120, "remarks": "theirs"})
    dialog.get_by_role("button", name="Save changes").click()
    page.wait_for_selector("text=Someone else saved this lot")
    review = page.locator("[data-testid=stale-review]")
    expect(review.locator("tr[data-field=lot_name]")).to_contain_text("Mine")
    expect(review.locator("tr[data-field=remarks]")).to_contain_text("not edited — latest kept")
    expect(review.locator("tr[data-field=remarks]")).to_contain_text("theirs")
    expect(review.locator("tr[data-field=planned_qty]")).to_contain_text("120 pcs")
    assert page.locator(".modal-dialog").get_by_role("button", name="Save changes").is_disabled()

    page.get_by_role("button", name="Apply my changes to the latest version").click()
    assert api(page, "GET", f"{LOTS}/{lot['id']}")["data"]["version"] == 2       # nothing sent yet
    assert page.locator("#lot-name").input_value() == "Mine"
    assert page.locator("#lot-qty").input_value() == "120"
    assert page.locator("#lot-remarks").input_value() == "theirs"

    # A further concurrent save is detected again, never retried automatically.
    api(page, "PUT", f"{LOTS}/{lot['id']}", {"version": 2, "planned_qty": 125})
    page.locator(".modal-dialog").get_by_role("button", name="Save changes").click()
    page.wait_for_selector("text=Someone else saved this lot")
    assert api(page, "GET", f"{LOTS}/{lot['id']}")["data"]["lot_name"] is None
    page.get_by_role("button", name="Apply my changes to the latest version").click()
    page.locator(".modal-dialog").get_by_role("button", name="Save changes").click()
    page.wait_for_selector(f"text=Production lot {lot['lot_number']} saved.")
    final = api(page, "GET", f"{LOTS}/{lot['id']}")["data"]
    assert (final["lot_name"], final["planned_qty"], final["remarks"], final["version"]) == ("Mine", 125, "theirs", 4)


def test_stale_edit_of_a_lot_cancelled_meanwhile_cannot_be_applied(page):
    login(page, "admin")
    page.wait_for_selector(".user-menu-name")
    items = confirmed_grn(page, "PL-000501", [("TEST-E200", 50)])
    lot = api(page, "POST", LOTS, {"grn_item_id": items["TEST-E200"], "planned_qty": 20})["data"]
    open_lot(page, lot)
    page.locator(".modal-dialog").get_by_role("button", name="Edit lot").click()
    page.fill("#lot-qty", "30")
    api(page, "POST", f"{LOTS}/{lot['id']}/cancel", {"version": 1, "reason": "Withdrawn"})
    page.locator(".modal-dialog").get_by_role("button", name="Save changes").click()
    page.wait_for_selector("text=has been cancelled since you opened it")
    assert page.get_by_role("button", name="Apply my changes to the latest version").count() == 0
    assert page.locator(".modal-dialog").get_by_role("button", name="Save changes").is_disabled()
    detail = api(page, "GET", f"{LOTS}/{lot['id']}")["data"]
    assert detail["status"] == "CANCELLED" and detail["planned_qty"] == 20


def test_ambiguous_creation_tells_the_employee_to_check_first(page):
    login(page, "admin")
    page.wait_for_selector(".user-menu-name")
    confirmed_grn(page, "PL-000502", [("TEST-E300", 60)])
    open_lots(page)
    search_items(page, "PL-000502")
    page.route("**/api/v1/production-lots", lambda route: route.fulfill(
        status=503, content_type="application/json",
        body='{"success": false, "code": "COMMIT_OUTCOME_UNKNOWN", "message": "outcome unknown"}')
        if route.request.method == "POST" else route.continue_())
    item_row(page, "PL-000502", "TEST-E300").get_by_role("button", name=re.compile("Allocate")).click()
    page.fill("#lot-qty", "10")
    page.locator(".modal-dialog").get_by_role("button", name="Create lot").click()
    page.wait_for_selector("text=could not confirm whether the production lot was created")
    text = page.locator(".modal-dialog").inner_text()
    assert "Check the Production Lots list" in text and "Nothing was saved" not in text
    assert page.locator("#lot-qty").input_value() == "10"                       # input kept
    page.unroute("**/api/v1/production-lots")
