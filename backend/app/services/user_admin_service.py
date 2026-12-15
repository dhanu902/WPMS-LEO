"""
Administrator user management.

All public functions run in one database transaction each: they either
commit everything (change + audit rows) or roll back and raise
``UserAdminError`` with an HTTP status, a stable ``code`` and a safe
message. Passwords are never returned, logged or audited.

Concurrency (MySQL / InnoDB)
----------------------------
Any change that could reduce the number of active administrators
(deactivation, removing the ADMIN role) first takes ``SELECT ... FOR UPDATE``
on the ADMIN row of ``roles``. That row acts as a mutex: two such changes
can never run at the same time. The active-admin count is then read with a
*locking* read (``FOR UPDATE``), which always sees the latest committed
data even under REPEATABLE READ. Lock order is always: ADMIN role row ->
target user row, so these operations cannot deadlock each other.
The target user row is also locked for every mutation, so concurrent
edits of the same account are serialised rather than lost.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..audit import record_user_event
from ..models.user import AuditActionEnum, Role, User, UserRoleEnum
from ..security.accounts import (
    collect,
    email_problem,
    full_name_problem,
    normalise_email,
    normalise_full_name,
    normalise_username,
    username_problem,
)
from ..security.passwords import validate_password_policy

ADMIN = UserRoleEnum.ADMIN.value
VALID_ROLE_NAMES = frozenset(r.value for r in UserRoleEnum)

CREATE_FIELDS = frozenset({"username", "full_name", "email", "password", "roles", "is_active"})
PROFILE_FIELDS = frozenset({"username", "full_name", "email"})


class UserAdminError(Exception):
    def __init__(self, message: str, status: int = 400, code: str = "VALIDATION_ERROR",
                 problems: Optional[List[str]] = None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code
        self.problems = problems or []


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _require_object(data: Any) -> Dict[str, Any]:
    if not isinstance(data, dict):
        raise UserAdminError("A valid JSON object is required.")
    return data


def _reject_unknown(data: Dict[str, Any], allowed: Iterable[str], hint: str = "") -> None:
    unknown = sorted(set(data) - set(allowed))
    if unknown:
        raise UserAdminError(
            f"Unsupported field(s): {', '.join(unknown)}.{(' ' + hint) if hint else ''}",
            code="UNSUPPORTED_FIELDS",
        )


def _lock_admin_mutex(db: Session) -> None:
    db.execute(select(Role.id).where(Role.name == ADMIN).with_for_update()).first()


def _lock_user(db: Session, user_id: int) -> User:
    user = db.execute(
        select(User).where(User.id == user_id).with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if user is None:
        raise UserAdminError("User not found.", status=404, code="NOT_FOUND")
    return user


def _active_admin_ids(db: Session, *, lock: bool) -> set[int]:
    stmt = (
        select(User.id).join(User.roles)
        .where(Role.name == ADMIN, User.is_active.is_(True))
    )
    if lock:
        stmt = stmt.with_for_update()
    return set(db.scalars(stmt).all())


def _ensure_not_last_active_admin(db: Session, target: User) -> None:
    """Call with the admin mutex held."""
    remaining = _active_admin_ids(db, lock=True) - {target.id}
    if not remaining:
        raise UserAdminError(
            "This is the last active administrator. Activate or assign another "
            "administrator first.",
            status=409,
            code="LAST_ADMIN",
        )


def _resolve_roles(db: Session, raw: Any) -> List[Role]:
    if not isinstance(raw, list) or not raw:
        raise UserAdminError("Select at least one role.", code="INVALID_ROLES")
    names: List[str] = []
    for item in raw:
        if not isinstance(item, str) or not item.strip():
            raise UserAdminError("Role names must be text.", code="INVALID_ROLES")
        names.append(item.strip().upper())
    duplicates = sorted({n for n in names if names.count(n) > 1})
    if duplicates:
        raise UserAdminError(f"Duplicate role(s): {', '.join(duplicates)}.", code="INVALID_ROLES")
    unknown = sorted(set(names) - VALID_ROLE_NAMES)
    if unknown:
        raise UserAdminError(f"Unknown role(s): {', '.join(unknown)}.", code="INVALID_ROLES")
    roles = db.scalars(select(Role).where(Role.name.in_(names))).all()
    missing = sorted(set(names) - {r.name for r in roles})
    if missing:
        raise UserAdminError(
            f"Role(s) not set up yet: {', '.join(missing)}. Run 'flask seed-roles'.",
            status=409, code="ROLE_NOT_SEEDED",
        )
    order = {name: i for i, name in enumerate(names)}
    return sorted(roles, key=lambda r: order[r.name])


def _check_unique(db: Session, *, username: Optional[str], email: Optional[str],
                  exclude_id: Optional[int] = None) -> None:
    problems = []
    if username is not None:
        stmt = select(func.count(User.id)).where(func.lower(User.username) == username)
        if exclude_id is not None:
            stmt = stmt.where(User.id != exclude_id)
        if db.scalar(stmt):
            problems.append("That username is already taken.")
    if email is not None:
        stmt = select(func.count(User.id)).where(func.lower(User.email) == email)
        if exclude_id is not None:
            stmt = stmt.where(User.id != exclude_id)
        if db.scalar(stmt):
            problems.append("That email address is already registered.")
    if problems:
        raise UserAdminError(" ".join(problems), status=409, code="DUPLICATE", problems=problems)


def _password_problems(password: Any, username: str, email: str) -> List[str]:
    if not isinstance(password, str):
        return ["Password is required."]
    return validate_password_policy(password, username=username, email=email)


def serialize(user: User, *, actor_id: Optional[int] = None,
              active_admin_ids: Optional[set[int]] = None) -> Dict[str, Any]:
    data = user.to_dict()  # never contains password_hash
    data["is_self"] = actor_id is not None and user.id == actor_id
    if active_admin_ids is not None:
        data["is_last_active_admin"] = active_admin_ids == {user.id}
    return data


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise UserAdminError(
            "That username or email address is already in use.", status=409, code="DUPLICATE"
        )


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------

def list_users(db: Session, *, actor_id: int, search: str = "", role: str = "",
               status: str = "all") -> List[Dict[str, Any]]:
    stmt = select(User).order_by(func.lower(User.username))
    term = (search or "").strip().lower()
    if term:
        like = f"%{term}%"
        stmt = stmt.where(or_(
            func.lower(User.username).like(like),
            func.lower(User.full_name).like(like),
            func.lower(User.email).like(like),
        ))
    role = (role or "").strip().upper()
    if role:
        if role not in VALID_ROLE_NAMES:
            raise UserAdminError(f"Unknown role filter: {role}.", code="INVALID_FILTER")
        stmt = stmt.where(User.roles.any(Role.name == role))
    status = (status or "all").strip().lower()
    if status == "active":
        stmt = stmt.where(User.is_active.is_(True))
    elif status == "inactive":
        stmt = stmt.where(User.is_active.is_(False))
    elif status != "all":
        raise UserAdminError("Status filter must be active, inactive or all.", code="INVALID_FILTER")

    admins = _active_admin_ids(db, lock=False)
    return [serialize(u, actor_id=actor_id, active_admin_ids=admins) for u in db.scalars(stmt).all()]


def get_user(db: Session, user_id: int, *, actor_id: int) -> Dict[str, Any]:
    user = db.get(User, user_id)
    if user is None:
        raise UserAdminError("User not found.", status=404, code="NOT_FOUND")
    return serialize(user, actor_id=actor_id, active_admin_ids=_active_admin_ids(db, lock=False))


# ---------------------------------------------------------------------------
# Mutations
# ---------------------------------------------------------------------------

def create_user(db: Session, data: Any, *, actor_id: int) -> Dict[str, Any]:
    try:
        data = _require_object(data)
        _reject_unknown(data, CREATE_FIELDS)
        username = normalise_username(data.get("username"))
        email = normalise_email(data.get("email"))
        full_name = normalise_full_name(data.get("full_name"))
        is_active = data.get("is_active", True)

        problems = collect(username_problem(username), email_problem(email), full_name_problem(full_name))
        if not isinstance(is_active, bool):
            problems.append("is_active must be true or false.")
        problems += _password_problems(data.get("password"), username, email)
        if problems:
            raise UserAdminError(" ".join(problems), problems=problems)

        roles = _resolve_roles(db, data.get("roles"))
        _check_unique(db, username=username, email=email)

        user = User(username=username, email=email, full_name=full_name, is_active=is_active,
                    must_change_password=True)   # initial password is temporary
        user.set_password(data["password"])
        user.roles.extend(roles)
        db.add(user)
        _commit(db)
        return serialize(user, actor_id=actor_id, active_admin_ids=_active_admin_ids(db, lock=False))
    except Exception:
        db.rollback()
        raise


def update_profile(db: Session, user_id: int, data: Any, *, actor_id: int) -> Dict[str, Any]:
    try:
        data = _require_object(data)
        _reject_unknown(
            data, PROFILE_FIELDS,
            hint="Use the roles, status or reset-password endpoints for those changes.",
        )
        if not data:
            raise UserAdminError("No changes supplied.", code="NO_CHANGES")
        user = _lock_user(db, user_id)

        problems: List[str] = []
        changes: Dict[str, str] = {}
        if "username" in data:
            changes["username"] = normalise_username(data["username"])
            problems += collect(username_problem(changes["username"]))
        if "email" in data:
            changes["email"] = normalise_email(data["email"])
            problems += collect(email_problem(changes["email"]))
        if "full_name" in data:
            changes["full_name"] = normalise_full_name(data["full_name"])
            problems += collect(full_name_problem(changes["full_name"]))
        if problems:
            raise UserAdminError(" ".join(problems), problems=problems)

        _check_unique(
            db,
            username=changes["username"] if changes.get("username", user.username) != user.username else None,
            email=changes["email"] if changes.get("email", user.email) != user.email else None,
            exclude_id=user.id,
        )
        for field, value in changes.items():
            setattr(user, field, value)
        _commit(db)
        return serialize(user, actor_id=actor_id, active_admin_ids=_active_admin_ids(db, lock=False))
    except Exception:
        db.rollback()
        raise


def set_roles(db: Session, user_id: int, data: Any, *, actor_id: int) -> Dict[str, Any]:
    try:
        data = _require_object(data)
        _reject_unknown(data, {"roles"})
        _lock_admin_mutex(db)
        user = _lock_user(db, user_id)
        new_roles = _resolve_roles(db, data.get("roles"))
        new_names = {r.name for r in new_roles}

        losing_admin = ADMIN in set(user.role_names) and ADMIN not in new_names
        if losing_admin and user.id == actor_id:
            raise UserAdminError(
                "You cannot remove your own administrator role. Ask another administrator.",
                status=409, code="SELF_LOCKOUT",
            )
        if losing_admin and user.is_active:
            _ensure_not_last_active_admin(db, user)

        user.roles = list(new_roles)   # replaces the set atomically in this transaction
        _commit(db)
        return serialize(user, actor_id=actor_id, active_admin_ids=_active_admin_ids(db, lock=False))
    except Exception:
        db.rollback()
        raise


def set_status(db: Session, user_id: int, data: Any, *, actor_id: int) -> Dict[str, Any]:
    try:
        data = _require_object(data)
        _reject_unknown(data, {"is_active"})
        is_active = data.get("is_active")
        if not isinstance(is_active, bool):
            raise UserAdminError("is_active must be true or false.")
        _lock_admin_mutex(db)
        user = _lock_user(db, user_id)

        if not is_active and user.is_active:
            if user.id == actor_id:
                raise UserAdminError(
                    "You cannot deactivate your own account.", status=409, code="SELF_LOCKOUT"
                )
            if ADMIN in user.role_names:
                _ensure_not_last_active_admin(db, user)

        user.is_active = is_active   # deactivation takes effect on the user's next request
        _commit(db)
        return serialize(user, actor_id=actor_id, active_admin_ids=_active_admin_ids(db, lock=False))
    except Exception:
        db.rollback()
        raise


def reset_password(db: Session, user_id: int, data: Any, *, actor_id: int) -> Dict[str, Any]:
    """Set an administrator-chosen temporary password.

    Changing the hash invalidates every existing session of the target user
    (the session cookie carries a fingerprint of the hash), and the user must
    choose a new password at next sign-in.
    """
    try:
        data = _require_object(data)
        _reject_unknown(data, {"new_password"})
        user = _lock_user(db, user_id)
        if user.id == actor_id:
            raise UserAdminError(
                "Use 'Change password' for your own account.", code="USE_CHANGE_PASSWORD"
            )
        problems = _password_problems(data.get("new_password"), user.username, user.email)
        if problems:
            raise UserAdminError(" ".join(problems), problems=problems)

        user.set_password(data["new_password"])
        user.must_change_password = True
        record_user_event(db, AuditActionEnum.PASSWORD_RESET, target_user_id=user.id,
                          actor_id=actor_id, details={"must_change_password": True})
        _commit(db)
        return serialize(user, actor_id=actor_id, active_admin_ids=_active_admin_ids(db, lock=False))
    except Exception:
        db.rollback()
        raise


def change_own_password(db: Session, user_id: int, data: Any) -> User:
    """A signed-in user changes their own password (verifies the current one).

    ``user_id`` always comes from the authenticated session — the request
    body can never name another account (unknown fields are rejected).
    ``confirm_new_password`` is optional; when supplied it must match.
    """
    try:
        data = _require_object(data)
        _reject_unknown(data, {"current_password", "new_password", "confirm_new_password"})
        current = data.get("current_password")
        new = data.get("new_password")
        if not isinstance(current, str) or not current or not isinstance(new, str) or not new:
            raise UserAdminError("Current and new passwords are required.")
        if "confirm_new_password" in data and data.get("confirm_new_password") != new:
            raise UserAdminError("The new passwords do not match.", code="PASSWORD_MISMATCH")
        user = _lock_user(db, user_id)
        if not user.is_active:
            # The session gate already rejects inactive users; this is defence in depth.
            raise UserAdminError("This account is inactive.", status=403, code="ACCOUNT_INACTIVE")
        if not user.check_password(current):
            raise UserAdminError("Current password is incorrect.", code="INVALID_CURRENT_PASSWORD")
        problems = _password_problems(new, user.username, user.email)
        if user.check_password(new):
            problems.append("New password must be different from the current password.")
        if problems:
            raise UserAdminError(" ".join(problems), problems=problems)

        user.set_password(new)
        user.must_change_password = False
        record_user_event(db, AuditActionEnum.PASSWORD_CHANGED, target_user_id=user.id,
                          actor_id=user.id, details={"must_change_password": False})
        _commit(db)
        return user
    except Exception:
        db.rollback()
        raise
