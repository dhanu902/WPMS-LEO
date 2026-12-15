"""
Authentication API, CSRF and rate-limiting tests.
All accounts and passwords are fictional.
"""
import time

import pytest
from sqlalchemy import select

from app.models.user import User
from app.security.permissions import AUTH_TIME_KEY
from conftest import TEST_PASSWORD, api_login, fetch_csrf, make_user

LOGIN = "/api/v1/auth/login"
LOGOUT = "/api/v1/auth/logout"
ME = "/api/v1/auth/me"


@pytest.fixture
def user(db):
    return make_user(db, "storeuser", ["STOREKEEPER"])


def json_of(resp):
    return resp.get_json()


class TestLogin:
    def test_correct_login(self, anonymous_client, user):
        resp = api_login(anonymous_client, "storeuser")
        body = json_of(resp)
        assert resp.status_code == 200 and body["success"] is True
        assert body["data"]["user"]["username"] == "storeuser"
        assert body["data"]["user"]["roles"] == ["STOREKEEPER"]
        assert "chemicals:write" in body["data"]["permissions"]
        assert body["data"]["csrf_token"]
        assert body["data"]["session_expires_at"]

    def test_username_is_case_insensitive(self, anonymous_client, user):
        assert api_login(anonymous_client, "  StoreUser ").status_code == 200

    @pytest.mark.parametrize("username,password", [
        ("storeuser", "Wrong-Password-1"),
        ("nobody", TEST_PASSWORD),
    ])
    def test_invalid_credentials_get_identical_generic_error(self, anonymous_client, user, username, password):
        resp = api_login(anonymous_client, username, password)
        assert resp.status_code == 401
        assert json_of(resp)["message"] == "Invalid username or password"
        assert json_of(resp)["code"] == "INVALID_CREDENTIALS"

    def test_inactive_user_rejected_with_generic_error(self, anonymous_client, db):
        make_user(db, "retired", ["ADMIN"], is_active=False)
        resp = api_login(anonymous_client, "retired")
        assert resp.status_code == 401
        assert json_of(resp)["message"] == "Invalid username or password"

    @pytest.mark.parametrize("payload", [{}, {"username": "x"}, {"password": "y"},
                                         {"username": "", "password": ""}, {"username": 5, "password": []}])
    def test_missing_fields_rejected(self, anonymous_client, payload):
        fetch_csrf(anonymous_client)
        resp = anonymous_client.post(LOGIN, json=payload)
        assert resp.status_code == 400

    def test_no_session_cookie_after_failed_login(self, anonymous_client, user):
        api_login(anonymous_client, "storeuser", "Wrong-Password-1")
        assert anonymous_client.get(ME).status_code == 401

    def test_remember_me_cookie_never_set(self, anonymous_client, user):
        resp = api_login(anonymous_client, "storeuser")
        cookies = " ".join(resp.headers.getlist("Set-Cookie")).lower()
        assert "remember_token" not in cookies

    def test_session_cookie_flags(self, anonymous_client, user):
        resp = api_login(anonymous_client, "storeuser")
        cookie = next(c for c in resp.headers.getlist("Set-Cookie") if c.startswith("wpms_session="))
        assert "HttpOnly" in cookie
        assert "SameSite=Lax" in cookie
        assert "Expires=" in cookie

    def test_login_clears_previous_session_state(self, app, db, user):
        make_user(db, "otheruser", ["MERCHANDISER"])
        c = app.test_client()
        api_login(c, "otheruser")
        with c.session_transaction() as s:
            s["leftover"] = "previous-user-data"
        api_login(c, "storeuser")
        with c.session_transaction() as s:
            assert "leftover" not in s
        assert json_of(c.get(ME))["data"]["user"]["username"] == "storeuser"


class TestCurrentUserAndLogout:
    def test_me_requires_authentication(self, anonymous_client):
        resp = anonymous_client.get(ME)
        assert resp.status_code == 401
        assert json_of(resp)["code"] == "AUTH_REQUIRED"

    def test_me_returns_user_and_permissions(self, anonymous_client, user):
        api_login(anonymous_client, "storeuser")
        data = json_of(anonymous_client.get(ME))["data"]
        assert data["user"]["full_name"] == "Test Storeuser"
        assert data["permissions"] == sorted(
            ["vendors:read", "vendors:write", "chemicals:read", "chemicals:write",
             "styles:read", "styles:write", "grns:read", "grns:write", "grns:confirm",
             "production_lots:read"]
        )

    def test_logout_ends_session(self, anonymous_client, user):
        api_login(anonymous_client, "storeuser")
        resp = anonymous_client.post(LOGOUT)
        assert resp.status_code == 200
        assert json_of(resp)["data"]["csrf_token"]
        assert anonymous_client.get(ME).status_code == 401
        assert anonymous_client.get("/api/v1/vendors").status_code == 401

    def test_logout_when_not_logged_in_is_harmless(self, anonymous_client):
        fetch_csrf(anonymous_client)
        assert anonymous_client.post(LOGOUT).status_code == 200

    def test_deactivated_user_loses_access_immediately(self, anonymous_client, db, user):
        api_login(anonymous_client, "storeuser")
        db.scalar(select(User).where(User.username == "storeuser")).is_active = False
        db.commit()
        assert anonymous_client.get("/api/v1/vendors").status_code == 401

    def test_password_change_invalidates_existing_sessions(self, anonymous_client, db, user):
        api_login(anonymous_client, "storeuser")
        u = db.scalar(select(User).where(User.username == "storeuser"))
        u.set_password("Brand-New-Password-7")
        db.commit()
        assert anonymous_client.get(ME).status_code == 401


class TestSessionExpiry:
    def test_session_expires_after_lifetime_from_login(self, anonymous_client, app, user):
        api_login(anonymous_client, "storeuser")
        assert anonymous_client.get(ME).status_code == 200
        lifetime = app.permanent_session_lifetime.total_seconds()
        with anonymous_client.session_transaction() as s:
            s[AUTH_TIME_KEY] = time.time() - lifetime - 5
        resp = anonymous_client.get(ME)
        assert resp.status_code == 401
        assert json_of(resp)["code"] == "SESSION_EXPIRED"
        # and the session is gone for good
        assert json_of(anonymous_client.get(ME))["code"] == "AUTH_REQUIRED"

    def test_session_just_inside_lifetime_still_valid(self, anonymous_client, app, user):
        api_login(anonymous_client, "storeuser")
        lifetime = app.permanent_session_lifetime.total_seconds()
        with anonymous_client.session_transaction() as s:
            s[AUTH_TIME_KEY] = time.time() - lifetime + 60
        assert anonymous_client.get(ME).status_code == 200

    def test_session_without_login_timestamp_is_rejected(self, anonymous_client, user):
        api_login(anonymous_client, "storeuser")
        with anonymous_client.session_transaction() as s:
            s.pop(AUTH_TIME_KEY)
        assert anonymous_client.get(ME).status_code == 401

    def test_tampered_session_cookie_rejected(self, anonymous_client, user):
        api_login(anonymous_client, "storeuser")
        cookie = anonymous_client.get_cookie("wpms_session")
        anonymous_client.set_cookie("wpms_session", cookie.value[:-4] + "AAAA")
        assert anonymous_client.get(ME).status_code == 401


class TestCsrf:
    def test_login_without_csrf_token_rejected(self, anonymous_client, user):
        resp = anonymous_client.post(LOGIN, json={"username": "storeuser", "password": TEST_PASSWORD})
        assert resp.status_code == 400
        assert json_of(resp)["code"] == "CSRF_FAILED"

    def test_mutation_without_csrf_rejected_even_when_logged_in(self, client):
        client.environ_base.pop("HTTP_X_CSRFTOKEN")
        resp = client.post("/api/v1/vendors", json={"code": "V-CSRF", "company_name": "X", "address": "Y"})
        assert resp.status_code == 400
        assert json_of(resp)["code"] == "CSRF_FAILED"

    @pytest.mark.parametrize("method", ["put", "delete"])
    def test_put_and_delete_require_csrf(self, client, method):
        client.environ_base["HTTP_X_CSRFTOKEN"] = "forged-token"
        resp = getattr(client, method)("/api/v1/vendors/1", json={})
        assert resp.status_code == 400
        assert json_of(resp)["code"] == "CSRF_FAILED"

    def test_token_from_another_session_rejected(self, app, db, user):
        attacker = app.test_client()
        stolen = fetch_csrf(attacker)
        victim = app.test_client()
        api_login(victim, "storeuser")
        victim.environ_base["HTTP_X_CSRFTOKEN"] = stolen
        resp = victim.post("/api/v1/vendors", json={"code": "V1", "company_name": "X", "address": "Y"})
        assert resp.status_code == 400

    def test_pre_login_token_is_replaced_at_login(self, anonymous_client, user):
        old = fetch_csrf(anonymous_client)
        new = json_of(anonymous_client.post(
            LOGIN, json={"username": "storeuser", "password": TEST_PASSWORD}
        ))["data"]["csrf_token"]
        anonymous_client.environ_base["HTTP_X_CSRFTOKEN"] = old
        resp = anonymous_client.post("/api/v1/vendors", json={"code": "V1", "company_name": "X", "address": "Y"})
        assert resp.status_code == 400  # old token died with the old session
        anonymous_client.environ_base["HTTP_X_CSRFTOKEN"] = new
        resp = anonymous_client.post("/api/v1/vendors", json={"code": "V1", "company_name": "X", "address": "Y"})
        assert resp.status_code == 201

    def test_get_requests_do_not_need_csrf(self, client):
        client.environ_base.pop("HTTP_X_CSRFTOKEN")
        assert client.get("/api/v1/vendors").status_code == 200

    def test_anonymous_mutation_gets_401_before_csrf(self, anonymous_client):
        assert anonymous_client.post("/api/v1/vendors", json={}).status_code == 401


class TestRateLimiting:
    def test_failed_logins_per_username_limited(self, app, user):
        c = app.test_client()
        for _ in range(5):
            assert api_login(c, "storeuser", "Wrong-Password-1").status_code == 401
        resp = api_login(c, "storeuser", "Wrong-Password-1")
        assert resp.status_code == 429
        assert json_of(resp)["code"] == "RATE_LIMITED"
        # even the correct password is refused while locked
        assert api_login(c, "storeuser").status_code == 429

    def test_limit_is_per_username(self, app, db, user):
        make_user(db, "seconduser", ["FINANCE_OFFICER"])
        c = app.test_client()
        for _ in range(5):
            api_login(c, "storeuser", "Wrong-Password-1")
        assert api_login(c, "seconduser").status_code == 200

    def test_successful_logins_are_not_counted(self, app, user):
        c = app.test_client()
        for _ in range(8):
            assert api_login(c, "storeuser").status_code == 200

    def test_failed_logins_per_ip_limited(self, app):
        c = app.test_client()
        codes = [api_login(c, f"ghost{i}", "Wrong-Password-1").status_code for i in range(21)]
        assert codes[:20] == [401] * 20
        assert codes[20] == 429


class TestNoCredentialDisclosure:
    def test_responses_never_contain_password_or_hash(self, client, db):
        stored_hash = make_user(db, "visible", ["MERCHANDISER"]).password_hash
        bodies = [
            client.get(ME).get_data(as_text=True),
            api_login(client, "visible").get_data(as_text=True),
        ]
        for body in bodies:
            assert "password_hash" not in body
            assert TEST_PASSWORD not in body
            assert stored_hash not in body
            assert "scrypt:" not in body

    def test_session_cookie_does_not_contain_hash(self, anonymous_client, db):
        stored_hash = make_user(db, "cookieuser", ["MERCHANDISER"]).password_hash
        api_login(anonymous_client, "cookieuser")
        assert stored_hash not in anonymous_client.get_cookie("wpms_session").value
