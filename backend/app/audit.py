"""
Audit logging.

Business changes are captured automatically by a SQLAlchemy ``after_flush``
listener attached to the application's session factory. The audit rows are
written on the *same connection and transaction* as the change itself, so a
change and its audit record are committed — or rolled back — together.

Authentication events (login success/failure, logout) are written explicitly
with ``record_auth_event``.

Never recorded: passwords, password hashes, cookies, CSRF tokens, secrets.
"""
from __future__ import annotations

import contextlib
import contextvars
import enum
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, Iterator, List, Optional

from flask import g, has_request_context, request
from sqlalchemy import event, inspect
from sqlalchemy.orm import Session

from .models.user import AuditActionEnum, AuditLog

# Column names whose values must never appear in an audit record.
_SENSITIVE_SUBSTRINGS = ("password", "secret", "token", "csrf", "cookie")
# Harmless names that merely contain a sensitive word (boolean flags).
_NOT_SENSITIVE = {"must_change_password"}
# Bookkeeping columns not worth recording in change diffs.
_IGNORED_COLUMNS = {"created_at", "updated_at"}
# Columns whose sole change is treated as a status transition.
_STATUS_COLUMNS = {"is_active", "is_operational"}
# Document lifecycle column: any change to it is a status transition, even
# when bookkeeping fields (confirmed_by_id, row_version, ...) change with it.
_LIFECYCLE_COLUMN = "status"

# Optional label for changes made outside a web request (e.g. CLI commands).
_audit_source: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "wpms_audit_source", default=None
)


@contextlib.contextmanager
def audit_source(label: str) -> Iterator[None]:
    """Tag audit records created inside this block, e.g. ``cli:create-admin``."""
    token = _audit_source.set(label)
    try:
        yield
    finally:
        _audit_source.reset(token)


def _audited_entities() -> Dict[type, str]:
    from .models.chemical import ChemicalItem, InventoryLocation
    from .models.customer import Customer, CustomerProcessRate, GarmentStyle
    from .models.grn import Grn, GrnItem
    from .models.production_lot import ProductionLot
    from .models.process import Machine, ProcessDefinition
    from .models.user import Role, User
    from .models.vendor import Vendor

    classes = [
        Customer, GarmentStyle, CustomerProcessRate, Vendor,
        ChemicalItem, InventoryLocation, ProcessDefinition, Machine,
        User, Role, Grn, GrnItem, ProductionLot,
    ]
    return {cls: cls.__tablename__ for cls in classes}


def is_sensitive(name: str) -> bool:
    if name in _NOT_SENSITIVE:
        return False
    lowered = name.lower()
    return any(s in lowered for s in _SENSITIVE_SUBSTRINGS)


def _jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, enum.Enum):
        return value.value
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _clean_value(value: Any) -> Any:
    if isinstance(value, dict):
        return sanitize(value)
    if isinstance(value, (list, tuple)):
        return [_clean_value(v) for v in value]
    return _jsonable(value)


def sanitize(data: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Drop sensitive keys (recursively, including dicts nested in lists and
    tuples) and make values JSON-safe.

    Filtering is by key name only: it cannot detect a secret that someone
    types into a free-text business field (remarks, customer instructions).
    """
    if data is None:
        return None
    clean: Dict[str, Any] = {}
    for key, value in data.items():
        # Boolean "<field>_changed" flags (e.g. password_changed) carry no secret.
        is_change_flag = str(key).endswith("_changed") and isinstance(value, bool)
        if is_sensitive(str(key)) and not is_change_flag:
            continue
        clean[key] = _clean_value(value)
    return clean


def _column_keys(state) -> List[str]:
    return [attr.key for attr in state.mapper.column_attrs]


def _snapshot(state) -> Dict[str, Any]:
    """Loaded column values only — never triggers a database load mid-flush."""
    loaded = state.dict
    return {
        key: loaded[key]
        for key in _column_keys(state)
        if key in loaded and key not in _IGNORED_COLUMNS
    }


def _entity_id(state) -> str:
    """Primary key as text. Read from loaded values because, inside
    ``after_flush``, newly inserted rows have their key populated but not
    yet registered as an identity."""
    identity = state.identity
    if identity:
        return ":".join(str(part) for part in identity)
    mapper = state.mapper
    parts = [state.dict.get(mapper.get_property_by_column(col).key) for col in mapper.primary_key]
    if parts and all(p is not None for p in parts):
        return ":".join(str(p) for p in parts)
    return "unknown"


def _role_changes(state) -> Optional[Dict[str, List[str]]]:
    if "roles" not in state.mapper.relationships:
        return None
    history = state.attrs.roles.history
    added = sorted(r.name for r in history.added or [])
    removed = sorted(r.name for r in history.deleted or [])
    if not added and not removed:
        return None
    return {"added": added, "removed": removed}


def _diff(state):
    """(old_values, new_values, changed_keys) for an UPDATE."""
    old: Dict[str, Any] = {}
    new: Dict[str, Any] = {}
    changed: set[str] = set()
    for key in _column_keys(state):
        if key in _IGNORED_COLUMNS:
            continue
        history = state.attrs[key].history
        if not history.has_changes():
            continue
        before = history.deleted[0] if history.deleted else None
        after = history.added[0] if history.added else None
        if before == after:
            continue
        changed.add(key)
        if is_sensitive(key):
            # Record only THAT it changed, never the value (password_hash -> password_changed).
            flag = "password_changed" if key == "password_hash" else f"{key}_changed"
            new[flag] = True
            continue
        old[key] = before
        new[key] = after
    return old, new, changed


def _actor_id() -> Optional[int]:
    """Current user id, read from Flask-Login's per-request cache only.

    Never triggers a user load (which would query the database mid-flush).
    """
    if not has_request_context():
        return None
    user = getattr(g, "_login_user", None)
    if user is None or not getattr(user, "is_authenticated", False):
        return None
    try:
        identity = inspect(user).identity
    except Exception:  # pragma: no cover - anonymous or detached objects
        return None
    return int(identity[0]) if identity else None


def _ip_address() -> Optional[str]:
    if not has_request_context():
        return None
    return (request.remote_addr or "")[:45] or None


def _with_source(data: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    source = _audit_source.get()
    if source is None:
        return data
    data = dict(data or {})
    data["_source"] = source
    return data


def _build_rows(session: Session) -> List[Dict[str, Any]]:
    entities = _audited_entities()
    actor = _actor_id()
    ip = _ip_address()
    rows: List[Dict[str, Any]] = []

    def add(action, entity, state, old=None, new=None):
        rows.append({
            "user_id": actor,
            "entity_name": entity,
            "entity_id": _entity_id(state),
            "action": action,
            "old_state": sanitize(old),
            "new_state": sanitize(_with_source(new)),
            "ip_address": ip,
        })

    for obj in session.new:
        entity = entities.get(type(obj))
        if entity:
            state = inspect(obj)
            snapshot = _snapshot(state)
            roles = _role_changes(state)
            if roles:
                snapshot["roles"] = roles["added"]
            add(AuditActionEnum.INSERT, entity, state, new=snapshot)

    for obj in session.dirty:
        entity = entities.get(type(obj))
        if not entity or not session.is_modified(obj, include_collections=True):
            continue
        state = inspect(obj)
        old, new, changed = _diff(state)
        roles = _role_changes(state)
        if roles:
            new["roles"] = roles
        if not old and not new:
            continue
        is_transition = (changed and changed <= _STATUS_COLUMNS and not roles) or (
            _LIFECYCLE_COLUMN in changed
        )
        action = AuditActionEnum.STATUS_TRANSITION if is_transition else AuditActionEnum.UPDATE
        add(action, entity, state, old=old, new=new)

    for obj in session.deleted:
        entity = entities.get(type(obj))
        if entity:
            state = inspect(obj)
            add(AuditActionEnum.DELETE, entity, state, old=_snapshot(state))

    return rows


def _after_flush(session: Session, flush_context) -> None:
    rows = _build_rows(session)
    if rows:
        # Same connection/transaction as the flush that produced the change.
        session.connection().execute(AuditLog.__table__.insert(), rows)


def install_audit_listener(session_factory) -> None:
    """Attach the audit listener to a ``sessionmaker``."""
    if not event.contains(session_factory, "after_flush", _after_flush):
        event.listen(session_factory, "after_flush", _after_flush)


def record_user_event(
    session: Session,
    action: AuditActionEnum,
    *,
    target_user_id: int,
    actor_id: Optional[int],
    details: Optional[Dict[str, Any]] = None,
) -> None:
    """Explicit account event (e.g. PASSWORD_RESET, PASSWORD_CHANGED) in the
    caller's transaction. ``details`` must never contain credentials; it is
    sanitised regardless."""
    session.add(AuditLog(
        user_id=actor_id,
        entity_name="users",
        entity_id=str(target_user_id),
        action=action,
        old_state=None,
        new_state=sanitize(details) or None,
        ip_address=_ip_address(),
    ))


def record_auth_event(
    session: Session,
    action: AuditActionEnum,
    *,
    user=None,
    reason: Optional[str] = None,
) -> None:
    """Add an authentication audit record to *session* (caller commits).

    Only the user id and a short reason are stored — never the submitted
    username/password, cookies or tokens.
    """
    details: Dict[str, Any] = {}
    if reason:
        details["reason"] = reason
    user_id = getattr(user, "id", None) if user is not None else None
    session.add(AuditLog(
        user_id=user_id if action != AuditActionEnum.LOGIN_FAILED else None,
        entity_name="auth",
        entity_id=str(user_id) if user_id is not None else "unknown",
        action=action,
        old_state=None,
        new_state=sanitize(details) or None,
        ip_address=_ip_address(),
    ))
