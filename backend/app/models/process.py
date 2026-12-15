from __future__ import annotations
import enum
from decimal import Decimal
from typing import Optional, Dict, Any

from sqlalchemy import Integer, String, Boolean, Numeric, Enum
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class ProcessCategoryEnum(str, enum.Enum):
    PRE_TREATMENT = "PRE_TREATMENT"
    WASHING = "WASHING"
    DYEING = "DYEING"
    DRY_PROCESS = "DRY_PROCESS"
    FINISHING = "FINISHING"
    CURING = "CURING"


class ProcessDefinition(Base):
    __tablename__ = "process_definitions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(30), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    category: Mapped[ProcessCategoryEnum] = mapped_column(Enum(ProcessCategoryEnum), nullable=False)
    standard_duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    standard_liquor_ratio: Mapped[str] = mapped_column(String(15), nullable=False, default="1:5")
    standard_temp_celsius: Mapped[Optional[Decimal]] = mapped_column(Numeric(5, 2), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "code": self.code,
            "name": self.name,
            "category": self.category.value if hasattr(self.category, "value") else str(self.category),
            "standard_duration_minutes": self.standard_duration_minutes,
            "standard_liquor_ratio": self.standard_liquor_ratio,
            "standard_temp_celsius": str(self.standard_temp_celsius) if self.standard_temp_celsius is not None else None,
            "is_active": self.is_active,
        }


class Machine(Base):
    __tablename__ = "machines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    machine_type: Mapped[str] = mapped_column(String(50), nullable=False)
    max_capacity_kg: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)
    water_flow_rate_lpm: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=Decimal("0.00"), nullable=False)
    is_operational: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "code": self.code,
            "name": self.name,
            "machine_type": self.machine_type,
            "max_capacity_kg": str(self.max_capacity_kg) if self.max_capacity_kg is not None else "0.00",
            "water_flow_rate_lpm": str(self.water_flow_rate_lpm) if self.water_flow_rate_lpm is not None else "0.00",
            "is_operational": self.is_operational,
        }
