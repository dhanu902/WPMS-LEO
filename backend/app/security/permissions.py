"""
Role-based access control.

Every API view must declare an access policy with one of the decorators
below. A central ``before_request`` gate (``enforce_access_policy``) applies
it. Views without a declared policy are DENIED (deny by default), so a new
route can never become accidentally public.

    @bp.route("", methods=["GET"])
    @require_permission(Permission.CUSTOMERS_READ)
    def list_customers(): ...

The backend is authoritative: the frontend only uses the permission list
from /auth/me to hide buttons it knows would be refused.
"""
from __future__ import annotations

import time
from typing import Callable, Dict, FrozenSet, Iterable, List, Optional

from flask import current_app, request, session
from flask_login import current_user, logout_user

from ..models.user import UserRoleEnum
from ..utils.responses import error_response


class Permission:
    CUSTOMERS_READ = "customers:read"
    CUSTOMERS_WRITE = "customers:write"
    VENDORS_READ = "vendors:read"
    VENDORS_WRITE = "vendors:write"
    CHEMICALS_READ = "chemicals:read"
    CHEMICALS_WRITE = "chemicals:write"
    PROCESSES_READ = "processes:read"
    PROCESSES_WRITE = "processes:write"
    MACHINES_READ = "machines:read"
    MACHINES_WRITE = "machines:write"
    # Garment style master (customer-specific style numbers).
    STYLES_READ = "styles:read"
    STYLES_WRITE = "styles:write"
    # Goods Received Notes.
    GRNS_READ = "grns:read"
    GRNS_WRITE = "grns:write"        # create / edit / cancel drafts
    GRNS_CONFIRM = "grns:confirm"    # confirm a draft (locks it)
    # Production lots (allocation of confirmed GRN items).
    PRODUCTION_LOTS_READ = "production_lots:read"
    PRODUCTION_LOTS_WRITE = "production_lots:write"
    # Administration: create/edit employees, roles, status, password resets.
    # Granted to ADMIN only.
    USERS_MANAGE = "users:manage"

    @classmethod
    def all(cls) -> FrozenSet[str]:
        return frozenset(
            v for k, v in vars(cls).items() if k.isupper() and isinstance(v, str)
        )


P = Permission

# "Write" permissions include the matching "read" permission explicitly.
ROLE_PERMISSIONS: Dict[str, FrozenSet[str]] = {
    UserRoleEnum.ADMIN.value: Permission.all(),
    UserRoleEnum.PRODUCTION_MANAGER.value: frozenset({
        P.CUSTOMERS_READ, P.VENDORS_READ, P.CHEMICALS_READ,
        P.PROCESSES_READ, P.PROCESSES_WRITE,
        P.MACHINES_READ, P.MACHINES_WRITE,
        P.STYLES_READ, P.GRNS_READ,
        P.PRODUCTION_LOTS_READ, P.PRODUCTION_LOTS_WRITE,
    }),
    UserRoleEnum.FLOOR_OPERATOR.value: frozenset({
        P.PROCESSES_READ, P.MACHINES_READ, P.CHEMICALS_READ,
        P.PRODUCTION_LOTS_READ,
    }),
    UserRoleEnum.QUALITY_INSPECTOR.value: frozenset({
        P.PROCESSES_READ, P.CHEMICALS_READ,
        P.PRODUCTION_LOTS_READ,
    }),
    UserRoleEnum.STOREKEEPER.value: frozenset({
        P.VENDORS_READ, P.VENDORS_WRITE,
        P.CHEMICALS_READ, P.CHEMICALS_WRITE,
        P.STYLES_READ, P.STYLES_WRITE,
        P.GRNS_READ, P.GRNS_WRITE, P.GRNS_CONFIRM,
        P.PRODUCTION_LOTS_READ,
    }),
    UserRoleEnum.MERCHANDISER.value: frozenset({
        P.CUSTOMERS_READ, P.CUSTOMERS_WRITE, P.PROCESSES_READ,
        P.STYLES_READ,
        P.PRODUCTION_LOTS_READ,
    }),
    UserRoleEnum.FINANCE_OFFICER.value: frozenset({
        P.CUSTOMERS_READ, P.VENDORS_READ, P.CHEMICALS_READ,
    }),
}


def permissions_for_roles(role_names: Iterable[str]) -> FrozenSet[str]:
    """Union of permissions for all roles (unknown role names grant nothing)."""
    granted: set[str] = set()
    for name in role_names:
        granted |= ROLE_PERMISSIONS.get(name, frozenset())
    return frozenset(granted)


def user_permissions(user) -> FrozenSet[str]:
    if not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False):
        return frozenset()
    return permissions_for_roles(r.name for r in user.roles)


# ---------------------------------------------------------------------------
# Policy decorators (they tag the view; the gate enforces)
# ---------------------------------------------------------------------------

POLICY_ATTR = "_wpms_access_policy"
PASSWORD_CHANGE_ATTR = "_wpms_allowed_during_password_change"
PUBLIC = "public"
AUTHENTICATED = "authenticated"


def _tag(policy) -> Callable:
    def decorator(view: Callable) -> Callable:
        setattr(view, POLICY_ATTR, policy)
        return view
    return decorator


def public(view: Callable) -> Callable:
    """No authentication required. Use only for explicitly allow-listed routes."""
    return _tag(PUBLIC)(view)


def login_required_api(view: Callable) -> Callable:
    """Any authenticated, active user."""
    return _tag(AUTHENTICATED)(view)


def require_permission(*permissions: str) -> Callable:
    """Authenticated user holding ALL of the given permissions."""
    unknown = set(permissions) - Permission.all()
    if not permissions or unknown:
        raise ValueError(f"Unknown or missing permission(s): {sorted(unknown) or permissions}")
    return _tag(frozenset(permissions))


class AnyPermission(frozenset):
    """Policy satisfied by holding AT LEAST ONE of the permissions."""


def require_any_permission(*permissions: str) -> Callable:
    """Authenticated user holding at least one of the given permissions
    (e.g. a lookup needed by several screens)."""
    unknown = set(permissions) - Permission.all()
    if len(permissions) < 2 or unknown:
        raise ValueError(f"require_any_permission needs 2+ known permissions: {sorted(unknown) or permissions}")
    return _tag(AnyPermission(permissions))


def allowed_during_password_change(view: Callable) -> Callable:
    """Mark an authenticated view as usable while the user still has an
    administrator-issued temporary password (e.g. /auth/me, change-password)."""
    setattr(view, PASSWORD_CHANGE_ATTR, True)
    return view


def view_policy(view: Optional[Callable]):
    return getattr(view, POLICY_ATTR, None) if view is not None else None


# ---------------------------------------------------------------------------
# Central gate
# ---------------------------------------------------------------------------

AUTH_TIME_KEY = "_wpms_auth_at"


def session_expired() -> bool:
    """Absolute session lifetime, measured from login (not last activity)."""
    started = session.get(AUTH_TIME_KEY)
    if not isinstance(started, (int, float)):
        return True
    lifetime = current_app.permanent_session_lifetime.total_seconds()
    return (time.time() - started) > lifetime


def enforce_access_policy():
    """``before_request`` hook applied to every /api/ request."""
    if request.method == "OPTIONS" or not request.path.startswith("/api/"):
        return None
    view = current_app.view_functions.get(request.endpoint) if request.endpoint else None
    if view is None:
        return None  # let Flask produce 404/405

    policy = view_policy(view)
    if policy == PUBLIC:
        return None

    if not current_user.is_authenticated:
        return error_response(
            message="Authentication required", status_code=401, code="AUTH_REQUIRED"
        )

    if session_expired():
        logout_user()
        session.clear()
        return error_response(
            message="Your session has expired. Please sign in again.",
            status_code=401,
            code="SESSION_EXPIRED",
        )

    # Temporary password: everything except the explicitly allowed views
    # (current user, password change) is refused until it is changed.
    if getattr(current_user, "must_change_password", False) and not getattr(
        view, PASSWORD_CHANGE_ATTR, False
    ):
        return error_response(
            message="You must change your temporary password before continuing.",
            status_code=403,
            code="PASSWORD_CHANGE_REQUIRED",
        )

    if policy == AUTHENTICATED:
        return None

    if isinstance(policy, AnyPermission):
        if policy & user_permissions(current_user):
            return None
        return error_response(
            message="You do not have permission to perform this action",
            status_code=403,
            code="FORBIDDEN",
        )

    if isinstance(policy, frozenset):
        if policy <= user_permissions(current_user):
            return None
        return error_response(
            message="You do not have permission to perform this action",
            status_code=403,
            code="FORBIDDEN",
        )

    # No policy declared on this view: deny by default.
    current_app.logger.warning("Denied request to view without access policy: %s", request.endpoint)
    return error_response(
        message="You do not have permission to perform this action",
        status_code=403,
        code="FORBIDDEN",
    )


def describe_policies(app) -> List[tuple]:
    """(endpoint, policy) pairs for every /api rule — used by tests."""
    rows = []
    for rule in app.url_map.iter_rules():
        if rule.rule.startswith("/api/"):
            rows.append((rule.endpoint, view_policy(app.view_functions.get(rule.endpoint))))
    return rows
