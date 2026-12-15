from __future__ import annotations
from datetime import date
from decimal import Decimal
from typing import Optional, List, Dict, Any, TYPE_CHECKING

from sqlalchemy import (
    Integer, String, Text, Boolean, Date, Numeric, ForeignKey, UniqueConstraint, Index, CheckConstraint,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, TimestampMixin

if TYPE_CHECKING:
    from .process import ProcessDefinition


class Customer(Base, TimestampMixin):
    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False, index=True)
    company_name: Mapped[str] = mapped_column(String(150), nullable=False)
    contact_person: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    email: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    phone: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    billing_address: Mapped[str] = mapped_column(Text, nullable=False)
    tax_number: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    payment_terms_days: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    credit_limit: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # ondelete is RESTRICT; cascade delete-orphan removed
    styles: Mapped[List[GarmentStyle]] = relationship(
        "GarmentStyle", back_populates="customer"
    )
    rate_cards: Mapped[List[CustomerProcessRate]] = relationship(
        "CustomerProcessRate", back_populates="customer"
    )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "code": self.code,
            "company_name": self.company_name,
            "contact_person": self.contact_person,
            "email": self.email,
            "phone": self.phone,
            "billing_address": self.billing_address,
            "tax_number": self.tax_number,
            "payment_terms_days": self.payment_terms_days,
            "credit_limit": str(self.credit_limit) if self.credit_limit is not None else "0.00",
            "is_active": self.is_active,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


def normalize_style_code(code: str) -> str:
    """Matching key for a customer-provided style number.

    Policy (Step 9.2): the style number is stored and displayed exactly as
    entered (only leading/trailing spaces are removed). For duplicate checks
    and lookups it is compared case-insensitively with runs of internal
    whitespace treated as one space. Punctuation and leading zeros are
    significant: 'ab  0123' == 'AB 0123', but 'AB-0123' != 'AB0123' and
    '0123' != '123'. Migration 0004 contains a frozen copy of this rule.
    """
    return " ".join(str(code).split()).upper()


class GarmentStyle(Base, TimestampMixin):
    """Customer-specific garment style. Style numbers come from the customer
    and are never generated or rewritten by WPMS-LEO."""
    __tablename__ = "garment_styles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    # As entered by the user (outer whitespace trimmed only).
    style_code: Mapped[str] = mapped_column(String(60), nullable=False)
    # normalize_style_code(style_code): unique per customer.
    style_code_key: Mapped[str] = mapped_column(String(120), nullable=False)
    style_name: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    style_description: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    garment_type: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    fabric_spec: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    standard_unit_weight_kg: Mapped[Decimal] = mapped_column(
        Numeric(6, 3), nullable=False, default=Decimal("0.650")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true(), nullable=False)

    customer: Mapped[Customer] = relationship("Customer", back_populates="styles")

    __table_args__ = (
        UniqueConstraint("customer_id", "style_code", name="uq_customer_style_code"),
        UniqueConstraint("customer_id", "style_code_key", name="uq_garment_styles_customer_code_key"),
        # Lets grn_items reference (style id, customer id) so the database
        # itself rejects a style from a different customer.
        UniqueConstraint("id", "customer_id", name="uq_garment_styles_id_customer"),
    )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "customer_id": self.customer_id,
            "style_code": self.style_code,
            "style_name": self.style_name,
            "description": self.style_description,
            "style_description": self.style_description,  # kept for existing clients
            "garment_type": self.garment_type,
            "fabric_spec": self.fabric_spec,
            "standard_unit_weight_kg": str(self.standard_unit_weight_kg)
            if self.standard_unit_weight_kg is not None else None,
            "is_active": bool(self.is_active),
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class CustomerProcessRate(Base, TimestampMixin):
    __tablename__ = "customer_process_rates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    process_definition_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("process_definitions.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    garment_style_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("garment_styles.id", ondelete="SET NULL"), nullable=True, index=True
    )
    unit_rate_per_piece: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    customer: Mapped[Customer] = relationship("Customer", back_populates="rate_cards")
    process_definition: Mapped[ProcessDefinition] = relationship("ProcessDefinition")
    garment_style: Mapped[Optional[GarmentStyle]] = relationship("GarmentStyle")

    __table_args__ = (
        CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="chk_rate_effective_window"
        ),
        Index("idx_rate_effective_search", "customer_id", "process_definition_id", "effective_from", "effective_to"),
    )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "customer_id": self.customer_id,
            "process_definition_id": self.process_definition_id,
            "process_name": self.process_definition.name if self.process_definition else None,
            "garment_style_id": self.garment_style_id,
            "style_code": self.garment_style.style_code if self.garment_style else None,
            "unit_rate_per_piece": str(self.unit_rate_per_piece) if self.unit_rate_per_piece is not None else "0.0000",
            "effective_from": self.effective_from.isoformat() if self.effective_from else None,
            "effective_to": self.effective_to.isoformat() if self.effective_to else None,
            "is_active": self.is_active,
        }
