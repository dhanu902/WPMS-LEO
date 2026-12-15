"""
Authentication endpoints.

    GET  /api/v1/auth/csrf    -> fresh CSRF token (public)
    POST /api/v1/auth/login   -> sign in (public, CSRF-protected, rate limited)
    POST /api/v1/auth/logout  -> sign out (CSRF-protected)
    GET  /api/v1/auth/me      -> current user, roles and permissions
    POST /api/v1/auth/change-password -> change own password (also clears a
                                 temporary password; CSRF-protected, rate limited)

Sessions are Flask's signed client-side cookies (see README "Session
limitations"): they cannot be revoked individually on the server. To limit
the impact, every request re-loads the user from the database and rejects
inactive users, changing a user's password invalidates all of their
sessions, and sessions expire 8 hours after sign-in regardless of activity.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone

from flask import Blueprint, current_app, request, session
from flask_login import current_user, login_user, logout_user
from flask_wtf.csrf import generate_csrf
from sqlalchemy import func, select
from werkzeug.security import check_password_hash, generate_password_hash

from ..audit import record_auth_event
from ..extensions import limiter
from ..models.user import AuditActionEnum, User
from ..security.permissions import (
    AUTH_TIME_KEY,
    allowed_during_password_change,
    login_required_api,
    public,
    user_permissions,
)
from ..services import user_admin_service
from ..utils.responses import error_response, success_response

auth_bp = Blueprint("auth", __name__, url_prefix="/api/v1/auth")

GENERIC_LOGIN_ERROR = "Invalid username or password"
MAX_USERNAME_LENGTH = 50
MAX_PASSWORD_LENGTH = 128

_dummy_hash: str | None = None


def _equalise_timing(password: str) -> None:
    """Spend the same hashing effort for unknown users as for real ones,
    so response time does not reveal which usernames exist."""
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = generate_password_hash("wpms-timing-equaliser")
    check_password_hash(_dummy_hash, password or "x")


def get_db_session():
    return current_app.extensions["sqlalchemy_session"]()


def _submitted_username() -> str:
    data = request.get_json(silent=True)
    if isinstance(data, dict) and isinstance(data.get("username"), str):
        return data["username"].strip().lower()[:MAX_USERNAME_LENGTH]
    return ""


def _username_rate_key() -> str:
    return f"login-user:{_submitted_username() or '-'}"


def _failed_login(response) -> bool:
    return response.status_code == 401


def _session_payload(user: User) -> dict:
    started = session.get(AUTH_TIME_KEY)
    expires_at = None
    if isinstance(started, (int, float)):
        expires = started + current_app.permanent_session_lifetime.total_seconds()
        expires_at = datetime.fromtimestamp(expires, tz=timezone.utc).isoformat()
    return {
        "user": user.to_dict(),
        "permissions": sorted(user_permissions(user)),
        "session_expires_at": expires_at,
    }


@auth_bp.route("/csrf", methods=["GET"])
@public
def get_csrf_token():
    return success_response(data={"csrf_token": generate_csrf()})


@auth_bp.route("/login", methods=["POST"])
@public
@limiter.limit(
    lambda: current_app.config["LOGIN_RATE_LIMIT_PER_USERNAME"],
    key_func=_username_rate_key,
    deduct_when=_failed_login,
)
@limiter.limit(
    lambda: current_app.config["LOGIN_RATE_LIMIT_PER_IP"],
    deduct_when=_failed_login,
)
def login():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error_response(message="A valid JSON object is required", status_code=400)

    username = data.get("username")
    password = data.get("password")
    if not isinstance(username, str) or not username.strip() or not isinstance(password, str) or not password:
        return error_response(
            message="Username and password are required", status_code=400, code="VALIDATION_ERROR"
        )

    username = username.strip().lower()
    db = get_db_session()
    try:
        user = None
        if len(username) <= MAX_USERNAME_LENGTH and len(password) <= MAX_PASSWORD_LENGTH:
            user = db.scalar(select(User).where(func.lower(User.username) == username))

        if user is None:
            _equalise_timing(password)
            record_auth_event(db, AuditActionEnum.LOGIN_FAILED, reason="invalid_credentials")
            db.commit()
            return error_response(message=GENERIC_LOGIN_ERROR, status_code=401, code="INVALID_CREDENTIALS")

        if not user.check_password(password):
            record_auth_event(db, AuditActionEnum.LOGIN_FAILED, user=user, reason="invalid_credentials")
            db.commit()
            return error_response(message=GENERIC_LOGIN_ERROR, status_code=401, code="INVALID_CREDENTIALS")

        if not user.is_active:
            # Same generic message: do not reveal that the account exists.
            record_auth_event(db, AuditActionEnum.LOGIN_FAILED, user=user, reason="inactive_account")
            db.commit()
            return error_response(message=GENERIC_LOGIN_ERROR, status_code=401, code="INVALID_CREDENTIALS")

        # Drop any previous session state (prevents session fixation and
        # stale CSRF tokens), then start a fresh, time-limited session.
        logout_user()
        session.clear()
        login_user(user, remember=False, fresh=True)
        session.permanent = True
        session[AUTH_TIME_KEY] = time.time()

        record_auth_event(db, AuditActionEnum.LOGIN_SUCCESS, user=user)
        db.commit()

        payload = _session_payload(user)
        payload["csrf_token"] = generate_csrf()  # new session -> new token
        return success_response(data=payload, message="Signed in successfully")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@auth_bp.route("/logout", methods=["POST"])
@public  # callable with an expired session; still CSRF-protected
def logout():
    db = get_db_session()
    try:
        if current_user.is_authenticated:
            record_auth_event(db, AuditActionEnum.LOGOUT, user=current_user)
            db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    logout_user()
    session.clear()
    return success_response(data={"csrf_token": generate_csrf()}, message="Signed out")


@auth_bp.route("/me", methods=["GET"])
@login_required_api
@allowed_during_password_change
def me():
    return success_response(data=_session_payload(current_user))


def _wrong_current_password(response) -> bool:
    if response.status_code != 400:
        return False
    body = response.get_json(silent=True) or {}
    return body.get("code") == "INVALID_CURRENT_PASSWORD"


def _change_password_rate_key() -> str:
    return f"change-password:{current_user.get_id().split(':', 1)[0]}"


@auth_bp.route("/change-password", methods=["POST"])
@login_required_api
@allowed_during_password_change
@limiter.limit(
    lambda: current_app.config["LOGIN_RATE_LIMIT_PER_USERNAME"],
    key_func=_change_password_rate_key,
    deduct_when=_wrong_current_password,
)
def change_password():
    """Change the signed-in user's own password (self-service and first login).

    Session behaviour on success:
      * Every other session of this user stops working on its next request:
        session cookies carry a fingerprint of the password hash, which has
        now changed (the existing revocation mechanism).
      * The current session is re-issued securely: the old session data is
        cleared, a new signed cookie bound to the new hash is set, and a new
        CSRF token is returned. Replaying the previous cookie is rejected.
      * The absolute 8-hour lifetime still counts from the original sign-in.
    The account is always taken from the session — never from the request.
    """
    user_id = int(current_user.get_id().split(":", 1)[0])
    started = session.get(AUTH_TIME_KEY)
    data = request.get_json(silent=True)
    db = get_db_session()
    try:
        try:
            user = user_admin_service.change_own_password(db, user_id, data)
        except user_admin_service.UserAdminError as err:
            return error_response(message=err.message, errors=err.problems or None,
                                  status_code=err.status, code=err.code)

        logout_user()
        session.clear()
        login_user(user, remember=False, fresh=True)
        session.permanent = True
        session[AUTH_TIME_KEY] = started if isinstance(started, (int, float)) else time.time()

        payload = _session_payload(user)
        payload["csrf_token"] = generate_csrf()
        return success_response(data=payload, message="Password changed")
    finally:
        db.close()
