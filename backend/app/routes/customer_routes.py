from flask import Blueprint, request, current_app
from ..services.customer_service import CustomerService
from ..utils.responses import success_response, error_response
from ..security.permissions import Permission, require_permission
from ._service_errors import handles_service_errors

customer_bp = Blueprint("customers", __name__, url_prefix="/api/v1/customers")


def get_db_session():
    return current_app.extensions["sqlalchemy_session"]()


@customer_bp.route("", methods=["GET"])
@require_permission(Permission.CUSTOMERS_READ)
def get_customers():
    active_only = request.args.get("active_only", "false").lower() == "true"
    session = get_db_session()
    try:
        customers = CustomerService.list_customers(session, active_only=active_only)
        return success_response(data=customers, meta={"total": len(customers)})
    finally:
        session.close()


@customer_bp.route("/<int:customer_id>", methods=["GET"])
@require_permission(Permission.CUSTOMERS_READ)
def get_customer(customer_id: int):
    session = get_db_session()
    try:
        customer = CustomerService.get_customer_by_id(session, customer_id)
        if not customer:
            return error_response(message="Customer not found", status_code=404)
        return success_response(data=customer)
    finally:
        session.close()


@customer_bp.route("", methods=["POST"])
@require_permission(Permission.CUSTOMERS_WRITE)
@handles_service_errors
def create_customer():
    customer = CustomerService.create_customer(get_db_session(), request.get_json(silent=True) or {})
    return success_response(data=customer, message="Customer created successfully", status_code=201)


@customer_bp.route("/<int:customer_id>", methods=["PUT"])
@require_permission(Permission.CUSTOMERS_WRITE)
@handles_service_errors
def update_customer(customer_id: int):
    """Partial update of customer details (status has its own endpoint)."""
    customer = CustomerService.update_customer(get_db_session(), customer_id, request.get_json(silent=True) or {})
    return success_response(data=customer, message="Customer updated successfully")


@customer_bp.route("/<int:customer_id>/status", methods=["PATCH"])
@require_permission(Permission.CUSTOMERS_WRITE)
@handles_service_errors
def set_customer_status(customer_id: int):
    customer = CustomerService.set_status(get_db_session(), customer_id, request.get_json(silent=True) or {})
    return success_response(
        data=customer,
        message="Customer activated" if customer["is_active"] else "Customer deactivated",
    )


@customer_bp.route("/<int:customer_id>", methods=["DELETE"])
@require_permission(Permission.CUSTOMERS_WRITE)
def delete_customer(customer_id: int):
    session = get_db_session()
    try:
        ok, err = CustomerService.delete_customer(session, customer_id)
        if not ok:
            return error_response(message=err or "Deletion failed", status_code=404)
        return success_response(message="Customer deactivated successfully")
    finally:
        session.close()


@customer_bp.route("/<int:customer_id>/styles", methods=["POST"])
@require_permission(Permission.STYLES_WRITE)
@handles_service_errors
def add_customer_style(customer_id: int):
    """Legacy alias of POST /garment-styles (kept for compatibility)."""
    style, reused = CustomerService.add_style(get_db_session(), customer_id, request.get_json(silent=True) or {})
    if reused:
        return success_response(data=style, message="Existing garment style reused", meta={"reused": True})
    return success_response(data=style, message="Garment style registered successfully", status_code=201,
                            meta={"reused": False})


@customer_bp.route("/<int:customer_id>/rates", methods=["POST"])
@require_permission(Permission.CUSTOMERS_WRITE)
def add_customer_rate(customer_id: int):
    data = request.get_json() or {}
    session = get_db_session()
    try:
        rate, err = CustomerService.add_process_rate(session, customer_id, data)
        if err:
            return error_response(message=err, status_code=400)
        return success_response(data=rate, message="Process rate card established successfully", status_code=201)
    finally:
        session.close()
