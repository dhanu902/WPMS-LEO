"""Production Lot API (Step 9.3.1). There is intentionally no DELETE.

GET  /api/v1/production-lots                     list (q, status, customer_id, grn_item_id, sort, page, page_size)
GET  /api/v1/production-lots/summary             global KPI totals (filters do not apply)
GET  /api/v1/production-lots/available-items     confirmed GRN items with allocation summary
GET  /api/v1/production-lots/<id>                detail with current allocation context
POST /api/v1/production-lots                     create a DRAFT lot
PUT  /api/v1/production-lots/<id>                partial update of a DRAFT lot (version required)
POST /api/v1/production-lots/<id>/cancel         cancel a DRAFT lot (version + reason required)
"""
from flask import Blueprint, request
from flask_login import current_user

from ..security.permissions import Permission, require_permission
from ..services.production_lot_service import ProductionLotService
from ..utils.responses import success_response
from ._service_errors import db_session, handles_service_errors

production_lot_bp = Blueprint("production_lots", __name__, url_prefix="/api/v1/production-lots")


def _body():
    return request.get_json(silent=True)


@production_lot_bp.route("", methods=["GET"])
@require_permission(Permission.PRODUCTION_LOTS_READ)
@handles_service_errors
def list_lots():
    rows, meta = ProductionLotService.list_lots(db_session(), request.args)
    return success_response(data=rows, meta=meta)


@production_lot_bp.route("/summary", methods=["GET"])
@require_permission(Permission.PRODUCTION_LOTS_READ)
@handles_service_errors
def summary():
    return success_response(data=ProductionLotService.summary(db_session()))


@production_lot_bp.route("/available-items", methods=["GET"])
@require_permission(Permission.PRODUCTION_LOTS_READ)
@handles_service_errors
def available_items():
    rows, meta = ProductionLotService.list_available_items(db_session(), request.args)
    return success_response(data=rows, meta=meta)


@production_lot_bp.route("/<int:lot_id>", methods=["GET"])
@require_permission(Permission.PRODUCTION_LOTS_READ)
@handles_service_errors
def get_lot(lot_id: int):
    return success_response(data=ProductionLotService.get_lot(db_session(), lot_id))


@production_lot_bp.route("", methods=["POST"])
@require_permission(Permission.PRODUCTION_LOTS_WRITE)
@handles_service_errors
def create_lot():
    lot = ProductionLotService.create_draft(db_session(), _body(), current_user.id)
    return success_response(data=lot, message=f"Production lot {lot['lot_number']} created", status_code=201)


@production_lot_bp.route("/<int:lot_id>", methods=["PUT"])
@require_permission(Permission.PRODUCTION_LOTS_WRITE)
@handles_service_errors
def update_lot(lot_id: int):
    lot = ProductionLotService.update_draft(db_session(), lot_id, _body(), current_user.id)
    return success_response(data=lot, message=f"Production lot {lot['lot_number']} saved")


@production_lot_bp.route("/<int:lot_id>/cancel", methods=["POST"])
@require_permission(Permission.PRODUCTION_LOTS_WRITE)
@handles_service_errors
def cancel_lot(lot_id: int):
    lot = ProductionLotService.cancel(db_session(), lot_id, _body(), current_user.id)
    return success_response(data=lot, message=f"Production lot {lot['lot_number']} cancelled")
