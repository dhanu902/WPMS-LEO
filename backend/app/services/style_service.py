"""
Garment style master (Step 9.2).

Style numbers belong to the customer: they are stored exactly as entered
(outer whitespace trimmed) and never generated or rewritten by the system.

Uniqueness policy — ``normalize_style_code``:
    case-insensitive and whitespace-insensitive (runs of spaces collapse);
    punctuation and leading zeros ARE significant.
    "abc-001", " ABC-001 " and "Abc-001" are the same style;
    "ABC001", "ABC-01" and "ABC-001" are different styles.
The normalised key is stored in garment_styles.style_code_key and protected
by UNIQUE(customer_id, style_code_key), so the rule holds even under
concurrent requests.

Re-entering an existing style reuses it (no duplicate is created).
Styles are never deleted: they are deactivated, so history stays intact.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models.customer import Customer, GarmentStyle, normalize_style_code
from ..models.grn import GrnItem
from .errors import ServiceError, conflict, not_found

STYLE_CODE_MAX = 60
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
_TEXT_LIMITS = {
    "style_name": 150,
    "style_description": 200,
    "garment_type": 50,
    "fabric_spec": 150,
}
DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 200


def clean_style_code(raw: Any) -> str:
    """Validate a customer style number and return it as it will be stored."""
    if raw is None or not isinstance(raw, (str, int)):
        raise ServiceError("Style number is required", errors={"style_code": "Required"})
    code = str(raw).strip()
    if not code:
        raise ServiceError("Style number is required", errors={"style_code": "Required"})
    if _CONTROL_CHARS.search(code):
        raise ServiceError("Style number contains invalid characters",
                           errors={"style_code": "Invalid characters"})
    if len(code) > STYLE_CODE_MAX:
        raise ServiceError(f"Style number must be at most {STYLE_CODE_MAX} characters",
                           errors={"style_code": f"Max {STYLE_CODE_MAX} characters"})
    return code


def _optional_text(data: Dict[str, Any], field: str) -> Optional[str]:
    value = data.get(field)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ServiceError(f"{field} must be text", errors={field: "Must be text"})
    value = value.strip()
    if len(value) > _TEXT_LIMITS[field]:
        raise ServiceError(f"{field} must be at most {_TEXT_LIMITS[field]} characters",
                           errors={field: f"Max {_TEXT_LIMITS[field]} characters"})
    return value or None


def _weight(value: Any) -> Decimal:
    try:
        weight = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ServiceError("Standard unit weight must be a number",
                           errors={"standard_unit_weight_kg": "Must be a number"})
    if not weight.is_finite() or weight <= 0 or weight >= 1000:
        raise ServiceError("Standard unit weight must be between 0 and 999.999 kg",
                           errors={"standard_unit_weight_kg": "Out of range"})
    return weight.quantize(Decimal("0.001"))


def _int_id(value: Any, field: str) -> int:
    if isinstance(value, bool):
        raise ServiceError(f"{field} must be an integer", errors={field: "Must be an integer"})
    try:
        result = int(str(value).strip())
    except (TypeError, ValueError):
        raise ServiceError(f"{field} must be an integer", errors={field: "Must be an integer"})
    if result <= 0:
        raise ServiceError(f"{field} must be positive", errors={field: "Must be positive"})
    return result


def style_dict(style: GarmentStyle, *, in_use: Optional[bool] = None) -> Dict[str, Any]:
    data = style.to_dict()
    customer = style.customer
    data["customer_code"] = customer.code if customer else None
    data["customer_name"] = customer.company_name if customer else None
    if in_use is not None:
        data["in_use"] = in_use
    return data


def style_in_use(session: Session, style_id: int) -> bool:
    return session.scalar(
        select(func.count()).select_from(GrnItem).where(GrnItem.style_id == style_id)
    ) > 0


def find_by_code(session: Session, customer_id: int, code: str) -> Optional[GarmentStyle]:
    return session.scalar(select(GarmentStyle).where(
        GarmentStyle.customer_id == customer_id,
        GarmentStyle.style_code_key == normalize_style_code(code),
    ))


class StyleService:
    @staticmethod
    def list_styles(session: Session, args: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        stmt = select(GarmentStyle).join(Customer, Customer.id == GarmentStyle.customer_id)
        if args.get("customer_id"):
            stmt = stmt.where(GarmentStyle.customer_id == _int_id(args["customer_id"], "customer_id"))
        status = (args.get("status") or "all").lower()
        if status == "active":
            stmt = stmt.where(GarmentStyle.is_active.is_(True))
        elif status == "inactive":
            stmt = stmt.where(GarmentStyle.is_active.is_(False))
        elif status != "all":
            raise ServiceError("status must be active, inactive or all")
        q = (args.get("q") or "").strip()
        if q:
            if len(q) > 100:
                raise ServiceError("Search text is too long")
            key = normalize_style_code(q)
            like = f"%{key.replace('%', '').replace('_', '')}%"
            stmt = stmt.where(or_(
                GarmentStyle.style_code_key.like(like),
                func.upper(GarmentStyle.style_name).like(like),
                func.upper(Customer.company_name).like(like),
                func.upper(Customer.code).like(like),
            ))
        total = session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
        page, size = _paging(args)
        rows = session.scalars(
            stmt.order_by(Customer.company_name, GarmentStyle.style_code_key)
            .offset((page - 1) * size).limit(size)
        ).all()
        return [style_dict(s) for s in rows], {"total": total, "page": page, "page_size": size}

    @staticmethod
    def get_style(session: Session, style_id: int) -> Dict[str, Any]:
        style = session.get(GarmentStyle, style_id)
        if not style:
            raise not_found("Garment style")
        return style_dict(style, in_use=style_in_use(session, style.id))

    @staticmethod
    def create_or_reuse(session: Session, data: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        """Register a style, or return the existing one with the same number.

        Returns (style, reused). An existing but INACTIVE style is not
        silently reused: the caller is told to reactivate it (409).
        """
        if not isinstance(data, dict):
            raise ServiceError("Invalid request body")
        customer_id = _int_id(data.get("customer_id"), "customer_id")
        customer = session.get(Customer, customer_id)
        if not customer:
            raise not_found("Customer")
        code = clean_style_code(data.get("style_code"))

        existing = find_by_code(session, customer_id, code)
        if existing:
            return _reuse(existing), True

        if not customer.is_active:
            raise conflict("Customer is inactive; new styles cannot be registered", "CUSTOMER_INACTIVE")

        # "description" is accepted as an alias of style_description.
        if "style_description" not in data and "description" in data:
            data = dict(data, style_description=data["description"])
        style = GarmentStyle(
            customer_id=customer_id,
            style_code=code,
            style_code_key=normalize_style_code(code),
            style_name=_optional_text(data, "style_name"),
            style_description=_optional_text(data, "style_description"),
            garment_type=_optional_text(data, "garment_type"),
            fabric_spec=_optional_text(data, "fabric_spec"),
            standard_unit_weight_kg=_weight(data.get("standard_unit_weight_kg", "0.650")),
            is_active=True,
        )
        session.add(style)
        try:
            session.commit()
        except IntegrityError:
            # A concurrent request registered the same style first: reuse it.
            session.rollback()
            existing = find_by_code(session, customer_id, code)
            if existing is None:
                raise
            return _reuse(existing), True
        session.refresh(style)
        return style_dict(style, in_use=False), False

    @staticmethod
    def update_style(session: Session, style_id: int, data: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(data, dict):
            raise ServiceError("Invalid request body")
        style = session.get(GarmentStyle, style_id)
        if not style:
            raise not_found("Garment style")
        if "customer_id" in data and data["customer_id"] not in (None, ""):
            if _int_id(data["customer_id"], "customer_id") != style.customer_id:
                raise ServiceError("A style cannot be moved to another customer",
                                   errors={"customer_id": "Cannot be changed"})
        if "is_active" in data:
            raise ServiceError("Use the status endpoint to activate or deactivate a style")

        if "style_code" in data:
            code = clean_style_code(data["style_code"])
            if code != style.style_code:
                if style_in_use(session, style.id):
                    raise conflict(
                        "This style number is already used on a goods received note and cannot be changed",
                        "STYLE_IN_USE",
                    )
                other = find_by_code(session, style.customer_id, code)
                if other is not None and other.id != style.id:
                    raise conflict(
                        f"Style '{other.style_code}' already exists for this customer",
                        "DUPLICATE_STYLE",
                    )
                style.style_code = code
                style.style_code_key = normalize_style_code(code)

        if "style_description" not in data and "description" in data:
            data = dict(data, style_description=data["description"])
        for field in _TEXT_LIMITS:
            if field in data:
                setattr(style, field, _optional_text(data, field))
        if "standard_unit_weight_kg" in data:
            style.standard_unit_weight_kg = _weight(data["standard_unit_weight_kg"])
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            raise conflict("Another style with this number already exists for this customer",
                           "DUPLICATE_STYLE")
        session.refresh(style)
        return style_dict(style, in_use=style_in_use(session, style.id))

    @staticmethod
    def set_status(session: Session, style_id: int, data: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(data, dict) or not isinstance(data.get("is_active"), bool):
            raise ServiceError("is_active (true or false) is required", errors={"is_active": "Required"})
        style = session.get(GarmentStyle, style_id)
        if not style:
            raise not_found("Garment style")
        if data["is_active"] and not style.customer.is_active:
            raise conflict("Customer is inactive; reactivate the customer first", "CUSTOMER_INACTIVE")
        if style.is_active != data["is_active"]:
            style.is_active = data["is_active"]
            session.commit()
            session.refresh(style)
        return style_dict(style, in_use=style_in_use(session, style.id))


def _reuse(existing: GarmentStyle) -> Dict[str, Any]:
    if not existing.is_active:
        raise conflict(
            f"Style '{existing.style_code}' already exists for this customer but is inactive. "
            "Reactivate it instead of registering it again.",
            "STYLE_INACTIVE",
            errors={"style_id": existing.id},
        )
    return style_dict(existing)


def _paging(args: Dict[str, Any]) -> Tuple[int, int]:
    def num(name, default):
        raw = args.get(name)
        if raw in (None, ""):
            return default
        try:
            value = int(raw)
        except (TypeError, ValueError):
            raise ServiceError(f"{name} must be an integer")
        if value < 1:
            raise ServiceError(f"{name} must be at least 1")
        return value
    return num("page", 1), min(num("page_size", DEFAULT_PAGE_SIZE), MAX_PAGE_SIZE)
