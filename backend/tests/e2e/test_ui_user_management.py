"""
Browser tests (Playwright) for User Management, the first-login password
change, and login/logout regression.

Opt-in, because they need Node + the frontend's node_modules + Chromium:

    pip install playwright && python -m playwright install chromium
    cd backend && WPMS_E2E=1 pytest tests/e2e -q

They start an isolated test backend (tests/e2e/serve_test_app.py: TESTING
config, in-memory database, fictional users) and a Vite dev server pointed
at it, on free ports. No real database or private file is used.
"""
import os
import re

import pytest

if os.getenv("WPMS_E2E") != "1":
    pytest.skip("browser tests are opt-in: set WPMS_E2E=1", allow_module_level=True)
pytest.importorskip("playwright.sync_api")

from e2e_fixtures import base_url, browser, page  # noqa: E402,F401  (pytest fixtures)

from ui_helpers import PW, create_employee, login, logout, open_users, row  # noqa: E402
TEMP = "Temporary-Wash-2026!"
FINAL = "Stores-Own-Password-88"


# ---------------------------------------------------------------------------

def test_login_logout_regression(page):
    login(page, "admin")
    page.wait_for_selector(".user-menu-name")
    assert page.inner_text(".user-menu-name") == "Test Admin"
    logout(page)
    login(page, "admin", "Wrong-Password-1")
    page.wait_for_selector(".alert-danger")
    assert "Invalid username or password" in page.inner_text(".alert-danger")


def test_user_management_visible_only_to_admin(page):
    login(page, "finance")
    page.wait_for_selector(".user-menu-name")
    assert page.get_by_role("button", name=re.compile("User Management")).count() == 0
    status = page.evaluate("async () => (await fetch('/api/v1/admin/users')).status")
    assert status == 403  # backend refuses even if the UI were bypassed
    logout(page)
    login(page, "admin")
    page.wait_for_selector(".user-menu-name")
    assert page.get_by_role("button", name=re.compile("User Management")).count() == 1
    open_users(page)
    assert row(page, "admin").locator("text=You").count() == 1
    assert row(page, "admin").get_by_role("button", name="Deactivate").is_disabled()
    assert row(page, "admin").get_by_role("button", name="Reset password").count() == 0


def test_create_employee_with_validation_and_errors(page):
    login(page, "admin")
    page.wait_for_selector(".user-menu-name")
    open_users(page)

    page.get_by_role("button", name="+ Create Employee").click()
    page.get_by_role("button", name="Create account").click()
    errors = page.inner_text(".modal-body .error-list")
    assert "Username" in errors and "Full name is required" in errors and "Select at least one role" in errors

    page.fill("#uf-username", "nimal.p")
    page.fill("#uf-fullname", "Nimal Perera")
    page.fill("#uf-email", "nimal@wpms.example")
    page.fill("#uf-password", TEMP)
    page.fill("#uf-confirm", TEMP + "x")
    page.locator(".role-option", has_text="Storekeeper").locator("input").check()
    page.get_by_role("button", name="Create account").click()
    assert "do not match" in page.inner_text(".modal-body .error-list")
    page.get_by_role("button", name="Cancel").click()

    create_employee(page, "nimal.p", "Nimal Perera", "nimal@wpms.example", roles=("Storekeeper", "Merchandiser"))
    page.wait_for_selector("text=Account \"nimal.p\" created")
    r = row(page, "nimal.p")
    assert "Temp password" in r.inner_text()
    assert "Storekeeper" in r.inner_text() and "Merchandiser" in r.inner_text()

    # server-side error surfaces in the dialog (duplicate username)
    create_employee(page, "nimal.p", "Someone Else", "else@wpms.example")
    page.wait_for_selector(".modal-body .alert-danger")
    assert "already taken" in page.inner_text(".modal-body .alert-danger")
    page.get_by_role("button", name="Cancel").click()

    assert TEMP not in page.evaluate("JSON.stringify(localStorage) + JSON.stringify(sessionStorage)")
    assert not any(TEMP in u for u in page.requests_seen)  # never in a URL


def test_search_and_filters(page):
    login(page, "admin")
    page.wait_for_selector(".user-menu-name")
    open_users(page)
    page.fill("input[aria-label='Search users']", "finance@")
    page.wait_for_timeout(700)
    assert page.locator("tbody tr").count() == 1 and row(page, "finance").count() == 1
    page.fill("input[aria-label='Search users']", "")
    page.select_option("select[aria-label='Filter by role']", "STOREKEEPER")
    page.wait_for_timeout(500)
    names = page.locator("tbody tr td:first-child").all_inner_texts()
    assert any("clerk" in n for n in names) and not any("finance" in n for n in names)
    page.get_by_role("button", name="Clear filters").click()
    page.select_option("select[aria-label='Filter by status']", "inactive")
    page.wait_for_timeout(500)
    assert page.locator("text=No users match these filters.").count() == 1


def test_edit_employee(page):
    login(page, "admin")
    page.wait_for_selector(".user-menu-name")
    open_users(page)
    row(page, "finance").get_by_role("button", name="Edit").click()
    assert page.locator("#uf-password").count() == 0  # no password field when editing
    page.fill("#uf-fullname", "Finance Team Lead")
    page.get_by_role("button", name="Save changes").click()
    page.wait_for_selector("text=Details updated for finance")
    assert "Finance Team Lead" in row(page, "finance").inner_text()


def test_role_assignment_and_own_admin_lock(page):
    login(page, "admin")
    page.wait_for_selector(".user-menu-name")
    open_users(page)
    row(page, "finance").get_by_role("button", name="Roles").click()
    page.locator(".role-option", has_text="Merchandiser").locator("input").check()
    page.locator(".role-option", has_text="Finance Officer").locator("input").uncheck()
    page.get_by_role("button", name="Save roles").click()
    page.wait_for_selector("text=Roles updated for finance")
    text = row(page, "finance").inner_text()
    assert "Merchandiser" in text and "Finance Officer" not in text

    row(page, "admin").get_by_role("button", name="Roles").click()
    admin_box = page.locator(".role-option", has_text="Admin").first.locator("input")
    assert admin_box.is_checked() and admin_box.is_disabled()
    assert page.locator("text=You cannot remove your own administrator role.").count() == 1
    page.get_by_role("button", name="Cancel").click()


def test_deactivate_and_activate_require_confirmation(page):
    login(page, "admin")
    page.wait_for_selector(".user-menu-name")
    open_users(page)
    row(page, "finance").get_by_role("button", name="Deactivate").click()
    page.wait_for_selector("text=Deactivate account?")
    page.get_by_role("button", name="Cancel").click()
    assert "Active" in row(page, "finance").inner_text()

    row(page, "finance").get_by_role("button", name="Deactivate").click()
    page.locator(".modal-footer").get_by_role("button", name="Deactivate").click()
    page.wait_for_selector("text=finance is now inactive")
    assert "Inactive" in row(page, "finance").inner_text()

    row(page, "finance").get_by_role("button", name="Activate").click()
    page.locator(".modal-footer").get_by_role("button", name="Activate").click()
    page.wait_for_selector("text=finance is now active")


def test_reset_password_and_first_login_change(page, browser, base_url):
    login(page, "admin")
    page.wait_for_selector(".user-menu-name")
    open_users(page)
    row(page, "clerk").get_by_role("button", name="Reset password").click()
    page.fill("#rp-new", "short")
    page.fill("#rp-confirm", "short")
    page.get_by_role("button", name="Set temporary password").click()
    assert "at least 12" in page.inner_text(".modal-body .error-list")
    page.fill("#rp-new", TEMP)
    page.fill("#rp-confirm", TEMP)
    page.get_by_role("button", name="Set temporary password").click()
    page.wait_for_selector("text=Temporary password set for clerk")
    assert "Temp password" in row(page, "clerk").inner_text()

    # The employee signs in with the temporary password in a separate browser
    ctx = browser.new_context(viewport={"width": 1280, "height": 860}, base_url=base_url)
    emp = ctx.new_page()
    try:
        login(emp, "clerk", PW)  # old password no longer works
        emp.wait_for_selector(".alert-danger")
        login(emp, "clerk", TEMP)
        emp.wait_for_selector("text=Set your own password")
        assert emp.locator(".nav-item").count() == 0  # app is not reachable yet
        api = emp.evaluate("async () => { const r = await fetch('/api/v1/vendors'); return [r.status, (await r.json()).code]; }")
        assert api == [403, "PASSWORD_CHANGE_REQUIRED"]

        emp.fill("#cp-current", "Not-The-Temp-99")
        emp.fill("#cp-new", FINAL)
        emp.fill("#cp-confirm", FINAL)
        emp.get_by_role("button", name="Change password").click()
        emp.wait_for_selector("text=Your temporary password is incorrect.")

        emp.fill("#cp-current", TEMP)
        emp.fill("#cp-new", FINAL)
        emp.fill("#cp-confirm", FINAL + "x")
        emp.get_by_role("button", name="Change password").click()
        assert "do not match" in emp.inner_text(".error-list")

        emp.fill("#cp-confirm", FINAL)
        emp.get_by_role("button", name="Change password").click()
        emp.wait_for_selector(".user-menu-name")
        navs = emp.locator(".nav-item").all_inner_texts()
        assert any("Chemical Vendors" in n for n in navs) and not any("User Management" in n for n in navs)
        emp.reload()
        emp.wait_for_selector(".user-menu-name")  # session survives reload
        assert FINAL not in emp.evaluate("JSON.stringify(localStorage) + JSON.stringify(sessionStorage)")
    finally:
        ctx.close()

    page.reload()
    page.wait_for_selector(".user-menu-name")
    open_users(page)
    assert "Temp password" not in row(page, "clerk").inner_text()
