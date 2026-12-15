from flask import Blueprint, request, current_app
from ..services.chemical_service import ChemicalService
from ..models.chemical import ChemicalCategoryEnum
from ..utils.responses import success_response, error_response
from ..security.permissions import Permission, require_permission

chemical_bp = Blueprint("chemicals", __name__, url_prefix="/api/v1/chemicals")


def get_db_session():
    return current_app.extensions["sqlalchemy_session"]()


@chemical_bp.route("", methods=["GET"])
@require_permission(Permission.CHEMICALS_READ)
def get_chemicals():
    category = request.args.get("category")
    active_only = request.args.get("active_only", "false").lower() == "true"
    session = get_db_session()
    try:
        chemicals = ChemicalService.list_chemicals(session, category=category, active_only=active_only)
        return success_response(data=chemicals, meta={"total": len(chemicals)})
    finally:
        session.close()


@chemical_bp.route("/categories", methods=["GET"])
@require_permission(Permission.CHEMICALS_READ)
def get_categories():
    categories = [c.value for c in ChemicalCategoryEnum]
    return success_response(data=categories)


@chemical_bp.route("/locations", methods=["GET"])
@require_permission(Permission.CHEMICALS_READ)
def get_locations():
    session = get_db_session()
    try:
        locations = ChemicalService.list_locations(session)
        return success_response(data=locations)
    finally:
        session.close()


@chemical_bp.route("/<int:chemical_id>", methods=["GET"])
@require_permission(Permission.CHEMICALS_READ)
def get_chemical(chemical_id: int):
    session = get_db_session()
    try:
        chemical = ChemicalService.get_chemical_by_id(session, chemical_id)
        if not chemical:
            return error_response(message="Chemical item not found", status_code=404)
        return success_response(data=chemical)
    finally:
        session.close()


@chemical_bp.route("", methods=["POST"])
@require_permission(Permission.CHEMICALS_WRITE)
def create_chemical():
    data = request.get_json() or {}
    session = get_db_session()
    try:
        chemical, err = ChemicalService.create_chemical(session, data)
        if err:
            return error_response(message=err, status_code=400)
        return success_response(data=chemical, message="Chemical registered successfully", status_code=201)
    finally:
        session.close()


@chemical_bp.route("/<int:chemical_id>", methods=["PUT"])
@require_permission(Permission.CHEMICALS_WRITE)
def update_chemical(chemical_id: int):
    data = request.get_json() or {}
    session = get_db_session()
    try:
        chemical, err = ChemicalService.update_chemical(session, chemical_id, data)
        if err:
            status_code = 404 if err == "Chemical item not found" else 400
            return error_response(message=err, status_code=status_code)
        return success_response(data=chemical, message="Chemical updated successfully")
    finally:
        session.close()


@chemical_bp.route("/<int:chemical_id>", methods=["DELETE"])
@require_permission(Permission.CHEMICALS_WRITE)
def delete_chemical(chemical_id: int):
    session = get_db_session()
    try:
        ok, err = ChemicalService.delete_chemical(session, chemical_id)
        if not ok:
            return error_response(message=err or "Deletion failed", status_code=404)
        return success_response(message="Chemical deactivated successfully")
    finally:
        session.close()
