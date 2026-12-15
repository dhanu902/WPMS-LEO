from typing import Any, Optional, Dict
from flask import jsonify, Response


def success_response(
    data: Any = None,
    message: str = "Operation successful",
    status_code: int = 200,
    meta: Optional[Dict[str, Any]] = None
) -> tuple[Response, int]:
    payload = {
        "success": True,
        "message": message,
        "data": data,
        "errors": None
    }
    if meta is not None:
        payload["meta"] = meta
    return jsonify(payload), status_code


def error_response(
    message: str = "An error occurred",
    errors: Any = None,
    status_code: int = 400,
    code: Optional[str] = None,
) -> tuple[Response, int]:
    """JSON error envelope. ``code`` is a stable machine-readable identifier
    (e.g. AUTH_REQUIRED, SESSION_EXPIRED, FORBIDDEN, CSRF_FAILED,
    RATE_LIMITED) the frontend can branch on."""
    payload = {
        "success": False,
        "message": message,
        "data": None,
        "errors": errors
    }
    if code:
        payload["code"] = code
    return jsonify(payload), status_code
