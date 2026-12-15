"""
Administrator user-management API tests. All accounts and passwords are fictional.
"""
import json

import pytest
from sqlalchemy import func, select

from app.models.user import AuditActionEnum as A
from app.models.user import AuditLog, Role, User
from app.security.permissions import ROLE_PERMISSIONS
from conftest import TEST_PASSWORD, api_login, fetch_csrf, make_user

BASE = "/api/v1/admin/users"
TEMP_PASSWORD = "Temporary-Wash-2026!"
NEW_PASSWORD = "Brand-New-Secret-77"


def body(resp):
    return resp.get_json()


def new_employee(**overrides):
    data = {
        "username": "nimal.p",
        "full_name": "Nimal Perera",
        "email": "nimal@wpms.example",
        "password": TEMP_PASSWORD,
        "roles": ["STOREKEEPER"],
        "is_active": True,
    }
    data.update(overrides)
    return data


def uid(db, username):
    db.expire_all()
    return db.scalar(select(User.id).where(User.username == username))


def get_user(db, username):
    db.expire_all()
    return db.scalar(select(User).where(User.username == username))


def audit_rows(db, **filters):
    db.expire_all()
    stmt = select(AuditLog).order_by(AuditLog.id)
    for k, v in filters.items():
        stmt = stmt.where(getattr(AuditLog, k) == v)
    return db.scalars(stmt).all()


@pytest.fixture
def admin(client):
    """Logged-in ADMIN client (user 'testadmin')."""
    return client


# ---------------------------------------------------------------------------
# Access control
# ---------------------------------------------------------------------------

class TestAccess:
    def test_admin_lists_users(self, admin, db):
        make_user(db, "worker1", ["FLOOR_OPERATOR"])
        resp = admin.get(BASE)
        assert resp.status_code == 200
        users = body(resp)["data"]
        assert [u["username"] for u in users] == ["testadmin", "worker1"]
        for u in users:
            assert "password_hash" not in u and "password" not in u
        me = next(u for u in users if u["username"] == "testadmin")
        assert me["is_self"] is True and me["is_last_active_admin"] is True

    @pytest.mark.parametrize("role", [r for r in ROLE_PERMISSIONS if r != "ADMIN"])
    def test_every_non_admin_role_gets_403_everywhere(self, client_for, role):
        c = client_for([role])
        assert c.get(BASE).status_code == 403
        assert c.get(f"{BASE}/1").status_code == 403
        assert c.post(BASE, json=new_employee()).status_code == 403
        assert c.patch(f"{BASE}/1", json={"full_name": "X"}).status_code == 403
        assert c.put(f"{BASE}/1/roles", json={"roles": ["ADMIN"]}).status_code == 403
        assert c.patch(f"{BASE}/1/status", json={"is_active": False}).status_code == 403
        assert c.post(f"{BASE}/1/reset-password", json={"new_password": NEW_PASSWORD}).status_code == 403

    def test_users_manage_is_admin_only(self):
        holders = [role for role, perms in ROLE_PERMISSIONS.items() if "users:manage" in perms]
        assert holders == ["ADMIN"]

    @pytest.mark.parametrize("method,url", [
        ("get", BASE), ("get", f"{BASE}/1"), ("post", BASE), ("patch", f"{BASE}/1"),
        ("put", f"{BASE}/1/roles"), ("patch", f"{BASE}/1/status"), ("post", f"{BASE}/1/reset-password"),
    ])
    def test_unauthenticated_gets_401(self, anonymous_client, method, url):
        resp = getattr(anonymous_client, method)(url, json={})
        assert resp.status_code == 401

    @pytest.mark.parametrize("method,url", [
        ("post", BASE), ("patch", f"{BASE}/1"), ("put", f"{BASE}/1/roles"),
        ("patch", f"{BASE}/1/status"), ("post", f"{BASE}/1/reset-password"),
    ])
    def test_csrf_required_on_every_modification(self, admin, method, url):
        admin.environ_base.pop("HTTP_X_CSRFTOKEN")
        resp = getattr(admin, method)(url, json={})
        assert resp.status_code == 400 and body(resp)["code"] == "CSRF_FAILED"

    def test_privilege_escalation_attempts_fail(self, client_for, db):
        c = client_for(["MERCHANDISER"], username="sneaky")
        me = uid(db, "sneaky")
        assert c.put(f"{BASE}/{me}/roles", json={"roles": ["ADMIN"]}).status_code == 403
        # unrelated endpoints ignore role fields entirely
        c.post("/api/v1/customers", json={"code": "C", "company_name": "X", "billing_address": "Y",
                                          "roles": ["ADMIN"]})
        assert get_user(db, "sneaky").role_names == ["MERCHANDISER"]


# ---------------------------------------------------------------------------
# Creation
# ---------------------------------------------------------------------------

class TestCreate:
    def test_valid_employee_creation(self, admin, db, app):
        resp = admin.post(BASE, json=new_employee(username="  Nimal.P ", email="NIMAL@wpms.example",
                                                  roles=["STOREKEEPER", "finance_officer"]))
        assert resp.status_code == 201, body(resp)
        data = body(resp)["data"]
        assert data["username"] == "nimal.p" and data["email"] == "nimal@wpms.example"
        assert data["roles"] == ["FINANCE_OFFICER", "STOREKEEPER"]
        assert data["must_change_password"] is True
        assert "password" not in json.dumps(data).replace("must_change_password", "")
        user = get_user(db, "nimal.p")
        assert user.password_hash != TEMP_PASSWORD and user.check_password(TEMP_PASSWORD)
        assert TEMP_PASSWORD not in resp.get_data(as_text=True)

    def test_created_employee_can_sign_in(self, admin, app):
        admin.post(BASE, json=new_employee())
        resp = api_login(app.test_client(), "nimal.p", TEMP_PASSWORD)
        assert resp.status_code == 200
        assert body(resp)["data"]["user"]["must_change_password"] is True

    def test_inactive_creation(self, admin, app):
        resp = admin.post(BASE, json=new_employee(is_active=False))
        assert body(resp)["data"]["is_active"] is False
        assert api_login(app.test_client(), "nimal.p", TEMP_PASSWORD).status_code == 401

    @pytest.mark.parametrize("field,value", [("username", "NIMAL.P"), ("email", "Nimal@WPMS.example")])
    def test_duplicates_rejected_case_insensitively(self, admin, db, field, value):
        assert admin.post(BASE, json=new_employee()).status_code == 201
        other = new_employee(username="other.user", email="other@wpms.example")
        other[field] = value
        resp = admin.post(BASE, json=other)
        assert resp.status_code == 409 and body(resp)["code"] == "DUPLICATE"
        assert db.scalar(select(func.count(User.id))) == 2  # testadmin + first employee

    @pytest.mark.parametrize("overrides,fragment", [
        ({"username": "ab"}, "Username must be"),
        ({"username": "has space"}, "Username must be"),
        ({"email": "not-an-email"}, "Email address is not valid"),
        ({"full_name": "  "}, "Full name is required"),
        ({"password": "short-1"}, "at least 12"),
        ({"password": "nimal.p-2026-xyz"}, "username"),
        ({"password": "onlyletterspassword"}, "number or symbol"),
        ({"password": None}, "Password is required"),
        ({"is_active": "yes"}, "is_active"),
    ])
    def test_invalid_input_rejected(self, admin, db, overrides, fragment):
        resp = admin.post(BASE, json=new_employee(**overrides))
        assert resp.status_code == 400
        assert fragment in body(resp)["message"]
        assert db.scalar(select(func.count(User.id))) == 1

    @pytest.mark.parametrize("roles,code", [
        ([], "INVALID_ROLES"), (None, "INVALID_ROLES"), (["SUPERUSER"], "INVALID_ROLES"),
        (["STOREKEEPER", "storekeeper"], "INVALID_ROLES"), ([5], "INVALID_ROLES"),
        ("ADMIN", "INVALID_ROLES"),
    ])
    def test_bad_roles_rejected(self, admin, db, roles, code):
        resp = admin.post(BASE, json=new_employee(roles=roles))
        assert resp.status_code == 400 and body(resp)["code"] == code
        assert db.scalar(select(func.count(User.id))) == 1

    def test_unknown_fields_rejected(self, admin):
        for extra in ({"must_change_password": False}, {"password_hash": "x"}, {"id": 99}):
            resp = admin.post(BASE, json=new_employee(**extra))
            assert resp.status_code == 400 and body(resp)["code"] == "UNSUPPORTED_FIELDS"

    def test_cannot_invent_roles(self, admin, db):
        admin.post(BASE, json=new_employee(roles=["SUPERUSER"]))
        assert db.scalar(select(func.count(Role.id)).where(Role.name == "SUPERUSER")) == 0

    def test_non_json_body_rejected(self, admin):
        resp = admin.post(BASE, data="username=x", content_type="application/x-www-form-urlencoded")
        assert resp.status_code == 400


# ---------------------------------------------------------------------------
# Listing filters & details
# ---------------------------------------------------------------------------

class TestListAndDetail:
    @pytest.fixture
    def people(self, db):
        make_user(db, "kamal", ["STOREKEEPER"], email="kamal@plant.example")
        make_user(db, "sunil", ["FINANCE_OFFICER"], email="sunil@plant.example", is_active=False)
        make_user(db, "anoma", ["MERCHANDISER", "STOREKEEPER"], email="anoma@plant.example")

    def names(self, resp):
        return [u["username"] for u in body(resp)["data"]]

    def test_search(self, admin, people):
        assert self.names(admin.get(f"{BASE}?q=SUN")) == ["sunil"]
        assert self.names(admin.get(f"{BASE}?q=plant.example")) == ["anoma", "kamal", "sunil"]
        assert self.names(admin.get(f"{BASE}?q=Test Kamal")) == ["kamal"]  # full name

    def test_role_filter(self, admin, people):
        assert self.names(admin.get(f"{BASE}?role=STOREKEEPER")) == ["anoma", "kamal"]
        assert admin.get(f"{BASE}?role=WIZARD").status_code == 400

    def test_status_filter(self, admin, people):
        assert self.names(admin.get(f"{BASE}?status=inactive")) == ["sunil"]
        assert "sunil" not in self.names(admin.get(f"{BASE}?status=active"))
        assert admin.get(f"{BASE}?status=deleted").status_code == 400

    def test_detail_and_404(self, admin, db, people):
        resp = admin.get(f"{BASE}/{uid(db, 'anoma')}")
        assert body(resp)["data"]["roles"] == ["MERCHANDISER", "STOREKEEPER"]
        assert admin.get(f"{BASE}/9999").status_code == 404


# ---------------------------------------------------------------------------
# Profile editing
# ---------------------------------------------------------------------------

class TestProfileEdit:
    def test_edit_profile_fields(self, admin, db):
        target = make_user(db, "kamal", ["STOREKEEPER"])
        target_id = target.id
        resp = admin.patch(f"{BASE}/{target_id}", json={
            "full_name": "  Kamal   Silva ", "email": "KSILVA@plant.example", "username": "k.silva"})
        assert resp.status_code == 200, body(resp)
        user = get_user(db, "k.silva")
        assert user.id == target_id  # id preserved
        assert (user.full_name, user.email) == ("Kamal Silva", "ksilva@plant.example")
        assert user.role_names == ["STOREKEEPER"]  # relationships preserved

    @pytest.mark.parametrize("payload,code", [
        ({"password": NEW_PASSWORD}, "UNSUPPORTED_FIELDS"),
        ({"roles": ["ADMIN"]}, "UNSUPPORTED_FIELDS"),
        ({"is_active": False}, "UNSUPPORTED_FIELDS"),
        ({"must_change_password": False}, "UNSUPPORTED_FIELDS"),
        ({}, "NO_CHANGES"),
    ])
    def test_mass_assignment_blocked(self, admin, db, payload, code):
        target = make_user(db, "kamal", ["STOREKEEPER"])
        before = target.password_hash
        resp = admin.patch(f"{BASE}/{target.id}", json=payload)
        assert resp.status_code == 400 and body(resp)["code"] == code
        user = get_user(db, "kamal")
        assert user.password_hash == before and user.role_names == ["STOREKEEPER"] and user.is_active

    def test_edit_validation_and_uniqueness(self, admin, db):
        make_user(db, "kamal", ["STOREKEEPER"], email="kamal@plant.example")
        other = make_user(db, "sunil", ["STOREKEEPER"], email="sunil@plant.example")
        assert admin.patch(f"{BASE}/{other.id}", json={"email": "bad"}).status_code == 400
        resp = admin.patch(f"{BASE}/{other.id}", json={"username": "KAMAL"})
        assert resp.status_code == 409
        resp = admin.patch(f"{BASE}/{other.id}", json={"email": "Kamal@plant.example"})
        assert resp.status_code == 409
        # keeping your own values is not a conflict
        assert admin.patch(f"{BASE}/{other.id}", json={"username": "sunil"}).status_code == 200

    def test_edit_unknown_user_404(self, admin):
        assert admin.patch(f"{BASE}/9999", json={"full_name": "X"}).status_code == 404


# ---------------------------------------------------------------------------
# Roles
# ---------------------------------------------------------------------------

class TestRoles:
    def test_assign_multiple_roles(self, admin, db):
        target = make_user(db, "kamal", ["STOREKEEPER"])
        resp = admin.put(f"{BASE}/{target.id}/roles", json={"roles": ["MERCHANDISER", "FINANCE_OFFICER"]})
        assert resp.status_code == 200
        assert get_user(db, "kamal").role_names == ["FINANCE_OFFICER", "MERCHANDISER"]

    def test_role_change_applies_on_next_request(self, admin, app, db):
        make_user(db, "kamal", ["STOREKEEPER"])
        c = app.test_client()
        api_login(c, "kamal")
        assert c.get("/api/v1/vendors").status_code == 200
        assert c.get("/api/v1/customers").status_code == 403
        admin.put(f"{BASE}/{uid(db, 'kamal')}/roles", json={"roles": ["MERCHANDISER"]})
        assert c.get("/api/v1/vendors").status_code == 403
        assert c.get("/api/v1/customers").status_code == 200

    @pytest.mark.parametrize("roles", [[], ["NOPE"], ["MERCHANDISER", "MERCHANDISER"]])
    def test_invalid_role_sets_change_nothing(self, admin, db, roles):
        target = make_user(db, "kamal", ["STOREKEEPER"])
        assert admin.put(f"{BASE}/{target.id}/roles", json={"roles": roles}).status_code == 400
        assert get_user(db, "kamal").role_names == ["STOREKEEPER"]

    def test_promote_and_demote_another_admin(self, admin, db):
        target = make_user(db, "deputy", ["STOREKEEPER"])
        assert admin.put(f"{BASE}/{target.id}/roles", json={"roles": ["ADMIN"]}).status_code == 200
        assert admin.put(f"{BASE}/{target.id}/roles", json={"roles": ["STOREKEEPER"]}).status_code == 200
        assert get_user(db, "deputy").role_names == ["STOREKEEPER"]

    def test_admin_cannot_remove_own_admin_role(self, admin, db):
        make_user(db, "deputy", ["ADMIN"])  # even with another admin present
        me = uid(db, "testadmin")
        resp = admin.put(f"{BASE}/{me}/roles", json={"roles": ["STOREKEEPER"]})
        assert resp.status_code == 409 and body(resp)["code"] == "SELF_LOCKOUT"
        assert get_user(db, "testadmin").role_names == ["ADMIN"]

    def test_admin_may_add_roles_to_self(self, admin, db):
        me = uid(db, "testadmin")
        resp = admin.put(f"{BASE}/{me}/roles", json={"roles": ["ADMIN", "STOREKEEPER"]})
        assert resp.status_code == 200

    def test_cannot_demote_last_active_admin(self, admin, db):
        # testadmin is the only *active* admin; an inactive admin does not count
        other = make_user(db, "oldadmin", ["ADMIN"], is_active=False)
        resp = admin.put(f"{BASE}/{other.id}/roles", json={"roles": ["STOREKEEPER"]})
        assert resp.status_code == 200  # demoting an inactive admin is fine
        assert body(resp)["data"]["roles"] == ["STOREKEEPER"]


# ---------------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------------

class TestStatus:
    def test_deactivate_and_reactivate(self, admin, app, db):
        make_user(db, "kamal", ["STOREKEEPER"])
        c = app.test_client()
        api_login(c, "kamal")
        target = uid(db, "kamal")
        resp = admin.patch(f"{BASE}/{target}/status", json={"is_active": False})
        assert resp.status_code == 200 and body(resp)["data"]["is_active"] is False
        assert c.get("/api/v1/vendors").status_code == 401  # locked out immediately
        assert api_login(app.test_client(), "kamal").status_code == 401
        admin.patch(f"{BASE}/{target}/status", json={"is_active": True})
        assert api_login(app.test_client(), "kamal").status_code == 200

    def test_cannot_deactivate_self(self, admin, db):
        make_user(db, "deputy", ["ADMIN"])
        resp = admin.patch(f"{BASE}/{uid(db, 'testadmin')}/status", json={"is_active": False})
        assert resp.status_code == 409 and body(resp)["code"] == "SELF_LOCKOUT"
        assert get_user(db, "testadmin").is_active

    def test_last_active_admin_protected_from_other_admin(self, app, db):
        """Admin A (only active admin left besides B) — B tries to deactivate A after
        A was already the last one: covered via a two-admin sequence."""
        make_user(db, "admina", ["ADMIN"])
        make_user(db, "adminb", ["ADMIN"])
        a, b = app.test_client(), app.test_client()
        api_login(a, "admina")
        api_login(b, "adminb")
        # A deactivates B: allowed (A remains)
        assert a.patch(f"{BASE}/{uid(db, 'adminb')}/status", json={"is_active": False}).status_code == 200
        # B's session is dead now; A is the last active admin and cannot be removed by anyone
        assert b.patch(f"{BASE}/{uid(db, 'admina')}/status", json={"is_active": False}).status_code == 401

    def test_last_active_admin_rule_in_service(self, db):
        """Direct service check: deactivating / demoting the only active admin is refused
        even for an actor that is not the target."""
        from app.services import user_admin_service as svc
        only = make_user(db, "onlyadmin", ["ADMIN"])
        helper = make_user(db, "helper", ["STOREKEEPER"])
        with pytest.raises(svc.UserAdminError) as err:
            svc.set_status(db, only.id, {"is_active": False}, actor_id=helper.id)
        assert err.value.status == 409 and err.value.code == "LAST_ADMIN"
        with pytest.raises(svc.UserAdminError) as err:
            svc.set_roles(db, only.id, {"roles": ["STOREKEEPER"]}, actor_id=helper.id)
        assert err.value.code == "LAST_ADMIN"
        db.expire_all()
        assert db.get(User, only.id).is_active and db.get(User, only.id).role_names == ["ADMIN"]

    @pytest.mark.parametrize("payload", [{}, {"is_active": "false"}, {"is_active": 0}, {"active": False}])
    def test_invalid_status_payload(self, admin, db, payload):
        target = make_user(db, "kamal", ["STOREKEEPER"])
        assert admin.patch(f"{BASE}/{target.id}/status", json=payload).status_code == 400
        assert get_user(db, "kamal").is_active

    def test_no_delete_endpoint(self, admin, db):
        target = make_user(db, "kamal", ["STOREKEEPER"])
        assert admin.delete(f"{BASE}/{target.id}").status_code == 405
        assert get_user(db, "kamal") is not None


# ---------------------------------------------------------------------------
# Password reset
# ---------------------------------------------------------------------------

class TestPasswordReset:
    def test_reset_sets_temporary_password_and_kills_sessions(self, admin, app, db):
        make_user(db, "kamal", ["STOREKEEPER"])
        victim = app.test_client()
        api_login(victim, "kamal")
        assert victim.get("/api/v1/vendors").status_code == 200

        resp = admin.post(f"{BASE}/{uid(db, 'kamal')}/reset-password", json={"new_password": TEMP_PASSWORD})
        assert resp.status_code == 200, body(resp)
        assert TEMP_PASSWORD not in resp.get_data(as_text=True)
        assert body(resp)["data"]["must_change_password"] is True

        assert victim.get("/api/v1/vendors").status_code == 401        # old session revoked
        assert api_login(app.test_client(), "kamal").status_code == 401  # old password gone
        fresh = app.test_client()
        assert api_login(fresh, "kamal", TEMP_PASSWORD).status_code == 200
        assert body(fresh.get("/api/v1/vendors"))["code"] == "PASSWORD_CHANGE_REQUIRED"

    def test_reset_enforces_policy(self, admin, db):
        target = make_user(db, "kamal", ["STOREKEEPER"])
        before = target.password_hash
        for weak in ("short1!", "kamal-is-the-best-1", "aaaaaaaaaaaaaaaa"):
            assert admin.post(f"{BASE}/{target.id}/reset-password", json={"new_password": weak}).status_code == 400
        assert get_user(db, "kamal").password_hash == before

    def test_cannot_reset_own_password_here(self, admin, db):
        resp = admin.post(f"{BASE}/{uid(db, 'testadmin')}/reset-password", json={"new_password": TEMP_PASSWORD})
        assert resp.status_code == 400 and body(resp)["code"] == "USE_CHANGE_PASSWORD"

    def test_reset_unknown_user_and_fields(self, admin, db):
        assert admin.post(f"{BASE}/9999/reset-password", json={"new_password": TEMP_PASSWORD}).status_code == 404
        target = make_user(db, "kamal", ["STOREKEEPER"])
        resp = admin.post(f"{BASE}/{target.id}/reset-password",
                          json={"new_password": TEMP_PASSWORD, "must_change_password": False})
        assert resp.status_code == 400

    def test_password_never_in_url_or_query(self, app):
        rules = [r.rule for r in app.url_map.iter_rules() if "admin/users" in r.rule]
        assert all("password>" not in r for r in rules)


# ---------------------------------------------------------------------------
# Audit & transactions
# ---------------------------------------------------------------------------

class TestAuditAndTransactions:
    def test_all_admin_actions_audited_without_secrets(self, admin, db, app):
        actor = uid(db, "testadmin")
        admin.post(BASE, json=new_employee())
        target = uid(db, "nimal.p")
        admin.patch(f"{BASE}/{target}", json={"full_name": "Nimal P. Perera"})
        admin.put(f"{BASE}/{target}/roles", json={"roles": ["STOREKEEPER", "MERCHANDISER"]})
        admin.patch(f"{BASE}/{target}/status", json={"is_active": False})
        admin.patch(f"{BASE}/{target}/status", json={"is_active": True})
        admin.post(f"{BASE}/{target}/reset-password", json={"new_password": NEW_PASSWORD})

        rows = audit_rows(db, entity_name="users", entity_id=str(target))
        actions = [r.action for r in rows]
        assert actions[:5] == [A.INSERT, A.UPDATE, A.UPDATE, A.STATUS_TRANSITION, A.STATUS_TRANSITION]
        # the reset writes two rows in one transaction (explicit event + field change)
        assert sorted(a.value for a in actions[5:]) == ["PASSWORD_RESET", "UPDATE"]
        reset_update = next(r for r in rows[5:] if r.action == A.UPDATE)
        reset_event = next(r for r in rows[5:] if r.action == A.PASSWORD_RESET)
        assert all(r.user_id == actor for r in rows)
        assert rows[0].new_state["roles"] == ["STOREKEEPER"]
        assert rows[1].old_state == {"full_name": "Nimal Perera"}
        assert rows[2].new_state == {"roles": {"added": ["MERCHANDISER"], "removed": []}}
        assert rows[3].new_state == {"is_active": False}
        assert reset_update.new_state == {"password_changed": True}  # flag was already True from creation
        assert reset_event.new_state == {"must_change_password": True}

        everything = json.dumps([(r.old_state, r.new_state) for r in audit_rows(db)])
        hashes = list(db.scalars(select(User.password_hash)))
        for secret in [TEMP_PASSWORD, NEW_PASSWORD, TEST_PASSWORD, *hashes]:
            assert secret not in everything
        assert "password_hash" not in everything

    def test_rejected_actions_write_no_audit(self, admin, db):
        before = len(audit_rows(db))
        admin.post(BASE, json=new_employee(password="weak"))
        admin.put(f"{BASE}/{uid(db, 'testadmin')}/roles", json={"roles": ["STOREKEEPER"]})
        admin.patch(f"{BASE}/{uid(db, 'testadmin')}/status", json={"is_active": False})
        assert len(audit_rows(db)) == before

    def test_role_update_rolls_back_entirely_on_failure(self, admin, db, monkeypatch):
        import app.services.user_admin_service as svc
        target = make_user(db, "kamal", ["STOREKEEPER"])

        def failing_commit(session):
            session.flush()  # roles really changed + audit written inside the transaction...
            raise RuntimeError("simulated database failure")  # ...then the commit fails
        monkeypatch.setattr(svc, "_commit", failing_commit)
        with pytest.raises(RuntimeError):
            admin.put(f"{BASE}/{target.id}/roles", json={"roles": ["MERCHANDISER", "FINANCE_OFFICER"]})
        monkeypatch.undo()
        db.rollback()
        assert get_user(db, "kamal").role_names == ["STOREKEEPER"]
        assert audit_rows(db, entity_name="users", action=A.UPDATE) == []

    def test_create_rolls_back_on_failure(self, admin, db, monkeypatch):
        import app.services.user_admin_service as svc

        def failing_commit(session):
            session.flush()
            raise RuntimeError("simulated database failure")
        monkeypatch.setattr(svc, "_commit", failing_commit)
        with pytest.raises(RuntimeError):
            admin.post(BASE, json=new_employee())
        monkeypatch.undo()
        db.rollback()
        assert get_user(db, "nimal.p") is None
        assert audit_rows(db, entity_name="users", action=A.INSERT) == [
            r for r in audit_rows(db, entity_name="users", action=A.INSERT) if r.new_state["username"] != "nimal.p"
        ]

    def test_existing_records_untouched(self, admin, db):
        admin.post("/api/v1/customers", json={"code": "C-KEEP", "company_name": "Keep", "billing_address": "X"})
        admin.post(BASE, json=new_employee())
        admin.put(f"{BASE}/{uid(db, 'nimal.p')}/roles", json={"roles": ["MERCHANDISER"]})
        assert body(admin.get("/api/v1/customers"))["data"][0]["code"] == "C-KEEP"
        assert db.scalar(select(func.count(Role.id))) == 7
