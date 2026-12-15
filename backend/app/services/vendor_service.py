from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session
from sqlalchemy import select

from ..models.vendor import Vendor
from ..utils.validators import validate_required_fields, validate_email


class VendorService:
    @staticmethod
    def list_vendors(session: Session, active_only: bool = False) -> List[Dict[str, Any]]:
        stmt = select(Vendor)
        if active_only:
            stmt = stmt.where(Vendor.is_active == True)
        stmt = stmt.order_by(Vendor.company_name.asc())
        vendors = session.scalars(stmt).all()
        return [v.to_dict() for v in vendors]

    @staticmethod
    def get_vendor_by_id(session: Session, vendor_id: int) -> Optional[Dict[str, Any]]:
        vendor = session.get(Vendor, vendor_id)
        return vendor.to_dict() if vendor else None

    @staticmethod
    def create_vendor(session: Session, data: Dict[str, Any]) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
        required = ["code", "company_name", "address"]
        missing = validate_required_fields(data, required)
        if missing:
            return None, f"Missing required fields: {', '.join(missing)}"

        code = data["code"].strip().upper()
        existing = session.scalar(select(Vendor).where(Vendor.code == code))
        if existing:
            return None, f"Vendor with code '{code}' already exists"

        email = data.get("email")
        if email and not validate_email(email):
            return None, "Invalid email address format"

        try:
            payment_terms = int(data.get("payment_terms_days", 30))
        except (ValueError, TypeError):
            return None, "payment_terms_days must be a valid integer"

        vendor = Vendor(
            code=code,
            company_name=data["company_name"].strip(),
            contact_person=data.get("contact_person", "").strip() or None,
            email=email.strip() if email else None,
            phone=data.get("phone", "").strip() or None,
            address=data["address"].strip(),
            tax_number=data.get("tax_number", "").strip() or None,
            payment_terms_days=payment_terms,
            is_active=bool(data.get("is_active", True)),
        )
        session.add(vendor)
        session.commit()
        session.refresh(vendor)
        return vendor.to_dict(), None

    @staticmethod
    def update_vendor(session: Session, vendor_id: int, data: Dict[str, Any]) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
        vendor = session.get(Vendor, vendor_id)
        if not vendor:
            return None, "Vendor not found"

        if "company_name" in data and data["company_name"]:
            vendor.company_name = data["company_name"].strip()
        if "contact_person" in data:
            vendor.contact_person = data["contact_person"].strip() or None
        if "email" in data:
            if data["email"] and not validate_email(data["email"]):
                return None, "Invalid email address format"
            vendor.email = data["email"].strip() or None
        if "phone" in data:
            vendor.phone = data["phone"].strip() or None
        if "address" in data and data["address"]:
            vendor.address = data["address"].strip()
        if "tax_number" in data:
            vendor.tax_number = data["tax_number"].strip() or None
        if "payment_terms_days" in data:
            try:
                vendor.payment_terms_days = int(data["payment_terms_days"])
            except (ValueError, TypeError):
                return None, "payment_terms_days must be a valid integer"
        if "is_active" in data:
            vendor.is_active = bool(data["is_active"])

        session.commit()
        session.refresh(vendor)
        return vendor.to_dict(), None

    @staticmethod
    def delete_vendor(session: Session, vendor_id: int) -> tuple[bool, Optional[str]]:
        vendor = session.get(Vendor, vendor_id)
        if not vendor:
            return False, "Vendor not found"
        vendor.is_active = False
        session.commit()
        return True, None
