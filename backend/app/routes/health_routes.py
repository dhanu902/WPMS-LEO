from flask import Blueprint
from ..utils.responses import success_response
from ..security.permissions import public

health_bp = Blueprint("health", __name__, url_prefix="/api/v1")


@health_bp.route("/health", methods=["GET"])
@public
def health_check():
    return success_response(
        data={
            "service": "Washing Plant Management System API",
            "version": "1.0.0-phase1",
            "status": "HEALTHY",
            "phase": "Phase 1 - Master Data & Foundations"
        },
        message="System is operational"
    )
