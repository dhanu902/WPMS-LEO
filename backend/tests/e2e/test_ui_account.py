"""
Browser tests: self-service Change Password, session revocation handling,
and role-based navigation. Opt-in: WPMS_E2E=1 (see test_ui_user_management.py).
"""
import os
import re

import pytest

if os.getenv("WPMS_E2E") != "1":
    pytest.skip("browser tests are opt-in: set WPMS_E2E=1", allow_module_level=True)
pytest.importorskip("playwright.sync_api")

from e2e_fixtures import base_url, browser, page  # noqa: E402,F401  (pytest fixtures)

from ui_helpers import PW, TEMP, login, logout, open_account_menu, open_users, row  # noqa: E402

NEW_PW = "Plant-Floor-Secure-55"


def nav_labels(pg):
    return [t.strip() for t in pg.locator(".nav-item").all_inner_texts()]


def open_change_password(pg):
    open_account_menu(pg)
    pg.get_by_role("menuitem", name="Change password").click()
    pg.wait_for_selector("#ccp-current")


def test_account_menu_for_non_admin_has_no_admin_items(page):
    login(page, "operator")
    page.wait_for_selector(".user-menu-name")
    assert page.inner_text(".user-menu-roles") == "Floor Operator"
    open_account_menu(page)
    items = [t.strip() for t in page.get_by_role("menuitem").all_inner_texts()]
    assert items == ["Change password", "Log out"]
    page.keyboard.press("Escape")
    assert page.locator("[role=menu]").count() == 0
    # navigation reflects FLOOR_OPERATOR permissions only
    labels = nav_labels(page)
    assert any("Chemical Catalog" in l for l in labels)
    assert any("Washing Recipes" in l for l in labels) and any("Equipment" in l for l in labels)
    assert not any("Customers" in l or "Vendors" in l or "User Management" in l for l in labels)
    status = page.evaluate("async () => (await fetch('/api/v1/customers')).status")
    assert status == 403  # backend enforces independently of the menu


def test_change_password_validation_and_errors(page):
    login(page, "operator")
    page.wait_for_selector(".user-menu-name")
    open_change_password(page)
    assert page.get_attribute("#ccp-current", "type") == "password"
    assert page.get_attribute("#ccp-new", "type") == "password"

    page.locator(".modal-body").get_by_role("button", name="Change password").click()
    errors = page.inner_text(".modal-body .error-list")
    assert "Enter your current password" in errors and "Enter a password" in errors

    page.fill("#ccp-current", PW)
    page.fill("#ccp-new", NEW_PW)
    page.fill("#ccp-confirm", NEW_PW + "x")
    page.locator(".modal-body").get_by_role("button", name="Change password").click()
    assert "do not match" in page.inner_text(".modal-body .error-list")

    page.fill("#ccp-new", "operator-pass-2026")  # contains the username
    page.fill("#ccp-confirm", "operator-pass-2026")
    page.locator(".modal-body").get_by_role("button", name="Change password").click()
    assert "username" in page.inner_text(".modal-body .error-list")

    page.fill("#ccp-current", "Not-My-Password-9")
    page.fill("#ccp-new", NEW_PW)
    page.fill("#ccp-confirm", NEW_PW)
    page.locator(".modal-body").get_by_role("button", name="Change password").click()
    page.wait_for_selector("text=Your current password is incorrect.")
    assert page.input_value("#ccp-current") == ""  # cleared after failure
    page.locator(".modal-body").get_by_role("button", name="Cancel").click()
    assert page.locator("#ccp-current").count() == 0


def test_successful_change_keeps_session_and_revokes_others(page, browser, base_url):
    # a second browser signed in as the same user
    other_ctx = browser.new_context(base_url=base_url)
    other = other_ctx.new_page()
    try:
        login(other, "finance")
        other.wait_for_selector(".user-menu-name")

        login(page, "finance")
        page.wait_for_selector(".user-menu-name")
        open_change_password(page)
        page.fill("#ccp-current", PW)
        page.fill("#ccp-new", NEW_PW)
        page.fill("#ccp-confirm", NEW_PW)
        page.locator(".modal-body").get_by_role("button", name="Change password").click()
        page.wait_for_selector("text=Password changed. Other browsers and devices have been signed out.")
        assert page.locator("#ccp-current").count() == 0  # dialog closed, values gone

        # this session continues to work
        page.get_by_role("button", name=re.compile("Chemical Vendors")).click()
        page.wait_for_timeout(500)
        assert page.locator(".user-menu-name").count() == 1
        assert page.locator("#login-username").count() == 0

        # the other browser is signed out on its next action — login page, not password page
        other.get_by_role("button", name=re.compile("Chemical Catalog")).click()
        other.wait_for_selector("#login-username")
        assert "Your session has ended" in other.inner_text(".alert-warning")
        assert other.locator("text=Set your own password").count() == 0

        storage = page.evaluate("JSON.stringify(localStorage) + JSON.stringify(sessionStorage)")
        assert NEW_PW not in storage and PW not in storage
        logout(page)
        login(page, "finance", PW)
        page.wait_for_selector(".alert-danger")  # old password rejected
        login(page, "finance", NEW_PW)
        page.wait_for_selector(".user-menu-name")
    finally:
        other_ctx.close()


def test_deactivated_user_returns_to_login_without_loop(page, browser, base_url):
    emp_ctx = browser.new_context(base_url=base_url)
    emp = emp_ctx.new_page()
    try:
        login(emp, "clerk")
        emp.wait_for_selector(".user-menu-name")

        login(page, "admin")
        page.wait_for_selector(".user-menu-name")
        open_users(page)
        row(page, "clerk").get_by_role("button", name="Deactivate").click()
        page.locator(".modal-footer").get_by_role("button", name="Deactivate").click()
        page.wait_for_selector("text=clerk is now inactive")

        # clerk (Storekeeper) starts on Vendors; open another section to trigger a request
        emp.get_by_role("button", name=re.compile("Chemical Catalog")).click()
        emp.wait_for_selector("#login-username")
        assert "Your session has ended" in emp.inner_text(".alert-warning")
        assert emp.locator(".nav-item").count() == 0  # app data unmounted
        emp.wait_for_timeout(1500)
        assert emp.locator("#login-username").count() == 1  # stable, no redirect loop
        login(emp, "clerk")
        emp.wait_for_selector(".alert-danger")
        assert "Invalid username or password" in emp.inner_text(".alert-danger")

        row(page, "clerk").get_by_role("button", name="Activate").click()
        page.locator(".modal-footer").get_by_role("button", name="Activate").click()
        page.wait_for_selector("text=clerk is now active")
    finally:
        emp_ctx.close()


def test_forced_change_still_required_after_admin_reset(page, browser, base_url):
    login(page, "admin")
    page.wait_for_selector(".user-menu-name")
    open_users(page)
    row(page, "operator").get_by_role("button", name="Reset password").click()
    page.fill("#rp-new", TEMP)
    page.fill("#rp-confirm", TEMP)
    page.get_by_role("button", name="Set temporary password").click()
    page.wait_for_selector("text=Temporary password set for operator")

    ctx = browser.new_context(base_url=base_url)
    emp = ctx.new_page()
    try:
        login(emp, "operator", TEMP)
        emp.wait_for_selector("text=Set your own password")
        assert emp.locator(".user-menu-trigger").count() == 0  # no app chrome yet
        emp.fill("#cp-current", TEMP)
        emp.fill("#cp-new", "Floor-Shift-Secure-77")
        emp.fill("#cp-confirm", "Floor-Shift-Secure-77")
        emp.get_by_role("button", name="Change password").click()
        emp.wait_for_selector(".user-menu-name")
        assert any("Equipment" in l for l in nav_labels(emp))
    finally:
        ctx.close()


def test_admin_navigation_and_menu(page):
    login(page, "admin")
    page.wait_for_selector(".user-menu-name")
    labels = nav_labels(page)
    for expected in ("Garment Customers", "Chemical Vendors", "Chemical Catalog", "Washing Recipes",
                     "Equipment", "User Management"):
        assert any(expected in l for l in labels), expected
    open_account_menu(page)
    items = [t.strip() for t in page.get_by_role("menuitem").all_inner_texts()]
    assert items == ["Change password", "Log out"]  # admin functions stay in the sidebar
    page.mouse.click(5, 880)  # click outside closes the menu
    assert page.locator("[role=menu]").count() == 0
