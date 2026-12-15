import re
from decimal import Decimal, InvalidOperation
from typing import Dict, Any, List


def validate_required_fields(data: Dict[str, Any], required_fields: List[str]) -> List[str]:
    missing = []
    for field in required_fields:
        if field not in data or data[field] is None:
            missing.append(field)
        elif isinstance(data[field], str) and data[field].strip() == "":
            missing.append(field)
    return missing


def validate_email(email: str) -> bool:
    if not email:
        return True
    pattern = r"^[\w\.-]+@[\w\.-]+\.\w+$"
    return bool(re.match(pattern, email.strip()))


def parse_decimal(val: Any, default: Decimal = Decimal("0.00")) -> Decimal:
    if val is None or val == "":
        return default
    try:
        return Decimal(str(val))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"Invalid decimal value: {val}")
