"""Garment style master API (Step 9.2). Styles are never deleted."""
from flask import Blueprint, request

from ..security.permissions import Permission, require_permission
from ..services.style_service import StyleService
from ..utils.responses import success_response
from ._service_errors import db_session, handles_service_errors

style_bp = Blueprint("garment_styles", __name__, url_prefix="/api/v1/garment-styles")


@style_bp.route("", methods=["GET"])
@require_permission(Permission.STYLES_READ)
@handles_service_errors
def list_styles():
    rows, meta = StyleService.list_styles(db_session(), request.args)
    return success_response(data=rows, meta=meta)


@style_bp.route("/<int:style_id>", methods=["GET"])
@require_permission(Permission.STYLES_READ)
@handles_service_errors
def get_style(style_id: int):
    return success_response(data=StyleService.get_style(db_session(), style_id))


@style_bp.route("", methods=["POST"])
@require_permission(Permission.STYLES_WRITE)
@handles_service_errors
def create_style():
    style, reused = StyleService.create_or_reuse(db_session(), request.get_json(silent=True) or {})
    if reused:
        return success_response(
            data=style, message="This style already exists for the customer; the existing style was used.",
            meta={"reused": True},
        )
    return success_response(data=style, message="Garment style registered", status_code=201,
                            meta={"reused": False})


@style_bp.route("/<int:style_id>", methods=["PUT"])
@require_permission(Permission.STYLES_WRITE)
@handles_service_errors
def update_style(style_id: int):
    style = StyleService.update_style(db_session(), style_id, request.get_json(silent=True) or {})
    return success_response(data=style, message="Garment style updated")


@style_bp.route("/<int:style_id>/status", methods=["PATCH"])
@require_permission(Permission.STYLES_WRITE)
@handles_service_errors
def set_style_status(style_id: int):
    style = StyleService.set_status(db_session(), style_id, request.get_json(silent=True) or {})
    return success_response(data=style, message="Style activated" if style["is_active"] else "Style deactivated")
