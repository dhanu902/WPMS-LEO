"""
Administrator user management API — ADMIN only (permission ``users:manage``).

    GET    /api/v1/admin/users                       list (q, role, status filters)
    GET    /api/v1/admin/users/<id>                  details
    POST   /api/v1/admin/users                       create employee
    PATCH  /api/v1/admin/users/<id>                  edit username / full name / email
    PUT    /api/v1/admin/users/<id>/roles            replace role set
    PATCH  /api/v1/admin/users/<id>/status           activate / deactivate
    POST   /api/v1/admin/users/<id>/reset-password   set a temporary password

There is no public registration and no permanent deletion (soft
deactivation only). All modifying requests are CSRF-protected.
"""
from flask import Blueprint, current_app, request
from flask_login import current_user

from ..security.permissions import Permission, require_permission
from ..services import user_admin_service as svc
from ..utils.responses import error_response, success_response

admin_user_bp = Blueprint("admin_users", __name__, url_prefix="/api/v1/admin/users")


def get_db_session():
    return current_app.extensions["sqlalchemy_session"]()


def _actor_id() -> int:
    return int(current_user.get_id().split(":", 1)[0])


def _run(operation, *, status_code=200, message="Operation successful"):
    db = get_db_session()
    try:
        return success_response(data=operation(db), message=message, status_code=status_code)
    except svc.UserAdminError as err:
        return error_response(message=err.message, errors=err.problems or None,
                              status_code=err.status, code=err.code)
    finally:
        db.close()


@admin_user_bp.route("", methods=["GET"])
@require_permission(Permission.USERS_MANAGE)
def list_users():
    actor = _actor_id()
    args = request.args
    return _run(lambda db: svc.list_users(
        db, actor_id=actor, search=args.get("q", ""), role=args.get("role", ""),
        status=args.get("status", "all"),
    ))


@admin_user_bp.route("/<int:user_id>", methods=["GET"])
@require_permission(Permission.USERS_MANAGE)
def get_user(user_id: int):
    actor = _actor_id()
    return _run(lambda db: svc.get_user(db, user_id, actor_id=actor))


@admin_user_bp.route("", methods=["POST"])
@require_permission(Permission.USERS_MANAGE)
def create_user():
    actor, data = _actor_id(), request.get_json(silent=True)
    return _run(lambda db: svc.create_user(db, data, actor_id=actor),
                status_code=201, message="Employee account created")


@admin_user_bp.route("/<int:user_id>", methods=["PATCH"])
@require_permission(Permission.USERS_MANAGE)
def update_user(user_id: int):
    actor, data = _actor_id(), request.get_json(silent=True)
    return _run(lambda db: svc.update_profile(db, user_id, data, actor_id=actor),
                message="Employee details updated")


@admin_user_bp.route("/<int:user_id>/roles", methods=["PUT"])
@require_permission(Permission.USERS_MANAGE)
def set_roles(user_id: int):
    actor, data = _actor_id(), request.get_json(silent=True)
    return _run(lambda db: svc.set_roles(db, user_id, data, actor_id=actor),
                message="Roles updated")


@admin_user_bp.route("/<int:user_id>/status", methods=["PATCH"])
@require_permission(Permission.USERS_MANAGE)
def set_status(user_id: int):
    actor, data = _actor_id(), request.get_json(silent=True)
    return _run(lambda db: svc.set_status(db, user_id, data, actor_id=actor),
                message="Account status updated")


@admin_user_bp.route("/<int:user_id>/reset-password", methods=["POST"])
@require_permission(Permission.USERS_MANAGE)
def reset_password(user_id: int):
    actor, data = _actor_id(), request.get_json(silent=True)
    return _run(lambda db: svc.reset_password(db, user_id, data, actor_id=actor),
                message="Temporary password set. The employee must change it at next sign-in.")
