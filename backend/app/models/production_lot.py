"""
Production Lots (Step 9.3.1).

A Production Lot is a defined quantity of garments taken from ONE confirmed
GRN item that will later share a processing plan. Several lots may reserve
portions of the same GRN item; any remainder stays unallocated.

    GRN -> GRN items -> Production Lots -> (future) lot process requirements
        -> (future) batch allocations -> (future) production batches

Lifecycle in this milestone: DRAFT -> CANCELLED only. A draft lot reserves
its planned quantity; a cancelled lot keeps its record and number but
reserves nothing.

Deliberately NOT stored here:
  * customer_id / style_id — derived through grn_item_id (no duplication).
  * available / allocated quantities — always calculated from the lots.
  * machine or batch references — a lot's identity is independent of how
    its garments are later grouped into batches.

Database-level guarantees:
  * lot_number UNIQUE (never reused, cancelled lots included).
  * planned_qty between 1 and the GRN line maximum.
  * cancellation metadata present exactly when the lot is CANCELLED, with
    a non-blank reason.
  * RESTRICT foreign keys: a GRN item or user referenced by a lot cannot be
    deleted.
The "total reserved <= received" rule spans rows, so it is enforced by the
service under row locks (see production_lot_service).
"""
from __future__ import annotations

import enum
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    BigInteger, CheckConstraint, DateTime, Enum, ForeignKey, Index, Integer, String, Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, TimestampMixin
from .grn import MAX_LINE_QTY, GrnItem

# BIGINT on MySQL; INTEGER on SQLite (tests) so primary keys auto-increment.
BigId = BigInteger().with_variant(Integer, "sqlite")

LOT_NAME_MAX = 150
CUSTOMER_INSTRUCTIONS_MAX = 5000      # application-level limit (column is TEXT)
REMARKS_MAX = 500
CANCEL_REASON_MAX = 255


class ProductionLotStatusEnum(str, enum.Enum):
    DRAFT = "DRAFT"
    CANCELLED = "CANCELLED"


class ProductionLot(Base, TimestampMixin):
    __tablename__ = "production_lots"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    lot_number: Mapped[str] = mapped_column(String(20), nullable=False)
    grn_item_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        ForeignKey("grn_items.id", ondelete="RESTRICT"), nullable=False,
    )
    planned_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    lot_name: Mapped[Optional[str]] = mapped_column(String(LOT_NAME_MAX), nullable=True)
    customer_instructions: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    remarks: Mapped[Optional[str]] = mapped_column(String(REMARKS_MAX), nullable=True)
    status: Mapped[ProductionLotStatusEnum] = mapped_column(
        Enum(ProductionLotStatusEnum, name="productionlotstatusenum"),
        nullable=False, default=ProductionLotStatusEnum.DRAFT,
    )
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    updated_by_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    cancelled_by_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    cancel_reason: Mapped[Optional[str]] = mapped_column(String(CANCEL_REASON_MAX), nullable=True)

    grn_item: Mapped[GrnItem] = relationship("GrnItem")

    __table_args__ = (
        UniqueConstraint("lot_number", name="uq_production_lots_lot_number"),
        Index("ix_production_lots_item_status", "grn_item_id", "status"),
        Index("ix_production_lots_status_created", "status", "created_at"),
        CheckConstraint(
            f"planned_qty >= 1 AND planned_qty <= {MAX_LINE_QTY}", name="ck_production_lots_qty"
        ),
        CheckConstraint("row_version >= 1", name="ck_production_lots_row_version"),
        CheckConstraint(
            "(status = 'DRAFT' AND cancelled_by_id IS NULL AND cancelled_at IS NULL "
            "AND cancel_reason IS NULL) OR "
            "(status = 'CANCELLED' AND cancelled_by_id IS NOT NULL AND cancelled_at IS NOT NULL "
            "AND cancel_reason IS NOT NULL AND TRIM(cancel_reason) <> '')",
            name="ck_production_lots_cancellation",
        ),
    )
