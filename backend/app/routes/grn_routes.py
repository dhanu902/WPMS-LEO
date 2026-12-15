"""Goods Received Note API (Step 9.2). There is intentionally no DELETE."""
from flask import Blueprint, request
from flask_login import current_user

from ..security.permissions import Permission, require_permission
from ..services.grn_service import GrnService
from ..utils.responses import success_response
from ._service_errors import db_session, handles_service_errors

grn_bp = Blueprint("grns", __name__, url_prefix="/api/v1/grns")


def _body():
    return request.get_json(silent=True) or {}


@grn_bp.route("", methods=["GET"])
@require_permission(Permission.GRNS_READ)
@handles_service_errors
def list_grns():
    rows, meta = GrnService.list_grns(db_session(), request.args)
    return success_response(data=rows, meta=meta)


@grn_bp.route("/<int:grn_id>", methods=["GET"])
@require_permission(Permission.GRNS_READ)
@handles_service_errors
def get_grn(grn_id: int):
    return success_response(data=GrnService.get_grn(db_session(), grn_id))


@grn_bp.route("", methods=["POST"])
@require_permission(Permission.GRNS_WRITE)
@handles_service_errors
def create_grn():
    grn = GrnService.create_draft(db_session(), _body(), current_user.id)
    return success_response(data=grn, message=f"Draft {grn['grn_number']} saved", status_code=201)


@grn_bp.route("/<int:grn_id>", methods=["PUT"])
@require_permission(Permission.GRNS_WRITE)
@handles_service_errors
def update_grn(grn_id: int):
    grn = GrnService.update_draft(db_session(), grn_id, _body())
    return success_response(data=grn, message=f"Draft {grn['grn_number']} saved")


@grn_bp.route("/<int:grn_id>/confirm", methods=["POST"])
@require_permission(Permission.GRNS_CONFIRM)
@handles_service_errors
def confirm_grn(grn_id: int):
    grn = GrnService.confirm(db_session(), grn_id, _body(), current_user.id)
    return success_response(data=grn, message=f"{grn['grn_number']} confirmed")


@grn_bp.route("/<int:grn_id>/cancel", methods=["POST"])
@require_permission(Permission.GRNS_WRITE)
@handles_service_errors
def cancel_grn(grn_id: int):
    grn = GrnService.cancel(db_session(), grn_id, _body(), current_user.id)
    return success_response(data=grn, message=f"{grn['grn_number']} cancelled")
