"""
Authorization (RBAC) tests.

The expected matrix below is written out independently from the
specification (not derived from ROLE_PERMISSIONS), so a mistake in the
permission table is caught here.
"""
import pytest
from flask import Blueprint

from app import create_app
from app.models.base import Base
from app.security.permissions import POLICY_ATTR, describe_policies
from conftest import api_login, make_user

# module -> (list URL, create URL)
MODULES = {
    "customers": "/api/v1/customers",
    "vendors": "/api/v1/vendors",
    "chemicals": "/api/v1/chemicals",
    "processes": "/api/v1/processes",
    "machines": "/api/v1/processes/machines",
    "styles": "/api/v1/garment-styles",
    "grns": "/api/v1/grns",
    "lots": "/api/v1/production-lots",
}

R, RW, NONE = "R", "RW", ""

# Straight from the agreed permission specification.
EXPECTED = {
    "ADMIN":              {"customers": RW, "vendors": RW, "chemicals": RW, "processes": RW, "machines": RW, "styles": RW, "grns": RW, "lots": RW},
    "PRODUCTION_MANAGER": {"customers": R,  "vendors": R,  "chemicals": R,  "processes": RW, "machines": RW, "styles": R, "grns": R, "lots": RW},
    "FLOOR_OPERATOR":     {"customers": NONE, "vendors": NONE, "chemicals": R, "processes": R, "machines": R, "styles": NONE, "grns": NONE, "lots": R},
    "QUALITY_INSPECTOR":  {"customers": NONE, "vendors": NONE, "chemicals": R, "processes": R, "machines": NONE, "styles": NONE, "grns": NONE, "lots": R},
    "STOREKEEPER":        {"customers": NONE, "vendors": RW, "chemicals": RW, "processes": NONE, "machines": NONE, "styles": RW, "grns": RW, "lots": R},
    "MERCHANDISER":       {"customers": RW, "vendors": NONE, "chemicals": NONE, "processes": R, "machines": NONE, "styles": R, "grns": NONE, "lots": R},
    "FINANCE_OFFICER":    {"customers": R,  "vendors": R,  "chemicals": R,  "processes": NONE, "machines": NONE, "styles": NONE, "grns": NONE, "lots": NONE},
}

CASES = [
    (role, module, access)
    for role, modules in EXPECTED.items()
    for module, access in modules.items()
]


@pytest.mark.parametrize("role,module,access", CASES)
def test_read_access_matrix(client_for, role, module, access):
    c = client_for([role])
    status = c.get(MODULES[module]).status_code
    if "R" in access:
        assert status == 200, f"{role} should read {module}"
    else:
        assert status == 403, f"{role} must not read {module} (got {status})"


@pytest.mark.parametrize("role,module,access", CASES)
def test_write_access_matrix(client_for, role, module, access):
    c = client_for([role])
    # Empty payload: permitted roles reach validation (400); others get 403.
    status = c.post(MODULES[module], json={}).status_code
    if access == RW:
        assert status == 400, f"{role} should be allowed to create {module} (got {status})"
    else:
        assert status == 403, f"{role} must not create {module} (got {status})"


@pytest.mark.parametrize("role,expected", [
    ("MERCHANDISER", 404),   # allowed -> reaches the handler -> record not found
    ("FINANCE_OFFICER", 403),
    ("STOREKEEPER", 403),
])
@pytest.mark.parametrize("method", ["put", "delete"])
def test_update_and_delete_follow_write_permission(client_for, role, expected, method):
    c = client_for([role])
    assert getattr(c, method)("/api/v1/customers/999", json={"company_name": "X"}).status_code == expected


def test_machine_update_requires_machine_write(client_for):
    assert client_for(["FLOOR_OPERATOR"]).put("/api/v1/processes/machines/1", json={}).status_code == 403
    assert client_for(["PRODUCTION_MANAGER"]).put("/api/v1/processes/machines/1", json={}).status_code == 404


def test_reference_lookups_follow_read_permission(client_for):
    qi = client_for(["QUALITY_INSPECTOR"])
    assert qi.get("/api/v1/chemicals/categories").status_code == 200
    assert qi.get("/api/v1/processes/categories").status_code == 200
    assert qi.get("/api/v1/processes/machines").status_code == 403


def test_multiple_roles_combine_permissions(client_for):
    c = client_for(["FLOOR_OPERATOR", "MERCHANDISER"])
    assert c.get("/api/v1/customers").status_code == 200        # from MERCHANDISER
    assert c.post("/api/v1/customers", json={}).status_code == 400
    assert c.get("/api/v1/processes/machines").status_code == 200  # from FLOOR_OPERATOR
    assert c.post("/api/v1/processes/machines", json={}).status_code == 403  # neither grants it
    assert c.get("/api/v1/vendors").status_code == 403           # neither grants it
    perms = c.get("/api/v1/auth/me").get_json()["data"]["permissions"]
    assert set(perms) == {"customers:read", "customers:write", "processes:read",
                          "machines:read", "chemicals:read", "styles:read",
                          "production_lots:read"}


def test_user_without_roles_is_denied_everything(client_for):
    c = client_for([])
    for url in MODULES.values():
        assert c.get(url).status_code == 403
    assert c.get("/api/v1/auth/me").get_json()["data"]["permissions"] == []


def test_unknown_role_grants_nothing(app, db):
    from app.models.user import Role
    user = make_user(db, "oddrole", [])
    user.roles.append(Role(name="LEGACY_SUPERUSER"))
    db.commit()
    c = app.test_client()
    api_login(c, "oddrole")
    assert c.get("/api/v1/customers").status_code == 403


def test_client_supplied_role_claims_are_ignored(app, db):
    make_user(db, "finance", ["FINANCE_OFFICER"])
    c = app.test_client()
    resp = api_login(c, "finance")
    assert resp.get_json()["data"]["user"]["roles"] == ["FINANCE_OFFICER"]
    c.environ_base["HTTP_X_USER_ROLE"] = "ADMIN"
    with c.session_transaction() as s:
        assert "roles" not in s and "permissions" not in s  # nothing to tamper with
    assert c.post("/api/v1/customers", json={"roles": ["ADMIN"]}).status_code == 403


class TestUnauthenticated:
    @pytest.mark.parametrize("method,url", [
        ("get", "/api/v1/customers"), ("get", "/api/v1/customers/1"),
        ("post", "/api/v1/customers"), ("put", "/api/v1/customers/1"), ("delete", "/api/v1/customers/1"),
        ("post", "/api/v1/customers/1/styles"), ("post", "/api/v1/customers/1/rates"),
        ("get", "/api/v1/vendors"), ("post", "/api/v1/vendors"),
        ("get", "/api/v1/chemicals"), ("get", "/api/v1/chemicals/categories"),
        ("get", "/api/v1/chemicals/locations"), ("delete", "/api/v1/chemicals/1"),
        ("get", "/api/v1/processes"), ("put", "/api/v1/processes/1"),
        ("get", "/api/v1/processes/machines"), ("put", "/api/v1/processes/machines/1"),
        ("get", "/api/v1/auth/me"),
    ])
    def test_returns_401(self, anonymous_client, method, url):
        resp = getattr(anonymous_client, method)(url, json={})
        assert resp.status_code == 401
        assert resp.get_json()["code"] == "AUTH_REQUIRED"

    @pytest.mark.parametrize("url", ["/api/v1/health", "/api/v1/auth/csrf"])
    def test_public_allowlist(self, anonymous_client, url):
        assert anonymous_client.get(url).status_code == 200


def test_every_api_route_declares_a_policy(app):
    missing = [endpoint for endpoint, policy in describe_policies(app) if policy is None]
    assert missing == []


def test_public_routes_are_exactly_the_allowlist(app):
    public = sorted(e for e, p in describe_policies(app) if p == "public")
    assert public == ["auth.get_csrf_token", "auth.login", "auth.logout", "health.health_check"]


def test_route_without_policy_is_denied_by_default():
    app = create_app("testing")
    bp = Blueprint("unprotected", __name__, url_prefix="/api/v1/unprotected")

    @bp.route("", methods=["GET"])
    def forgotten_view():
        return {"leak": True}

    app.register_blueprint(bp)
    assert not hasattr(forgotten_view, POLICY_ATTR)

    Base.metadata.create_all(app.extensions["sqlalchemy_engine"])
    db = app.extensions["sqlalchemy_session"]()
    make_user(db, "rootish", ["ADMIN"])
    c = app.test_client()
    assert c.get("/api/v1/unprotected").status_code == 401   # anonymous
    api_login(c, "rootish")
    assert c.get("/api/v1/unprotected").status_code == 403   # even ADMIN
