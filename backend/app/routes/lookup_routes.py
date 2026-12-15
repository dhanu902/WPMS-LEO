"""Small read-only lookups shared by several screens.

Customer lookup: the style and GRN screens need to pick a customer, but
storekeepers do not hold customers:read (which exposes credit limits,
tax numbers, etc.). This returns only id, code, name and status.
"""
from flask import Blueprint, request
from sqlalchemy import select

from ..models.customer import Customer
from ..security.permissions import Permission, require_any_permission
from ..utils.responses import success_response
from ._service_errors import db_session

lookup_bp = Blueprint("lookups", __name__, url_prefix="/api/v1/lookups")


@lookup_bp.route("/customers", methods=["GET"])
@require_any_permission(Permission.STYLES_READ, Permission.GRNS_READ, Permission.CUSTOMERS_READ,
                        Permission.PRODUCTION_LOTS_READ)
def customer_lookup():
    stmt = select(Customer).order_by(Customer.company_name)
    if request.args.get("active_only", "false").lower() == "true":
        stmt = stmt.where(Customer.is_active.is_(True))
    rows = [
        {"id": c.id, "code": c.code, "company_name": c.company_name, "is_active": bool(c.is_active)}
        for c in db_session().scalars(stmt)
    ]
    return success_response(data=rows, meta={"total": len(rows)})
