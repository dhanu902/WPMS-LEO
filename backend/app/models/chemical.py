from __future__ import annotations
import enum
from datetime import date, datetime
from decimal import Decimal
from typing import Optional, List, Dict, Any, TYPE_CHECKING

from sqlalchemy import (
    Integer, BigInteger, String, Boolean, Date, DateTime, Numeric, Enum,
    ForeignKey, Index, CheckConstraint, func
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, TimestampMixin

if TYPE_CHECKING:
    from .vendor import Vendor


class ChemicalCategoryEnum(str, enum.Enum):
    ENZYME = "ENZYME"
    BLEACH = "BLEACH"
    DETERGENT = "DETERGENT"
    ACID_BUFFER = "ACID_BUFFER"
    SOFTENER = "SOFTENER"
    RESIN = "RESIN"
    DYESTUFF = "DYESTUFF"
    PUMICE_STONE = "PUMICE_STONE"
    NEUTRALIZER = "NEUTRALIZER"
    SPECIALTY_AUXILIARY = "SPECIALTY_AUXILIARY"


class StockMovementTypeEnum(str, enum.Enum):
    PURCHASE_RECEIPT = "PURCHASE_RECEIPT"
    BATCH_DISPENSATION = "BATCH_DISPENSATION"
    RE_WASH_DISPENSATION = "RE_WASH_DISPENSATION"
    STORE_TRANSFER = "STORE_TRANSFER"
    RETURN_TO_VENDOR = "RETURN_TO_VENDOR"
    CYCLE_COUNT_ADJUSTMENT = "CYCLE_COUNT_ADJUSTMENT"
    WASTAGE_WRITE_OFF = "WASTAGE_WRITE_OFF"


class InventoryLocation(Base):
    __tablename__ = "inventory_locations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    is_quarantine: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "code": self.code,
            "name": self.name,
            "is_quarantine": self.is_quarantine,
        }


class ChemicalItem(Base, TimestampMixin):
    __tablename__ = "chemical_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(30), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    category: Mapped[ChemicalCategoryEnum] = mapped_column(Enum(ChemicalCategoryEnum), nullable=False)
    uom: Mapped[str] = mapped_column(String(15), nullable=False)
    hazard_class: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    reorder_level: Mapped[Decimal] = mapped_column(Numeric(12, 4), default=Decimal("0.0000"), nullable=False)
    current_stock_total: Mapped[Decimal] = mapped_column(Numeric(14, 4), default=Decimal("0.0000"), nullable=False)
    moving_avg_unit_cost: Mapped[Decimal] = mapped_column(Numeric(12, 4), default=Decimal("0.0000"), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    lots: Mapped[List[ChemicalLot]] = relationship("ChemicalLot", back_populates="chemical")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "code": self.code,
            "name": self.name,
            "category": self.category.value if hasattr(self.category, "value") else str(self.category),
            "uom": self.uom,
            "hazard_class": self.hazard_class,
            "reorder_level": str(self.reorder_level) if self.reorder_level is not None else "0.0000",
            "current_stock_total": str(self.current_stock_total) if self.current_stock_total is not None else "0.0000",
            "moving_avg_unit_cost": str(self.moving_avg_unit_cost) if self.moving_avg_unit_cost is not None else "0.0000",
            "is_active": self.is_active,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class ChemicalLot(Base, TimestampMixin):
    __tablename__ = "chemical_lots"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    chemical_item_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("chemical_items.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    vendor_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("vendors.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    system_lot_number: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    vendor_batch_number: Mapped[str] = mapped_column(String(60), nullable=False)
    manufacture_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    expiry_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, index=True)
    initial_received_qty: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    remaining_qty: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    unit_purchase_cost: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    is_quarantined: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    chemical: Mapped[ChemicalItem] = relationship("ChemicalItem", back_populates="lots")

    __table_args__ = (
        CheckConstraint("remaining_qty >= 0.0000", name="chk_lot_nonneg_remaining"),
        CheckConstraint("initial_received_qty >= remaining_qty", name="chk_lot_ceiling"),
    )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "chemical_item_id": self.chemical_item_id,
            "chemical_name": self.chemical.name if self.chemical else None,
            "vendor_id": self.vendor_id,
            "system_lot_number": self.system_lot_number,
            "vendor_batch_number": self.vendor_batch_number,
            "manufacture_date": self.manufacture_date.isoformat() if self.manufacture_date else None,
            "expiry_date": self.expiry_date.isoformat() if self.expiry_date else None,
            "initial_received_qty": str(self.initial_received_qty) if self.initial_received_qty is not None else "0.0000",
            "remaining_qty": str(self.remaining_qty) if self.remaining_qty is not None else "0.0000",
            "unit_purchase_cost": str(self.unit_purchase_cost) if self.unit_purchase_cost is not None else "0.0000",
            "is_quarantined": self.is_quarantined,
        }


class StockMovement(Base):
    __tablename__ = "stock_movements"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    movement_uuid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    chemical_item_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("chemical_items.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    chemical_lot_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, ForeignKey("chemical_lots.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    location_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("inventory_locations.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    movement_type: Mapped[StockMovementTypeEnum] = mapped_column(Enum(StockMovementTypeEnum), nullable=False)
    reference_doc_type: Mapped[str] = mapped_column(String(40), nullable=False)
    reference_doc_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    total_cost: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    running_balance_after: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    created_by_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False, index=True
    )

    __table_args__ = (
        Index("idx_sm_lookup", "chemical_item_id", "chemical_lot_id", "location_id", "created_at"),
    )
