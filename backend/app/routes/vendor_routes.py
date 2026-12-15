from flask import Blueprint, request, current_app
from ..services.vendor_service import VendorService
from ..utils.responses import success_response, error_response
from ..security.permissions import Permission, require_permission

vendor_bp = Blueprint("vendors", __name__, url_prefix="/api/v1/vendors")


def get_db_session():
    return current_app.extensions["sqlalchemy_session"]()


@vendor_bp.route("", methods=["GET"])
@require_permission(Permission.VENDORS_READ)
def get_vendors():
    active_only = request.args.get("active_only", "false").lower() == "true"
    session = get_db_session()
    try:
        vendors = VendorService.list_vendors(session, active_only=active_only)
        return success_response(data=vendors, meta={"total": len(vendors)})
    finally:
        session.close()


@vendor_bp.route("/<int:vendor_id>", methods=["GET"])
@require_permission(Permission.VENDORS_READ)
def get_vendor(vendor_id: int):
    session = get_db_session()
    try:
        vendor = VendorService.get_vendor_by_id(session, vendor_id)
        if not vendor:
            return error_response(message="Vendor not found", status_code=404)
        return success_response(data=vendor)
    finally:
        session.close()


@vendor_bp.route("", methods=["POST"])
@require_permission(Permission.VENDORS_WRITE)
def create_vendor():
    data = request.get_json() or {}
    session = get_db_session()
    try:
        vendor, err = VendorService.create_vendor(session, data)
        if err:
            return error_response(message=err, status_code=400)
        return success_response(data=vendor, message="Vendor registered successfully", status_code=201)
    finally:
        session.close()


@vendor_bp.route("/<int:vendor_id>", methods=["PUT"])
@require_permission(Permission.VENDORS_WRITE)
def update_vendor(vendor_id: int):
    data = request.get_json() or {}
    session = get_db_session()
    try:
        vendor, err = VendorService.update_vendor(session, vendor_id, data)
        if err:
            status_code = 404 if err == "Vendor not found" else 400
            return error_response(message=err, status_code=status_code)
        return success_response(data=vendor, message="Vendor updated successfully")
    finally:
        session.close()


@vendor_bp.route("/<int:vendor_id>", methods=["DELETE"])
@require_permission(Permission.VENDORS_WRITE)
def delete_vendor(vendor_id: int):
    session = get_db_session()
    try:
        ok, err = VendorService.delete_vendor(session, vendor_id)
        if not ok:
            return error_response(message=err or "Deletion failed", status_code=404)
        return success_response(message="Vendor deactivated successfully")
    finally:
        session.close()
