from decimal import Decimal, InvalidOperation
from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session
from sqlalchemy import select

from ..models.process import ProcessDefinition, ProcessCategoryEnum, Machine
from ..utils.validators import validate_required_fields, parse_decimal


class ProcessService:
    @staticmethod
    def list_processes(session: Session, active_only: bool = False) -> List[Dict[str, Any]]:
        stmt = select(ProcessDefinition)
        if active_only:
            stmt = stmt.where(ProcessDefinition.is_active == True)
        stmt = stmt.order_by(ProcessDefinition.code.asc())
        processes = session.scalars(stmt).all()
        return [p.to_dict() for p in processes]

    @staticmethod
    def get_process_by_id(session: Session, process_id: int) -> Optional[Dict[str, Any]]:
        p = session.get(ProcessDefinition, process_id)
        return p.to_dict() if p else None

    @staticmethod
    def create_process(session: Session, data: Dict[str, Any]) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
        required = ["code", "name", "category"]
        missing = validate_required_fields(data, required)
        if missing:
            return None, f"Missing required fields: {', '.join(missing)}"

        code = data["code"].strip().upper()
        existing = session.scalar(select(ProcessDefinition).where(ProcessDefinition.code == code))
        if existing:
            return None, f"Process with code '{code}' already exists"

        cat_str = str(data["category"]).upper()
        try:
            category = ProcessCategoryEnum(cat_str)
        except ValueError:
            valid_cats = [c.value for c in ProcessCategoryEnum]
            return None, f"Invalid category. Must be one of: {', '.join(valid_cats)}"

        try:
            duration = int(data.get("standard_duration_minutes", 30))
        except (ValueError, TypeError):
            return None, "standard_duration_minutes must be a valid integer"

        liquor_ratio = data.get("standard_liquor_ratio", "1:5").strip()
        temp = None
        if data.get("standard_temp_celsius") is not None and data.get("standard_temp_celsius") != "":
            try:
                temp = parse_decimal(data["standard_temp_celsius"])
            except (ValueError, InvalidOperation):
                return None, "Invalid decimal format for standard_temp_celsius"

        process = ProcessDefinition(
            code=code,
            name=data["name"].strip(),
            category=category,
            standard_duration_minutes=duration,
            standard_liquor_ratio=liquor_ratio,
            standard_temp_celsius=temp,
            is_active=bool(data.get("is_active", True)),
        )
        session.add(process)
        session.commit()
        session.refresh(process)
        return process.to_dict(), None

    @staticmethod
    def update_process(session: Session, process_id: int, data: Dict[str, Any]) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
        p = session.get(ProcessDefinition, process_id)
        if not p:
            return None, "Process not found"

        if "name" in data and data["name"]:
            p.name = data["name"].strip()
        if "category" in data and data["category"]:
            try:
                p.category = ProcessCategoryEnum(str(data["category"]).upper())
            except ValueError:
                return None, "Invalid process category"
        if "standard_duration_minutes" in data:
            try:
                p.standard_duration_minutes = int(data["standard_duration_minutes"])
            except (ValueError, TypeError):
                return None, "standard_duration_minutes must be a valid integer"
        if "standard_liquor_ratio" in data and data["standard_liquor_ratio"]:
            p.standard_liquor_ratio = data["standard_liquor_ratio"].strip()
        if "standard_temp_celsius" in data:
            if data["standard_temp_celsius"] is not None and data["standard_temp_celsius"] != "":
                try:
                    p.standard_temp_celsius = parse_decimal(data["standard_temp_celsius"])
                except (ValueError, InvalidOperation):
                    return None, "Invalid decimal format for standard_temp_celsius"
            else:
                p.standard_temp_celsius = None
        if "is_active" in data:
            p.is_active = bool(data["is_active"])

        session.commit()
        session.refresh(p)
        return p.to_dict(), None

    @staticmethod
    def delete_process(session: Session, process_id: int) -> tuple[bool, Optional[str]]:
        p = session.get(ProcessDefinition, process_id)
        if not p:
            return False, "Process not found"
        p.is_active = False
        session.commit()
        return True, None

    @staticmethod
    def list_machines(session: Session, operational_only: bool = False) -> List[Dict[str, Any]]:
        stmt = select(Machine)
        if operational_only:
            stmt = stmt.where(Machine.is_operational == True)
        stmt = stmt.order_by(Machine.code.asc())
        machines = session.scalars(stmt).all()
        return [m.to_dict() for m in machines]

    @staticmethod
    def create_machine(session: Session, data: Dict[str, Any]) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
        required = ["code", "name", "machine_type", "max_capacity_kg"]
        missing = validate_required_fields(data, required)
        if missing:
            return None, f"Missing required fields: {', '.join(missing)}"

        code = data["code"].strip().upper()
        existing = session.scalar(select(Machine).where(Machine.code == code))
        if existing:
            return None, f"Machine with code '{code}' already exists"
        
        # Validate machine capacity
        try:
            capacity = parse_decimal(data["max_capacity_kg"])
            if not capacity.is_finite() or capacity <= 0:
                return None, "Machine capacity must be greater than zero"
            if capacity > Decimal("999999.99"):
                return None, "Machine capacity exceeds supported range"
        except (ValueError, InvalidOperation, TypeError, AttributeError):
            return None, "Invalid decimal format for max_capacity_kg"

        # Validate water flow rate
        try:
            flow_rate = parse_decimal(data.get("water_flow_rate_lpm", 0))
            if not flow_rate.is_finite() or flow_rate < 0:
                return None, "Water flow rate cannot be negative"
            if flow_rate > Decimal("999999.99"):
                return None, "Water flow rate exceeds supported range"
        except (ValueError, InvalidOperation, TypeError, AttributeError):
            return None, "Invalid decimal format for water_flow_rate_lpm"


        is_operational = data.get("is_operational", True)

        if not isinstance(is_operational, bool):
            return None, "is_operational must be a JSON boolean"

        machine = Machine(
            code=code,
            name=data["name"].strip(),
            machine_type=data["machine_type"].strip(),
            max_capacity_kg=capacity,
            water_flow_rate_lpm=flow_rate,
            is_operational=is_operational,
        )
        session.add(machine)
        session.commit()
        session.refresh(machine)
        return machine.to_dict(), None
    
    @staticmethod
    def update_machine(session: Session, machine_id: int, data: Dict[str, Any]) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
        machine = session.get(Machine, machine_id)

        if not machine:
            return None, "Machine not found"

        # Machine identity must remain unchanged.
        if "id" in data or "code" in data:
            return None, "Machine ID and code cannot be modified"

        allowed_fields = {
            "name",
            "machine_type",
            "max_capacity_kg",
            "water_flow_rate_lpm",
            "is_operational",
        }

        unknown_fields = set(data) - allowed_fields
        if unknown_fields:
            return None, (
                "Unknown machine fields: "
                + ", ".join(sorted(unknown_fields))
            )

        if "name" in data:
            name = data["name"]
            if not isinstance(name, str) or not name.strip():
                return None, "Machine name must be a non-empty string"
            if len(name.strip()) > 100:
                return None, "Machine name must not exceed 100 characters"
            machine.name = name.strip()

        if "machine_type" in data:
            machine_type = data["machine_type"]
            if not isinstance(machine_type, str) or not machine_type.strip():
                return None, "Machine type must be a non-empty string"
            if len(machine_type.strip()) > 50:
                return None, "Machine type must not exceed 50 characters"
            machine.machine_type = machine_type.strip()

        if "max_capacity_kg" in data:
            try:
                capacity = parse_decimal(data["max_capacity_kg"])
                if not capacity.is_finite() or capacity <= 0:
                    return None, "Machine capacity must be greater than zero"
                if capacity > Decimal("999999.99"):
                    return None, "Machine capacity exceeds supported range"
            except (ValueError, InvalidOperation, TypeError, AttributeError):
                return None, "Invalid machine capacity"

            machine.max_capacity_kg = capacity

        if "water_flow_rate_lpm" in data:
            try:
                flow_rate = parse_decimal(data["water_flow_rate_lpm"])
                if not flow_rate.is_finite() or flow_rate < 0:
                    return None, "Water flow rate cannot be negative"
                if flow_rate > Decimal("999999.99"):
                    return None, "Water flow rate exceeds supported range"
            except (ValueError, InvalidOperation, TypeError, AttributeError):
                return None, "Invalid water flow rate"

            machine.water_flow_rate_lpm = flow_rate

        if "is_operational" in data:
            if not isinstance(data["is_operational"], bool):
                return None, "is_operational must be a JSON boolean"

            machine.is_operational = data["is_operational"]

        session.commit()
        session.refresh(machine)

        return machine.to_dict(), None
