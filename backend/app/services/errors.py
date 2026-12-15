"""Typed service errors, translated to the JSON error envelope by routes."""
from __future__ import annotations

from typing import Any, Optional


class ServiceError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status_code: int = 400,
        code: str = "VALIDATION_ERROR",
        errors: Optional[Any] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
        self.errors = errors


def not_found(what: str) -> ServiceError:
    return ServiceError(f"{what} not found", status_code=404, code="NOT_FOUND")


def conflict(message: str, code: str = "CONFLICT", errors: Optional[Any] = None) -> ServiceError:
    return ServiceError(message, status_code=409, code=code, errors=errors)
