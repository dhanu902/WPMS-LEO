from decimal import Decimal, InvalidOperation
from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session
from sqlalchemy import select

from ..models.chemical import ChemicalItem, ChemicalCategoryEnum, InventoryLocation
from ..utils.validators import validate_required_fields, parse_decimal


class ChemicalService:
    @staticmethod
    def list_chemicals(session: Session, category: Optional[str] = None, active_only: bool = False) -> List[Dict[str, Any]]:
        stmt = select(ChemicalItem)
        if active_only:
            stmt = stmt.where(ChemicalItem.is_active == True)
        if category:
            try:
                cat_enum = ChemicalCategoryEnum(category.upper())
                stmt = stmt.where(ChemicalItem.category == cat_enum)
            except ValueError:
                pass
        stmt = stmt.order_by(ChemicalItem.name.asc())
        chemicals = session.scalars(stmt).all()
        return [c.to_dict() for c in chemicals]

    @staticmethod
    def get_chemical_by_id(session: Session, chemical_id: int) -> Optional[Dict[str, Any]]:
        chem = session.get(ChemicalItem, chemical_id)
        if not chem:
            return None
            
        return chem.to_dict()
    

    @staticmethod
    def create_chemical(session: Session, data: Dict[str, Any]) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
        required = ["code", "name", "category", "uom"]
        missing = validate_required_fields(data, required)
        if missing:
            return None, f"Missing required fields: {', '.join(missing)}"

        code = data["code"].strip().upper()
        existing = session.scalar(select(ChemicalItem).where(ChemicalItem.code == code))
        if existing:
            return None, f"Chemical with code '{code}' already exists"

        cat_str = str(data["category"]).upper()
        try:
            category = ChemicalCategoryEnum(cat_str)
        except ValueError:
            valid_cats = [c.value for c in ChemicalCategoryEnum]
            return None, f"Invalid category. Must be one of: {', '.join(valid_cats)}"

        try:
            reorder = parse_decimal(data.get("reorder_level", 0))
        except (ValueError, InvalidOperation):
            return None, "Invalid decimal format for reorder_level"

        if reorder < 0:
            return None, "Reorder level cannot be negative"

        # Requirement 3: current_stock_total and moving_avg_unit_cost must NOT be settable via create API. Always create at 0.
        initial_stock = Decimal("0.0000")
        unit_cost = Decimal("0.0000")

        is_active = data.get("is_active", True)

        if not isinstance(is_active, bool):
            return None, "is_active must be a boolean (true or false)"

        chemical = ChemicalItem(
            code=code,
            name=data["name"].strip(),
            category=category,
            uom=data["uom"].strip().upper(),
            hazard_class=data.get("hazard_class", "").strip() or None,
            reorder_level=reorder,
            current_stock_total=initial_stock,
            moving_avg_unit_cost=unit_cost,
            is_active=is_active,
        )
        session.add(chemical)
        session.commit()
        session.refresh(chemical)
        return chemical.to_dict(), None

    @staticmethod
    def update_chemical(session: Session, chemical_id: int, data: Dict[str, Any]) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
        chem = session.get(ChemicalItem, chemical_id)
        if not chem:
            return None, "Chemical item not found"

        if "name" in data and data["name"]:
            chem.name = data["name"].strip()
        if "category" in data and data["category"]:
            try:
                chem.category = ChemicalCategoryEnum(str(data["category"]).upper())
            except ValueError:
                return None, "Invalid chemical category"
        if "uom" in data and data["uom"]:
            chem.uom = data["uom"].strip().upper()
        if "hazard_class" in data:
            chem.hazard_class = data["hazard_class"].strip() or None
        if "reorder_level" in data:
            try:
                reorder = parse_decimal(data["reorder_level"])
            except (ValueError, InvalidOperation):
                return None, "Invalid decimal format for reorder_level"
            if reorder < 0:
                return None, "Reorder level cannot be negative"
            chem.reorder_level = reorder

        if "is_active" in data:
            if not isinstance(data["is_active"], bool):
                return None, "is_active must be a boolean (true or false)"
            chem.is_active = data["is_active"]

        # current_stock_total and moving_avg_unit_cost are ignored and not updated here

        session.commit()
        session.refresh(chem)
        return chem.to_dict(), None

    @staticmethod
    def delete_chemical(session: Session, chemical_id: int) -> tuple[bool, Optional[str]]:
        chem = session.get(ChemicalItem, chemical_id)
        if not chem:
            return False, "Chemical item not found"
        chem.is_active = False
        session.commit()
        return True, None

    @staticmethod
    def list_locations(session: Session) -> List[Dict[str, Any]]:
        locations = session.scalars(select(InventoryLocation).order_by(InventoryLocation.name.asc())).all()
        return [loc.to_dict() for loc in locations]
