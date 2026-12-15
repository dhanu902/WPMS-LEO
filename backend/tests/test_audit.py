"""Audit logging tests (authentication events, business CRUD, sanitisation, atomicity)."""
import json

import pytest
from sqlalchemy import func, select

import app.audit as audit_module
from app.models.customer import Customer
from app.models.user import AuditActionEnum as A
from app.models.user import AuditLog, User
from conftest import TEST_PASSWORD, api_login, make_user


def logs(db, **filters):
    db.expire_all()
    stmt = select(AuditLog).order_by(AuditLog.id)
    for key, value in filters.items():
        stmt = stmt.where(getattr(AuditLog, key) == value)
    return db.scalars(stmt).all()


def user_id(db, username):
    return db.scalar(select(User.id).where(User.username == username))


class TestAuthenticationEvents:
    def test_successful_login_logged(self, app, db):
        make_user(db, "auditme", ["FINANCE_OFFICER"])
        api_login(app.test_client(), "auditme")
        (entry,) = logs(db, action=A.LOGIN_SUCCESS)
        assert entry.user_id == user_id(db, "auditme")
        assert entry.entity_name == "auth"
        assert entry.ip_address
        assert entry.timestamp is not None

    def test_failed_login_logged_without_sensitive_data(self, app, db):
        make_user(db, "auditme", ["FINANCE_OFFICER"])
        c = app.test_client()
        api_login(c, "auditme", "Typed-Wrong-Secret-1")
        api_login(c, "no-such-person", "Another-Secret-2")
        failed = logs(db, action=A.LOGIN_FAILED)
        assert len(failed) == 2
        assert failed[0].entity_id == str(user_id(db, "auditme"))
        assert failed[1].entity_id == "unknown"
        for entry in failed:
            assert entry.user_id is None  # not an authenticated actor
            dump = json.dumps([entry.old_state, entry.new_state])
            assert "Typed-Wrong-Secret-1" not in dump and "Another-Secret-2" not in dump
            assert "no-such-person" not in dump
            assert entry.new_state == {"reason": "invalid_credentials"}

    def test_inactive_login_attempt_logged_with_reason(self, app, db):
        make_user(db, "sleeper", ["ADMIN"], is_active=False)
        api_login(app.test_client(), "sleeper")
        (entry,) = logs(db, action=A.LOGIN_FAILED)
        assert entry.new_state == {"reason": "inactive_account"}

    def test_logout_logged(self, app, db):
        make_user(db, "leaver", ["FINANCE_OFFICER"])
        c = app.test_client()
        api_login(c, "leaver")
        c.post("/api/v1/auth/logout")
        (entry,) = logs(db, action=A.LOGOUT)
        assert entry.user_id == user_id(db, "leaver")


MODULE_CASES = [
    ("customers", "/api/v1/customers",
     {"code": "C-AUD", "company_name": "Audit Garments", "billing_address": "Colombo"},
     {"company_name": "Audit Garments Ltd"}, "company_name"),
    ("vendors", "/api/v1/vendors",
     {"code": "V-AUD", "company_name": "Audit Chem", "address": "Kandy"},
     {"company_name": "Audit Chem PLC"}, "company_name"),
    ("chemical_items", "/api/v1/chemicals",
     {"code": "CH-AUD", "name": "Audit Enzyme", "category": "ENZYME", "uom": "KG"},
     {"name": "Audit Enzyme X"}, "name"),
    ("process_definitions", "/api/v1/processes",
     {"code": "P-AUD", "name": "Audit Wash", "category": "WASHING"},
     {"name": "Audit Wash 2"}, "name"),
]


class TestBusinessCrudEvents:
    @pytest.mark.parametrize("entity,url,create,update,field", MODULE_CASES)
    def test_create_update_deactivate(self, client, db, entity, url, create, update, field):
        resp = client.post(url, json=create)
        assert resp.status_code == 201, resp.get_json()
        record_id = resp.get_json()["data"]["id"]
        assert client.put(f"{url}/{record_id}", json=update).status_code == 200
        assert client.delete(f"{url}/{record_id}").status_code == 200

        entries = logs(db, entity_name=entity)
        assert [e.action for e in entries] == [A.INSERT, A.UPDATE, A.STATUS_TRANSITION]
        actor = user_id(db, "testadmin")
        assert all(e.user_id == actor and e.entity_id == str(record_id) for e in entries)

        insert, change, deactivate = entries
        assert insert.old_state is None and insert.new_state[field] == create[field]
        assert change.old_state[field] == create[field]
        assert change.new_state[field] == update[field]
        assert deactivate.old_state == {"is_active": True}
        assert deactivate.new_state == {"is_active": False}

    def test_machine_create_and_update(self, client, db):
        resp = client.post("/api/v1/processes/machines", json={
            "code": "M-AUD", "name": "Audit Washer", "machine_type": "WASHER",
            "max_capacity_kg": "100", "water_flow_rate_lpm": "10", "is_operational": True,
        })
        assert resp.status_code == 201, resp.get_json()
        mid = resp.get_json()["data"]["id"]
        client.put(f"/api/v1/processes/machines/{mid}", json={"max_capacity_kg": "150"})
        client.put(f"/api/v1/processes/machines/{mid}", json={"is_operational": False})
        actions = [e.action for e in logs(db, entity_name="machines")]
        assert actions == [A.INSERT, A.UPDATE, A.STATUS_TRANSITION]
        change = logs(db, entity_name="machines")[1]
        assert change.old_state == {"max_capacity_kg": "100.00"}
        assert change.new_state == {"max_capacity_kg": "150"}

    def test_customer_rate_card_logged(self, client, db):
        cid = client.post("/api/v1/customers", json={
            "code": "C-R", "company_name": "Rates Ltd", "billing_address": "Galle"}).get_json()["data"]["id"]
        pid = client.post("/api/v1/processes", json={
            "code": "P-R", "name": "Enzyme", "category": "WASHING"}).get_json()["data"]["id"]
        resp = client.post(f"/api/v1/customers/{cid}/rates", json={
            "process_definition_id": pid, "unit_rate_per_piece": "45.00", "effective_from": "2026-01-01"})
        assert resp.status_code == 201
        (entry,) = logs(db, entity_name="customer_process_rates")
        assert entry.action == A.INSERT and entry.new_state["unit_rate_per_piece"] == "45.00"

    def test_rejected_request_writes_no_audit_row(self, client, db):
        before = len(logs(db))
        assert client.post("/api/v1/customers", json={"code": ""}).status_code == 400
        assert client.post("/api/v1/customers", json={}).status_code == 400
        assert len(logs(db)) == before

    def test_forbidden_request_writes_no_business_audit_row(self, client_for, db):
        c = client_for(["FINANCE_OFFICER"])
        before = len(logs(db, entity_name="customers"))
        c.post("/api/v1/customers", json={"code": "X", "company_name": "X", "billing_address": "X"})
        assert len(logs(db, entity_name="customers")) == before


class TestSensitiveDataNeverLogged:
    def test_user_password_change_is_flagged_not_recorded(self, db):
        u = make_user(db, "pwchange", ["MERCHANDISER"])
        old_hash = u.password_hash
        u.set_password("A-Completely-New-Pass-5")
        db.commit()
        (entry,) = logs(db, entity_name="users", action=A.UPDATE)
        assert entry.new_state == {"password_changed": True}
        assert entry.old_state == {}
        dump = json.dumps([entry.old_state, entry.new_state])
        assert old_hash not in dump and "A-Completely-New-Pass-5" not in dump

    def test_role_changes_are_logged(self, db):
        from app.models.user import Role
        u = make_user(db, "promoted", ["FLOOR_OPERATOR"])
        u.roles.append(db.scalar(select(Role).where(Role.name == "PRODUCTION_MANAGER")))
        db.commit()
        (entry,) = logs(db, entity_name="users", action=A.UPDATE)
        assert entry.new_state == {"roles": {"added": ["PRODUCTION_MANAGER"], "removed": []}}

    def test_no_secrets_anywhere_in_audit_table(self, app, client, db):
        make_user(db, "scanme", ["STOREKEEPER"])
        c = app.test_client()
        api_login(c, "scanme")
        api_login(c, "scanme", "Wrong-Secret-Value-9")
        c.post("/api/v1/auth/logout")
        client.post("/api/v1/vendors", json={"code": "V-S", "company_name": "S", "address": "S"})
        cookie = client.get_cookie("wpms_session").value
        csrf_token = client.environ_base["HTTP_X_CSRFTOKEN"]
        hashes = list(db.scalars(select(User.password_hash)))
        everything = json.dumps([(e.old_state, e.new_state) for e in logs(db)])
        for secret in [TEST_PASSWORD, "Wrong-Secret-Value-9", cookie, csrf_token,
                       app.config["SECRET_KEY"], *hashes]:
            assert secret not in everything
        assert "password_hash" not in everything and "scrypt" not in everything

    def test_sanitize_drops_sensitive_keys_recursively(self):
        clean = audit_module.sanitize({
            "name": "ok", "password": "x", "api_token": "y", "csrf": "z",
            "nested": {"secret_key": "s", "keep": 1},
            "password_changed": True, "password_changed_to": "leak",
        })
        assert clean == {"name": "ok", "nested": {"keep": 1}, "password_changed": True}


class TestTransactionalConsistency:
    def test_business_change_rolled_back_if_audit_fails(self, client, db, monkeypatch):
        def broken_audit(session):
            raise RuntimeError("audit storage unavailable")
        monkeypatch.setattr(audit_module, "_build_rows", broken_audit)
        with pytest.raises(RuntimeError, match="audit storage unavailable"):
            client.post("/api/v1/customers", json={
                "code": "C-ATOMIC", "company_name": "Atomic", "billing_address": "Matara"})
        monkeypatch.undo()
        db.rollback()
        assert db.scalar(select(func.count(Customer.id)).where(Customer.code == "C-ATOMIC")) == 0

    def test_audit_rows_rolled_back_with_business_change(self, db):
        db.add(Customer(code="C-RB", company_name="Rollback", billing_address="X"))
        db.flush()
        assert len(logs(db, entity_name="customers")) == 1  # written in the transaction
        db.rollback()
        assert len(logs(db, entity_name="customers")) == 0
        assert db.scalar(select(func.count(Customer.id))) == 0
