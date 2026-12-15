"""First-login (temporary password) and self-service password change tests."""
import json

import pytest
from sqlalchemy import select

from app.models.user import AuditActionEnum as A
from app.models.user import AuditLog, User
from app.security.permissions import AUTH_TIME_KEY
from conftest import TEST_PASSWORD, api_login, fetch_csrf, make_user

CHANGE = "/api/v1/auth/change-password"
TEMP = "Temporary-Wash-2026!"
FINAL = "My-Own-Strong-Pass-42"


@pytest.fixture
def temp_user(db):
    """Employee holding an administrator-issued temporary password."""
    user = make_user(db, "kamal", ["STOREKEEPER"], password=TEMP)
    user.must_change_password = True
    db.commit()
    return user


@pytest.fixture
def temp_client(app, temp_user):
    c = app.test_client()
    resp = api_login(c, "kamal", TEMP)
    assert resp.status_code == 200
    assert resp.get_json()["data"]["user"]["must_change_password"] is True
    return c


def fresh(db, username="kamal"):
    db.expire_all()
    return db.scalar(select(User).where(User.username == username))


class TestRestrictedUntilChanged:
    @pytest.mark.parametrize("method,url", [
        ("get", "/api/v1/vendors"), ("get", "/api/v1/chemicals"), ("post", "/api/v1/vendors"),
        ("get", "/api/v1/customers"), ("get", "/api/v1/admin/users"),
    ])
    def test_business_api_blocked(self, temp_client, method, url):
        resp = getattr(temp_client, method)(url, json={})
        assert resp.status_code == 403
        assert resp.get_json()["code"] == "PASSWORD_CHANGE_REQUIRED"

    def test_allowed_endpoints_still_work(self, temp_client):
        assert temp_client.get("/api/v1/auth/me").status_code == 200
        assert temp_client.get("/api/v1/auth/csrf").status_code == 200
        assert temp_client.get("/api/v1/health").status_code == 200
        assert temp_client.post("/api/v1/auth/logout").status_code == 200

    def test_admin_with_temporary_password_is_also_blocked(self, app, db):
        u = make_user(db, "tempadmin", ["ADMIN"], password=TEMP)
        u.must_change_password = True
        db.commit()
        c = app.test_client()
        api_login(c, "tempadmin", TEMP)
        assert c.get("/api/v1/admin/users").get_json()["code"] == "PASSWORD_CHANGE_REQUIRED"


class TestChangePassword:
    def test_successful_change_unlocks_account(self, temp_client, db, app):
        resp = temp_client.post(CHANGE, json={"current_password": TEMP, "new_password": FINAL})
        assert resp.status_code == 200, resp.get_json()
        data = resp.get_json()["data"]
        assert data["user"]["must_change_password"] is False
        assert data["csrf_token"]
        assert TEMP not in resp.get_data(as_text=True) and FINAL not in resp.get_data(as_text=True)

        # session re-issued: the same client keeps working with the NEW csrf token
        temp_client.environ_base["HTTP_X_CSRFTOKEN"] = data["csrf_token"]
        assert temp_client.get("/api/v1/vendors").status_code == 200
        assert temp_client.post("/api/v1/vendors", json={}).status_code == 400  # reaches validation

        user = fresh(db)
        assert user.must_change_password is False and user.check_password(FINAL)
        assert api_login(app.test_client(), "kamal", TEMP).status_code == 401
        assert api_login(app.test_client(), "kamal", FINAL).status_code == 200

    def test_other_sessions_are_revoked_by_the_change(self, temp_client, app):
        other = app.test_client()
        api_login(other, "kamal", TEMP)
        temp_client.post(CHANGE, json={"current_password": TEMP, "new_password": FINAL})
        assert other.get("/api/v1/auth/me").status_code == 401

    def test_absolute_session_lifetime_preserved(self, temp_client):
        with temp_client.session_transaction() as s:
            started = s[AUTH_TIME_KEY]
        temp_client.post(CHANGE, json={"current_password": TEMP, "new_password": FINAL})
        with temp_client.session_transaction() as s:
            assert s[AUTH_TIME_KEY] == started

    def test_wrong_current_password(self, temp_client, db):
        resp = temp_client.post(CHANGE, json={"current_password": "Not-The-Temp-1", "new_password": FINAL})
        assert resp.status_code == 400 and resp.get_json()["code"] == "INVALID_CURRENT_PASSWORD"
        assert fresh(db).must_change_password is True

    @pytest.mark.parametrize("new,fragment", [
        ("short-1", "at least 12"),
        ("kamal-likes-wash-1", "username"),
        (TEMP, "different from the current"),
    ])
    def test_policy_enforced(self, temp_client, db, new, fragment):
        resp = temp_client.post(CHANGE, json={"current_password": TEMP, "new_password": new})
        assert resp.status_code == 400 and fragment in resp.get_json()["message"]
        assert fresh(db).must_change_password is True and fresh(db).check_password(TEMP)

    @pytest.mark.parametrize("payload", [{}, {"current_password": TEMP}, {"new_password": FINAL},
                                         {"current_password": TEMP, "new_password": FINAL, "roles": ["ADMIN"]}])
    def test_malformed_requests(self, temp_client, payload):
        assert temp_client.post(CHANGE, json=payload).status_code == 400

    def test_requires_csrf(self, temp_client):
        temp_client.environ_base.pop("HTTP_X_CSRFTOKEN")
        resp = temp_client.post(CHANGE, json={"current_password": TEMP, "new_password": FINAL})
        assert resp.status_code == 400 and resp.get_json()["code"] == "CSRF_FAILED"

    def test_requires_authentication(self, anonymous_client):
        fetch_csrf(anonymous_client)
        resp = anonymous_client.post(CHANGE, json={"current_password": TEMP, "new_password": FINAL})
        assert resp.status_code == 401

    def test_wrong_current_password_is_rate_limited(self, temp_client):
        for _ in range(5):
            temp_client.post(CHANGE, json={"current_password": "Wrong-Guess-123", "new_password": FINAL})
        resp = temp_client.post(CHANGE, json={"current_password": TEMP, "new_password": FINAL})
        assert resp.status_code == 429

    def test_regular_user_can_change_password_too(self, client_for, db):
        c = client_for(["FINANCE_OFFICER"], username="fin")
        resp = c.post(CHANGE, json={"current_password": TEST_PASSWORD, "new_password": FINAL})
        assert resp.status_code == 200
        assert fresh(db, "fin").check_password(FINAL)

    def test_change_is_audited_without_passwords(self, temp_client, db):
        temp_client.post(CHANGE, json={"current_password": TEMP, "new_password": FINAL})
        user = fresh(db)
        db.expire_all()
        (event,) = db.scalars(select(AuditLog).where(AuditLog.action == A.PASSWORD_CHANGED)).all()
        assert event.user_id == user.id and event.entity_id == str(user.id)
        assert event.new_state == {"must_change_password": False}
        everything = json.dumps([(r.old_state, r.new_state) for r in db.scalars(select(AuditLog))])
        for secret in (TEMP, FINAL, user.password_hash):
            assert secret not in everything
