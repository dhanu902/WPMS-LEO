"""
Goods Received Notes (Step 9.2).

    Grn        header: one customer, a system-generated grn_number, lifecycle
               DRAFT -> CONFIRMED or DRAFT -> CANCELLED.
    GrnItem    one received garment style with its quantity. Its id is the
               permanent internal GRN item identifier that future
               production allocations, discrepancy records and dispatches
               will reference.

Database-level guarantees:
  * grn_items.(grn_id, customer_id) -> grns.(id, customer_id) and
    grn_items.(style_id, customer_id) -> garment_styles.(id, customer_id):
    an item can only reference a style of the GRN's own customer.
  * UNIQUE(grn_id, style_id): one line per style per GRN (initial rule).
  * CHECK received_qty > 0.
  * CHECK that confirmed/cancelled GRNs carry who/when.

Deliberately NOT here (future modules, see README "GRN — future
integration"): process requirements, batch allocations, discrepancies and
dispatch links will live in their own tables referencing grn_items.id,
so no speculative columns are added now.
"""
from __future__ import annotations

import enum
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import (
    BigInteger, CheckConstraint, Date, DateTime, Enum, ForeignKey, ForeignKeyConstraint,
    Index, Integer, String, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, TimestampMixin
from .customer import Customer, GarmentStyle

# BIGINT on MySQL; INTEGER on SQLite (tests) so primary keys auto-increment.
BigId = BigInteger().with_variant(Integer, "sqlite")

MAX_LINE_QTY = 1_000_000


class GrnStatusEnum(str, enum.Enum):
    DRAFT = "DRAFT"
    CONFIRMED = "CONFIRMED"
    CANCELLED = "CANCELLED"


class DocumentSequence(Base):
    """Gap-tolerant, concurrency-safe document counters (row-locked).

    One row per (sequence_name, period), e.g. ('GRN', '2026').
    """
    __tablename__ = "document_sequences"

    sequence_name: Mapped[str] = mapped_column(String(30), primary_key=True)
    period: Mapped[str] = mapped_column(String(10), primary_key=True)
    next_value: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class Grn(Base, TimestampMixin):
    __tablename__ = "grns"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    grn_number: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    # Preprinted number from the physical GRN book (Step 9.2.1). Stored in
    # canonical form (trimmed, single spaces, upper case) so the UNIQUE
    # constraint is case-insensitive on every database. Globally unique —
    # paper numbering never restarts. NULL only for GRNs recorded before
    # paper numbers were captured (legacy); required for new GRNs and for
    # confirmation by the application.
    paper_grn_number: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    customer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    received_date: Mapped[date] = mapped_column(Date, nullable=False)
    customer_reference: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    vehicle_number: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    remarks: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    status: Mapped[GrnStatusEnum] = mapped_column(
        Enum(GrnStatusEnum, name="grnstatusenum"), nullable=False, default=GrnStatusEnum.DRAFT, index=True
    )
    # Incremented on every change; clients send it back to detect stale edits.
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    confirmed_by_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    cancelled_by_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    cancel_reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    customer: Mapped[Customer] = relationship("Customer")
    items: Mapped[List["GrnItem"]] = relationship(
        "GrnItem",
        primaryjoin="Grn.id == GrnItem.grn_id",
        foreign_keys="GrnItem.grn_id",
        back_populates="grn",
        order_by="GrnItem.id",
    )

    __table_args__ = (
        UniqueConstraint("id", "customer_id", name="uq_grns_id_customer"),
        UniqueConstraint("paper_grn_number", name="uq_grns_paper_grn_number"),
        Index("ix_grns_customer_received", "customer_id", "received_date"),
        Index("ix_grns_status_received", "status", "received_date"),
        CheckConstraint(
            "status <> 'CONFIRMED' OR (confirmed_at IS NOT NULL AND confirmed_by_id IS NOT NULL)",
            name="ck_grns_confirmed_fields",
        ),
        CheckConstraint(
            "status <> 'CANCELLED' OR (cancelled_at IS NOT NULL AND cancelled_by_id IS NOT NULL)",
            name="ck_grns_cancelled_fields",
        ),
        CheckConstraint("row_version >= 1", name="ck_grns_row_version"),
    )


class GrnItem(Base, TimestampMixin):
    __tablename__ = "grn_items"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    grn_id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), nullable=False)
    # Copy of the GRN's customer, constrained by both composite foreign keys.
    customer_id: Mapped[int] = mapped_column(Integer, nullable=False)
    style_id: Mapped[int] = mapped_column(Integer, nullable=False)
    received_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    remarks: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    grn: Mapped[Grn] = relationship(
        "Grn", primaryjoin="Grn.id == GrnItem.grn_id", foreign_keys=[grn_id], back_populates="items"
    )
    style: Mapped[GarmentStyle] = relationship(
        "GarmentStyle", primaryjoin="GarmentStyle.id == GrnItem.style_id",
        foreign_keys=[style_id], viewonly=True,
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["grn_id", "customer_id"], ["grns.id", "grns.customer_id"],
            name="fk_grn_items_grn_customer", ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["style_id", "customer_id"], ["garment_styles.id", "garment_styles.customer_id"],
            name="fk_grn_items_style_customer", ondelete="RESTRICT",
        ),
        UniqueConstraint("grn_id", "style_id", name="uq_grn_items_grn_style"),
        # Explicit indexes backing the composite foreign keys (MySQL needs them).
        Index("ix_grn_items_grn_customer", "grn_id", "customer_id"),
        Index("ix_grn_items_style_customer", "style_id", "customer_id"),
        CheckConstraint(f"received_qty > 0 AND received_qty <= {MAX_LINE_QTY}", name="ck_grn_items_qty"),
    )

    def to_dict(self) -> Dict[str, Any]:
        style = self.style
        return {
            "id": self.id,
            "grn_id": self.grn_id,
            "style_id": self.style_id,
            "style_code": style.style_code if style else None,
            "style_name": style.style_name if style else None,
            "style_is_active": bool(style.is_active) if style else None,
            "received_qty": self.received_qty,
            "remarks": self.remarks,
        }
