"""Shared helper: run a service call and map ServiceError to the error envelope."""
from __future__ import annotations

from functools import wraps
from typing import Callable

from flask import current_app

from ..services.errors import ServiceError
from ..utils.responses import error_response


def db_session():
    return current_app.extensions["sqlalchemy_session"]()


def handles_service_errors(view: Callable) -> Callable:
    @wraps(view)
    def wrapper(*args, **kwargs):
        try:
            return view(*args, **kwargs)
        except ServiceError as exc:
            db_session().rollback()
            return error_response(message=exc.message, errors=exc.errors,
                                  status_code=exc.status_code, code=exc.code)
    return wrapper
