"""Helpers shared by the browser tests."""
import re

PW = "Fictional-Test-Passw0rd!"          # seeded users' password (tests/conftest.py)
TEMP = "Temporary-Wash-2026!"           # temporary passwords set in tests


def login(pg, username, password=PW):
    pg.goto("/")
    pg.wait_for_selector("#login-username")
    pg.fill("#login-username", username)
    pg.fill("#login-password", password)
    pg.click("button[type=submit]")


def open_users(pg):
    pg.get_by_role("button", name=re.compile("User Management")).click()
    pg.wait_for_selector("text=Employee accounts, roles and access")
    pg.wait_for_timeout(400)


def row(pg, username):
    return pg.locator("tbody tr", has=pg.locator(f"text='{username}'"))


def create_employee(pg, username, full_name, email, roles=("Storekeeper",), password=TEMP):
    pg.get_by_role("button", name="+ Create Employee").click()
    pg.fill("#uf-username", username)
    pg.fill("#uf-fullname", full_name)
    pg.fill("#uf-email", email)
    pg.fill("#uf-password", password)
    pg.fill("#uf-confirm", password)
    for r in roles:
        pg.locator(".role-option", has_text=r).locator("input").check()
    pg.get_by_role("button", name="Create account").click()


def logout(pg):
    """Log out through the account menu in the top bar."""
    pg.locator(".user-menu-trigger").click()
    pg.get_by_role("menuitem", name="Log out").click()
    pg.wait_for_selector("#login-username")


def open_account_menu(pg):
    pg.locator(".user-menu-trigger").click()
    pg.wait_for_selector("[role=menu]")
