import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session
from sqlalchemy import select, and_, or_
from sqlalchemy.exc import IntegrityError

from ..models.customer import Customer, GarmentStyle, CustomerProcessRate
from .errors import ServiceError, conflict, not_found
from ..models.process import ProcessDefinition
from ..utils.validators import validate_required_fields, validate_email, parse_decimal


# ---------------------------------------------------------------------------
# Customer field validation (shared by create and update)
# ---------------------------------------------------------------------------

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")   # newlines/tabs allowed in addresses
CODE_MAX = 20
# field -> (max length, required)
_TEXT_FIELDS = {
    "company_name": (150, True),
    "billing_address": (1000, True),
    "contact_person": (100, False),
    "email": (120, False),
    "phone": (30, False),
    "tax_number": (50, False),
}
MAX_PAYMENT_TERMS = 3650
MAX_CREDIT_LIMIT = Decimal("999999999999.99")   # NUMERIC(14,2)


def _customer_code(raw: Any) -> str:
    if not isinstance(raw, str):
        raise ServiceError("Customer code must be text", errors={"code": "Must be text"})
    code = raw.strip().upper()
    if not code:
        raise ServiceError("Customer code is required", errors={"code": "Required"})
    if len(code) > CODE_MAX or _CONTROL.search(code) or "\n" in code or "\t" in code:
        raise ServiceError(f"Customer code must be 1-{CODE_MAX} characters without control characters",
                           errors={"code": "Invalid"})
    return code


def _strict_bool(value: Any) -> bool:
    if not isinstance(value, bool):
        raise ServiceError("is_active must be true or false", errors={"is_active": "Must be true or false"})
    return value


def _text_value(field: str, value: Any) -> Optional[str]:
    limit, required = _TEXT_FIELDS[field]
    label = field.replace("_", " ")
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise ServiceError(f"{label.capitalize()} is required", errors={field: "Required"})
        return None  # optional field cleared
    if not isinstance(value, str):
        raise ServiceError(f"{label.capitalize()} must be text", errors={field: "Must be text"})
    value = value.strip()
    if field != "billing_address":
        value = " ".join(value.split()) if field == "company_name" else value
    if len(value) > limit:
        raise ServiceError(f"{label.capitalize()} must be at most {limit} characters",
                           errors={field: f"Max {limit} characters"})
    if _CONTROL.search(value) or (field != "billing_address" and ("\n" in value or "\r" in value)):
        raise ServiceError(f"{label.capitalize()} contains invalid characters", errors={field: "Invalid characters"})
    if field == "email" and not validate_email(value):
        raise ServiceError("Invalid email address format", errors={field: "Invalid email"})
    return value


def _payment_terms(value: Any) -> int:
    if isinstance(value, bool) or value is None:
        raise ServiceError("payment_terms_days must be a whole number", errors={"payment_terms_days": "Whole number"})
    if isinstance(value, float):
        if not value.is_integer():
            raise ServiceError("payment_terms_days must be a whole number",
                               errors={"payment_terms_days": "Whole number"})
        value = int(value)
    if isinstance(value, str):
        text = value.strip()
        if not text.isdigit():
            raise ServiceError("payment_terms_days must be a whole number of days (0 or more)",
                               errors={"payment_terms_days": "Whole number, 0 or more"})
        value = int(text)
    if not isinstance(value, int):
        raise ServiceError("payment_terms_days must be a whole number", errors={"payment_terms_days": "Whole number"})
    if value < 0 or value > MAX_PAYMENT_TERMS:
        raise ServiceError(f"payment_terms_days must be between 0 and {MAX_PAYMENT_TERMS}",
                           errors={"payment_terms_days": f"0-{MAX_PAYMENT_TERMS}"})
    return value


def _credit_limit(value: Any) -> Decimal:
    if isinstance(value, bool) or value is None or (isinstance(value, str) and not value.strip()):
        raise ServiceError("Invalid decimal value for credit_limit", errors={"credit_limit": "Required number"})
    try:
        amount = parse_decimal(value if not isinstance(value, str) else value.strip())
    except (ValueError, InvalidOperation):
        raise ServiceError("Invalid decimal format for credit_limit", errors={"credit_limit": "Invalid number"})
    if not amount.is_finite():
        raise ServiceError("Invalid decimal format for credit_limit", errors={"credit_limit": "Invalid number"})
    if amount < 0:
        raise ServiceError("credit_limit cannot be negative", errors={"credit_limit": "Cannot be negative"})
    if amount > MAX_CREDIT_LIMIT:
        raise ServiceError("credit_limit is too large", errors={"credit_limit": "Too large"})
    if amount != amount.quantize(Decimal("0.01")):
        raise ServiceError("credit_limit can have at most 2 decimal places", errors={"credit_limit": "Max 2 decimals"})
    return amount.quantize(Decimal("0.01"))


def _validated_fields(data: Dict[str, Any], *, creating: bool) -> Dict[str, Any]:
    """Validated values for the editable fields present in *data*.

    On create, absent optional fields get their defaults; on update, absent
    fields are simply not touched (no overwriting with defaults).
    """
    values: Dict[str, Any] = {}
    for field in _TEXT_FIELDS:
        if field in data or (creating and _TEXT_FIELDS[field][1]):
            values[field] = _text_value(field, data.get(field))
    if "payment_terms_days" in data:
        values["payment_terms_days"] = _payment_terms(data["payment_terms_days"])
    elif creating:
        values["payment_terms_days"] = 30
    if "credit_limit" in data:
        values["credit_limit"] = _credit_limit(data["credit_limit"])
    elif creating:
        values["credit_limit"] = Decimal("0.00")
    return values


class CustomerService:
    @staticmethod
    def list_customers(session: Session, active_only: bool = False) -> List[Dict[str, Any]]:
        stmt = select(Customer)
        if active_only:
            stmt = stmt.where(Customer.is_active == True)
        stmt = stmt.order_by(Customer.company_name.asc())
        customers = session.scalars(stmt).all()
        return [c.to_dict() for c in customers]

    @staticmethod
    def get_customer_by_id(session: Session, customer_id: int) -> Optional[Dict[str, Any]]:
        customer = session.get(Customer, customer_id)
        if not customer:
            return None
        res = customer.to_dict()
        res["styles"] = [s.to_dict() for s in customer.styles]
        res["rate_cards"] = [r.to_dict() for r in customer.rate_cards]
        return res

    @staticmethod
    def create_customer(session: Session, data: Dict[str, Any]) -> Dict[str, Any]:
        """Register a customer. Raises ServiceError on invalid input."""
        if not isinstance(data, dict):
            raise ServiceError("Invalid request body")
        missing = validate_required_fields(data, ["code", "company_name", "billing_address"])
        if missing:
            raise ServiceError(f"Missing required fields: {', '.join(missing)}",
                               errors={f: "Required" for f in missing})
        code = _customer_code(data["code"])
        if session.scalar(select(Customer).where(Customer.code == code)):
            raise conflict(f"Customer with code '{code}' already exists", "DUPLICATE_CUSTOMER",
                           errors={"code": "Already exists"})
        values = _validated_fields(data, creating=True)
        if "is_active" in data:
            values["is_active"] = _strict_bool(data["is_active"])
        customer = Customer(code=code, **values)
        session.add(customer)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            raise conflict(f"Customer with code '{code}' already exists", "DUPLICATE_CUSTOMER",
                           errors={"code": "Already exists"})
        session.refresh(customer)
        return customer.to_dict()

    @staticmethod
    def update_customer(session: Session, customer_id: int, data: Dict[str, Any]) -> Dict[str, Any]:
        """Partial update: only the fields present in *data* change.

        * ``code`` is immutable (sending the same value is tolerated).
        * Status is changed only through ``set_status`` (sending the current
          value is tolerated for older clients; a different value is refused).
        """
        if not isinstance(data, dict):
            raise ServiceError("Invalid request body")
        customer = session.get(Customer, customer_id)
        if not customer:
            raise not_found("Customer")
        if "code" in data and data["code"] not in (None, ""):
            if str(data["code"]).strip().upper() != customer.code:
                raise ServiceError("The customer code cannot be changed", errors={"code": "Cannot be changed"})
        if "is_active" in data:
            if _strict_bool(data["is_active"]) != bool(customer.is_active):
                raise ServiceError(
                    "Use the status action to activate or deactivate a customer",
                    code="USE_STATUS_ENDPOINT", errors={"is_active": "Use the status endpoint"},
                )
        values = _validated_fields(data, creating=False)
        for field, value in values.items():
            setattr(customer, field, value)
        if values:
            session.commit()
            session.refresh(customer)
        return customer.to_dict()

    @staticmethod
    def set_status(session: Session, customer_id: int, data: Dict[str, Any]) -> Dict[str, Any]:
        """Activate / deactivate. History (styles, GRNs, rates) is untouched."""
        if not isinstance(data, dict) or "is_active" not in data:
            raise ServiceError("is_active (true or false) is required", errors={"is_active": "Required"})
        active = _strict_bool(data["is_active"])
        customer = session.get(Customer, customer_id)
        if not customer:
            raise not_found("Customer")
        if bool(customer.is_active) != active:
            customer.is_active = active
            session.commit()
            session.refresh(customer)
        return customer.to_dict()

    @staticmethod
    def delete_customer(session: Session, customer_id: int) -> tuple[bool, Optional[str]]:
        """Legacy DELETE: a soft deactivation (records are never deleted)."""
        customer = session.get(Customer, customer_id)
        if not customer:
            return False, "Customer not found"
        if customer.is_active:
            customer.is_active = False
            session.commit()
        return True, None

    @staticmethod
    def add_style(session: Session, customer_id: int, data: Dict[str, Any]):
        """Legacy endpoint (POST /customers/<id>/styles): delegates to the
        garment style master so the same normalisation and reuse rules apply.
        Returns (style, reused); raises ServiceError on invalid input."""
        from .style_service import StyleService
        payload = dict(data or {}, customer_id=customer_id)
        return StyleService.create_or_reuse(session, payload)

    @staticmethod
    def add_process_rate(session: Session, customer_id: int, data: Dict[str, Any]) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
        customer = session.get(Customer, customer_id)
        if not customer:
            return None, "Customer not found"

        required = ["process_definition_id", "unit_rate_per_piece", "effective_from"]
        missing = validate_required_fields(data, required)
        if missing:
            return None, f"Missing required rate fields: {', '.join(missing)}"

        try:
            process_id = int(data["process_definition_id"])
        except (ValueError, TypeError):
            return None, "process_definition_id must be an integer"

        process = session.get(ProcessDefinition, process_id)
        if not process:
            return None, "Process definition not found"

        try:
            rate_val = parse_decimal(data["unit_rate_per_piece"])
        except (ValueError, InvalidOperation):
            return None, "Invalid decimal format for unit_rate_per_piece"

        try:
            eff_from = date.fromisoformat(str(data["effective_from"]).split("T")[0])
        except (ValueError, TypeError):
            return None, "Invalid date format for effective_from (expected YYYY-MM-DD)"

        eff_to = None
        if data.get("effective_to"):
            try:
                eff_to = date.fromisoformat(str(data["effective_to"]).split("T")[0])
            except (ValueError, TypeError):
                return None, "Invalid date format for effective_to (expected YYYY-MM-DD)"
            if eff_to < eff_from:
                return None, "effective_to cannot be earlier than effective_from"

        style_id = data.get("garment_style_id")
        if style_id is not None and style_id != "":
            try:
                style_id = int(style_id)
            except (ValueError, TypeError):
                return None, "garment_style_id must be an integer"
            # Verify style belongs to customer
            st = session.get(GarmentStyle, style_id)
            if not st or st.customer_id != customer_id:
                return None, "Garment style not found for this customer"
        else:
            style_id = None

        # Check for overlapping active rate window
        # Overlap condition:
        # existing.start <= new.end (or new.end is None)
        # AND existing.end >= new.start (or existing.end is None)
        overlap_conditions = [
            CustomerProcessRate.customer_id == customer_id,
            CustomerProcessRate.process_definition_id == process_id,
            CustomerProcessRate.is_active == True,
            or_(
                CustomerProcessRate.effective_to.is_(None),
                CustomerProcessRate.effective_to >= eff_from
            )
        ]

        if eff_to is not None:
            overlap_conditions.append(CustomerProcessRate.effective_from <= eff_to)

        if style_id is None:
            overlap_conditions.append(CustomerProcessRate.garment_style_id.is_(None))
        else:
            overlap_conditions.append(CustomerProcessRate.garment_style_id == style_id)

        existing_overlap = session.scalar(select(CustomerProcessRate).where(and_(*overlap_conditions)))
        if existing_overlap:
            ex_to_str = existing_overlap.effective_to.isoformat() if existing_overlap.effective_to else "open-ended"
            return None, (
                f"An active rate already exists for this customer, process, and style with an overlapping "
                f"date window ({existing_overlap.effective_from.isoformat()} to {ex_to_str})"
            )

        rate_card = CustomerProcessRate(
            customer_id=customer_id,
            process_definition_id=process.id,
            garment_style_id=style_id,
            unit_rate_per_piece=rate_val,
            effective_from=eff_from,
            effective_to=eff_to,
            is_active=bool(data.get("is_active", True))
        )
        session.add(rate_card)
        session.commit()
        session.refresh(rate_card)
        return rate_card.to_dict(), None
