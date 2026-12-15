"""
Self-service password change (Step 8.73) and session / revocation review.

The first-login (temporary password) flow is covered in
test_password_change.py; these tests cover users whose temporary-password
flag is already cleared, plus cookie, revocation and audit behaviour.
All accounts and passwords are fictional.
"""
import json

import pytest
from sqlalchemy import select

from app.models.user import AuditActionEnum as A
from app.models.user import AuditLog, User
from app.security.permissions import ROLE_PERMISSIONS
from conftest import TEST_PASSWORD, api_login, fetch_csrf, make_user

CHANGE = "/api/v1/auth/change-password"
ME = "/api/v1/auth/me"
NEW = "Fresh-Secure-Phrase-31"


def fresh(db, username):
    db.expire_all()
    return db.scalar(select(User).where(User.username == username))


def change(client, current=TEST_PASSWORD, new=NEW, confirm=None, **extra):
    payload = {"current_password": current, "new_password": new, **extra}
    if confirm is not None:
        payload["confirm_new_password"] = confirm
    return client.post(CHANGE, json=payload)


class TestSelfServiceChange:
    @pytest.mark.parametrize("role", sorted(ROLE_PERMISSIONS))
    def test_every_role_can_change_own_password(self, client_for, db, role):
        c = client_for([role], username="member")
        resp = change(c, confirm=NEW)
        assert resp.status_code == 200, resp.get_json()
        assert fresh(db, "member").check_password(NEW)
        assert c.get(ME).status_code == 200  # current session stays valid

    def test_flag_stays_false_for_normal_users(self, client_for, db):
        c = client_for(["STOREKEEPER"], username="member")
        data = change(c).get_json()["data"]
        assert data["user"]["must_change_password"] is False
        assert fresh(db, "member").must_change_password is False

    def test_current_session_reissued_with_new_csrf_token(self, client_for):
        c = client_for(["STOREKEEPER"], username="member")
        old_token = c.environ_base["HTTP_X_CSRFTOKEN"]
        new_token = change(c).get_json()["data"]["csrf_token"]
        assert new_token and new_token != old_token
        c.environ_base["HTTP_X_CSRFTOKEN"] = old_token
        assert c.post("/api/v1/vendors", json={}).status_code == 400  # old token rejected (CSRF)
        c.environ_base["HTTP_X_CSRFTOKEN"] = new_token
        assert c.post("/api/v1/vendors", json={}).status_code == 400  # reaches validation
        assert c.post("/api/v1/vendors", json={}).get_json().get("code") != "CSRF_FAILED"

    def test_other_sessions_revoked(self, client_for, app):
        c = client_for(["STOREKEEPER"], username="member")
        laptop = app.test_client()
        api_login(laptop, "member")
        assert laptop.get(ME).status_code == 200
        change(c)
        assert laptop.get(ME).status_code == 401
        assert laptop.get("/api/v1/vendors").status_code == 401

    def test_replaying_the_previous_cookie_is_rejected(self, client_for, app):
        c = client_for(["STOREKEEPER"], username="member")
        stolen = c.get_cookie("wpms_session").value
        change(c)
        attacker = app.test_client()
        attacker.set_cookie("wpms_session", stolen)
        assert attacker.get(ME).status_code == 401

    def test_old_password_stops_working_new_one_works(self, client_for, app):
        c = client_for(["STOREKEEPER"], username="member")
        change(c)
        assert api_login(app.test_client(), "member", TEST_PASSWORD).status_code == 401
        assert api_login(app.test_client(), "member", NEW).status_code == 200

    def test_admin_can_change_own_password(self, client, db):
        assert change(client).status_code == 200
        assert fresh(db, "testadmin").check_password(NEW)
        assert client.get("/api/v1/admin/users").status_code == 200


class TestValidation:
    @pytest.fixture
    def member(self, client_for):
        return client_for(["FLOOR_OPERATOR"], username="member")

    def test_wrong_current_password(self, member, db):
        resp = change(member, current="Not-My-Password-1")
        assert resp.status_code == 400 and resp.get_json()["code"] == "INVALID_CURRENT_PASSWORD"
        assert fresh(db, "member").check_password(TEST_PASSWORD)

    @pytest.mark.parametrize("new,fragment", [
        ("Short-1", "at least 12"),
        ("aaaaaaaaaaaaaaaa", "4 different"),
        ("member-wants-this-1", "username"),
        ("onlylettersinhere", "number or symbol"),
        (TEST_PASSWORD, "different from the current"),
    ])
    def test_policy_and_reuse(self, member, db, new, fragment):
        resp = change(member, new=new)
        assert resp.status_code == 400 and fragment in resp.get_json()["message"]
        assert fresh(db, "member").check_password(TEST_PASSWORD)

    def test_email_name_not_allowed(self, app, db):
        make_user(db, "plain", ["FLOOR_OPERATOR"], email="washmaster@plant.example")
        c = app.test_client()
        api_login(c, "plain")
        resp = change(c, new="WashMaster-2026-ok")
        assert resp.status_code == 400 and "email" in resp.get_json()["message"]

    def test_confirmation_mismatch(self, member, db):
        resp = change(member, confirm=NEW + "x")
        assert resp.status_code == 400 and resp.get_json()["code"] == "PASSWORD_MISMATCH"
        assert fresh(db, "member").check_password(TEST_PASSWORD)

    @pytest.mark.parametrize("extra", [{"user_id": 1}, {"username": "testadmin"}, {"id": 1}])
    def test_cannot_target_another_account(self, member, client, db, extra):
        resp = change(member, **extra)
        assert resp.status_code == 400 and resp.get_json()["code"] == "UNSUPPORTED_FIELDS"
        assert fresh(db, "testadmin").check_password(TEST_PASSWORD)

    def test_unauthenticated(self, anonymous_client):
        fetch_csrf(anonymous_client)
        assert change(anonymous_client).status_code == 401

    def test_csrf_required(self, member):
        member.environ_base.pop("HTTP_X_CSRFTOKEN")
        resp = change(member)
        assert resp.status_code == 400 and resp.get_json()["code"] == "CSRF_FAILED"

    def test_deactivated_mid_session(self, member, db):
        fresh(db, "member").is_active = False
        db.commit()
        assert change(member).status_code == 401
        assert fresh(db, "member").check_password(TEST_PASSWORD)

    def test_inactive_check_in_service(self, db):
        from app.services import user_admin_service as svc
        u = make_user(db, "sleeper", ["FLOOR_OPERATOR"], is_active=False)
        with pytest.raises(svc.UserAdminError) as err:
            svc.change_own_password(db, u.id, {"current_password": TEST_PASSWORD, "new_password": NEW})
        assert err.value.status == 403 and err.value.code == "ACCOUNT_INACTIVE"

    def test_rate_limited_after_repeated_wrong_current_password(self, member):
        for _ in range(5):
            assert change(member, current="Wrong-Guess-123").status_code == 400
        assert change(member).status_code == 429
        # successful/other failures do not count towards the limit for a fresh user

    def test_policy_failures_do_not_consume_rate_limit(self, member):
        for _ in range(6):
            assert change(member, new="weak").status_code == 400
        assert change(member).status_code == 200


class TestAuditAndSecrets:
    def test_password_change_audited(self, client_for, db):
        c = client_for(["MERCHANDISER"], username="member")
        change(c)
        user = fresh(db, "member")
        db.expire_all()
        (event,) = db.scalars(select(AuditLog).where(AuditLog.action == A.PASSWORD_CHANGED)).all()
        assert event.user_id == user.id and event.entity_name == "users" and event.entity_id == str(user.id)
        assert event.timestamp is not None and event.ip_address

    def test_nothing_sensitive_in_responses_or_audit(self, client_for, db, app):
        c = client_for(["MERCHANDISER"], username="member")
        resp = change(c, confirm=NEW)
        body = resp.get_data(as_text=True)
        assert NEW not in body and TEST_PASSWORD not in body and "password_hash" not in body
        change(c, current="Wrong-Guess-123", new="Another-Phrase-88")
        user = fresh(db, "member")
        rows = db.scalars(select(AuditLog)).all()
        everything = json.dumps([(r.old_state, r.new_state) for r in rows])
        for secret in (NEW, TEST_PASSWORD, "Wrong-Guess-123", "Another-Phrase-88", user.password_hash,
                       c.get_cookie("wpms_session").value, c.environ_base["HTTP_X_CSRFTOKEN"],
                       app.config["SECRET_KEY"]):
            assert secret not in everything


class TestSessionAndCookieReview:
    def test_logout_leaves_no_authentication_in_cookie(self, client_for):
        c = client_for(["FINANCE_OFFICER"], username="member")
        c.post("/api/v1/auth/logout")
        with c.session_transaction() as s:
            assert "_user_id" not in s and "_wpms_auth_at" not in s
        assert c.get(ME).status_code == 401

    def test_cookie_flags(self, app, db):
        make_user(db, "member", ["FINANCE_OFFICER"])
        c = app.test_client()
        resp = api_login(c, "member")
        cookie = next(h for h in resp.headers.getlist("Set-Cookie") if h.startswith("wpms_session="))
        assert "HttpOnly" in cookie and "SameSite=Lax" in cookie and "Path=/" in cookie
        assert "Secure" not in cookie  # local HTTP development; ProductionConfig sets Secure

    def test_password_change_cookie_keeps_flags(self, client_for):
        c = client_for(["FINANCE_OFFICER"], username="member")
        resp = change(c)
        cookie = next(h for h in resp.headers.getlist("Set-Cookie") if h.startswith("wpms_session="))
        assert "HttpOnly" in cookie and "SameSite=Lax" in cookie

    def test_deactivation_revokes_and_blocks_login(self, client, app, db):
        make_user(db, "member", ["FINANCE_OFFICER"])
        c = app.test_client()
        api_login(c, "member")
        target = fresh(db, "member").id
        assert client.patch(f"/api/v1/admin/users/{target}/status", json={"is_active": False}).status_code == 200
        resp = c.get("/api/v1/customers")
        assert resp.status_code == 401 and resp.get_json()["code"] == "AUTH_REQUIRED"  # not a password page
        assert api_login(app.test_client(), "member").status_code == 401

    def test_admin_reset_then_target_must_change(self, client, app, db):
        make_user(db, "member", ["FINANCE_OFFICER"])
        c = app.test_client()
        api_login(c, "member")
        target = fresh(db, "member").id
        temp = "Temporary-Wash-2026!"
        assert client.post(f"/api/v1/admin/users/{target}/reset-password",
                           json={"new_password": temp}).status_code == 200
        assert c.get(ME).status_code == 401  # existing session revoked
        t = app.test_client()
        api_login(t, "member", temp)
        assert t.get("/api/v1/customers").get_json()["code"] == "PASSWORD_CHANGE_REQUIRED"
        db.expire_all()
        event = db.scalar(select(AuditLog).where(AuditLog.action == A.PASSWORD_RESET))
        assert event.user_id == fresh(db, "testadmin").id and event.entity_id == str(target)
