from __future__ import annotations
import enum
from datetime import date, datetime
from decimal import Decimal
from typing import Optional, List, Dict, Any

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, Date, DateTime, Enum, ForeignKey,
    Index, Integer, Numeric, String, UniqueConstraint, func
)
from sqlalchemy.dialects.mysql import JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, TimestampMixin
from .user import User
from .customer import Customer, GarmentStyle
from .grn import GrnItem
from .vendor import Vendor
from .chemical import ChemicalItem, ChemicalLot, InventoryLocation
from .process import ProcessDefinition, Machine


class BatchStatusEnum(str, enum.Enum):
    PLANNED = "PLANNED"
    IN_PROCESS = "IN_PROCESS"
    QC_PENDING = "QC_PENDING"
    QC_PASSED = "QC_PASSED"
    RE_WASH = "RE_WASH"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class BatchProcessStatusEnum(str, enum.Enum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    ABORTED = "ABORTED"
    SKIPPED = "SKIPPED"


class DeliveryStatusEnum(str, enum.Enum):
    DRAFT = "DRAFT"
    DISPATCHED = "DISPATCHED"
    DELIVERED = "DELIVERED"
    RETURNED = "RETURNED"


class InvoiceStatusEnum(str, enum.Enum):
    DRAFT = "DRAFT"
    ISSUED = "ISSUED"
    PARTIALLY_PAID = "PARTIALLY_PAID"
    PAID = "PAID"
    VOID = "VOID"


class PaymentMethodEnum(str, enum.Enum):
    BANK_WIRE = "BANK_WIRE"
    CHEQUE = "CHEQUE"
    CASH = "CASH"
    LETTER_OF_CREDIT = "LETTER_OF_CREDIT"


class QCResultEnum(str, enum.Enum):
    PASSED = "PASSED"
    RE_WASH_PARTIAL = "RE_WASH_PARTIAL"
    RE_WASH_FULL = "RE_WASH_FULL"
    REJECTED_PLANT_DAMAGE = "REJECTED_PLANT_DAMAGE"
    REJECTED_FABRIC_FAULT = "REJECTED_FABRIC_FAULT"


class POStatusEnum(str, enum.Enum):
    DRAFT = "DRAFT"
    SUBMITTED = "SUBMITTED"
    PARTIALLY_RECEIVED = "PARTIALLY_RECEIVED"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


# NOTE (Step 9.2): the earlier draft GarmentReceiving / GarmentReceivingItem
# models were replaced by app.models.grn (Grn, GrnItem). The production,
# delivery and invoicing models below are UNMIGRATED drafts kept for
# reference; they will be redesigned in their own phases (e.g. batch
# allocations from many GRN items, one confirmed dispatch per GRN item).
# They now point at grn_items.id so the metadata stays consistent.


class ProductionBatch(Base, TimestampMixin):
    __tablename__ = "production_batches"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    batch_number: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    grn_item_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("grn_items.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    assigned_machine_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("machines.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    batch_pieces: Mapped[int] = mapped_column(Integer, nullable=False)
    batch_weight_kg: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)
    status: Mapped[BatchStatusEnum] = mapped_column(
        Enum(BatchStatusEnum), default=BatchStatusEnum.PLANNED, nullable=False, index=True
    )
    is_rewash: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    parent_batch_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, ForeignKey("production_batches.id", ondelete="SET NULL"), nullable=True
    )
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    version_id: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    grn_item: Mapped[GrnItem] = relationship("GrnItem")
    assigned_machine: Mapped[Optional[Machine]] = relationship("Machine")
    processes: Mapped[List[BatchProcess]] = relationship(
        "BatchProcess", back_populates="batch", order_by="BatchProcess.step_sequence", cascade="all, delete-orphan"
    )
    inspections: Mapped[List[QualityInspection]] = relationship("QualityInspection", back_populates="batch")


class BatchProcess(Base):
    __tablename__ = "batch_processes"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    production_batch_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("production_batches.id", ondelete="CASCADE"), nullable=False, index=True
    )
    step_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    process_definition_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("process_definitions.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    machine_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("machines.id", ondelete="RESTRICT"), nullable=True
    )
    target_temperature_celsius: Mapped[Optional[Decimal]] = mapped_column(Numeric(5, 2), nullable=True)
    actual_temperature_celsius: Mapped[Optional[Decimal]] = mapped_column(Numeric(5, 2), nullable=True)
    target_duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    actual_duration_minutes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    water_volume_liters: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0.00"), nullable=False)
    status: Mapped[BatchProcessStatusEnum] = mapped_column(
        Enum(BatchProcessStatusEnum), default=BatchProcessStatusEnum.QUEUED, nullable=False
    )
    operator_user_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    batch: Mapped[ProductionBatch] = relationship("ProductionBatch", back_populates="processes")
    process_definition: Mapped[ProcessDefinition] = relationship("ProcessDefinition")
    dispensations: Mapped[List[BatchChemicalDispensation]] = relationship(
        "BatchChemicalDispensation", back_populates="batch_process", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("production_batch_id", "step_sequence", name="uq_batch_step_order"),
    )


class BatchChemicalDispensation(Base):
    __tablename__ = "batch_chemical_dispensations"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    batch_process_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("batch_processes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    chemical_item_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("chemical_items.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    chemical_lot_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("chemical_lots.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    source_location_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("inventory_locations.id", ondelete="RESTRICT"), nullable=False
    )
    planned_quantity: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    actual_quantity: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    unit_cost_snapshot: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    total_cost: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    dispensed_by_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    dispensed_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)

    batch_process: Mapped[BatchProcess] = relationship("BatchProcess", back_populates="dispensations")
    chemical_item: Mapped[ChemicalItem] = relationship("ChemicalItem")
    chemical_lot: Mapped[ChemicalLot] = relationship("ChemicalLot")


class QualityInspection(Base, TimestampMixin):
    __tablename__ = "quality_inspections"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    production_batch_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("production_batches.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    inspection_round: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    total_inspected_pieces: Mapped[int] = mapped_column(Integer, nullable=False)
    passed_pieces: Mapped[int] = mapped_column(Integer, nullable=False)
    minor_defect_pieces: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    major_defect_pieces: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    rewash_pieces: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    rejected_plant_damage_pieces: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    rejected_fabric_fault_pieces: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    defect_details: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    result: Mapped[QCResultEnum] = mapped_column(Enum(QCResultEnum), nullable=False)
    inspector_user_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    batch: Mapped[ProductionBatch] = relationship("ProductionBatch", back_populates="inspections")


class DeliveryNote(Base, TimestampMixin):
    __tablename__ = "delivery_notes"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    dn_number: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    gate_pass_number: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    customer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    delivery_date: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    vehicle_number: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    driver_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    driver_phone: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    total_pieces: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[DeliveryStatusEnum] = mapped_column(
        Enum(DeliveryStatusEnum), default=DeliveryStatusEnum.DRAFT, nullable=False
    )
    dispatched_by_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    items: Mapped[List[DeliveryNoteItem]] = relationship(
        "DeliveryNoteItem", back_populates="delivery_note", cascade="all, delete-orphan"
    )


class DeliveryNoteItem(Base):
    __tablename__ = "delivery_note_items"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    delivery_note_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("delivery_notes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    grn_item_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("grn_items.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    production_batch_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, ForeignKey("production_batches.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    dispatched_pieces: Mapped[int] = mapped_column(Integer, nullable=False)
    invoiced_pieces: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_fully_invoiced: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)

    delivery_note: Mapped[DeliveryNote] = relationship("DeliveryNote", back_populates="items")
    grn_item: Mapped[GrnItem] = relationship("GrnItem")

    __table_args__ = (
        CheckConstraint("dispatched_pieces > 0", name="chk_dni_dispatched_pos"),
        CheckConstraint("invoiced_pieces >= 0", name="chk_dni_invoiced_nonneg"),
        CheckConstraint("invoiced_pieces <= dispatched_pieces", name="chk_dni_billing_ceiling"),
    )


class SalesInvoice(Base, TimestampMixin):
    __tablename__ = "sales_invoices"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    invoice_number: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    customer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    invoice_date: Mapped[date] = mapped_column(Date, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    subtotal_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    paid_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    status: Mapped[InvoiceStatusEnum] = mapped_column(
        Enum(InvoiceStatusEnum), default=InvoiceStatusEnum.DRAFT, nullable=False, index=True
    )
    created_by_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    lines: Mapped[List[SalesInvoiceLine]] = relationship(
        "SalesInvoiceLine", back_populates="invoice", cascade="all, delete-orphan"
    )


class SalesInvoiceLine(Base):
    __tablename__ = "sales_invoice_lines"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    sales_invoice_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("sales_invoices.id", ondelete="CASCADE"), nullable=False, index=True
    )
    delivery_note_item_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("delivery_note_items.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    process_definition_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("process_definitions.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    billed_pieces: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_process_rate: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False)
    line_subtotal: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0.00"), nullable=False)
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)

    invoice: Mapped[SalesInvoice] = relationship("SalesInvoice", back_populates="lines")
    delivery_note_item: Mapped[DeliveryNoteItem] = relationship("DeliveryNoteItem")
    process_definition: Mapped[ProcessDefinition] = relationship("ProcessDefinition")

    __table_args__ = (
        UniqueConstraint(
            "delivery_note_item_id", "process_definition_id",
            name="uq_prevent_process_double_billing"
        ),
        CheckConstraint("billed_pieces > 0", name="chk_sil_pieces_pos"),
    )


class PurchaseOrder(Base, TimestampMixin):
    __tablename__ = "purchase_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    po_number: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    vendor_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("vendors.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    order_date: Mapped[date] = mapped_column(Date, nullable=False)
    expected_delivery_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    status: Mapped[POStatusEnum] = mapped_column(
        Enum(POStatusEnum), default=POStatusEnum.DRAFT, nullable=False
    )
    created_by_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    vendor: Mapped[Vendor] = relationship("Vendor")
    items: Mapped[List[PurchaseOrderItem]] = relationship(
        "PurchaseOrderItem", back_populates="purchase_order", cascade="all, delete-orphan"
    )


class PurchaseOrderItem(Base):
    __tablename__ = "purchase_order_items"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    purchase_order_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("purchase_orders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    chemical_item_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("chemical_items.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    ordered_qty: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    received_qty: Mapped[Decimal] = mapped_column(Numeric(12, 4), default=Decimal("0.0000"), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0.00"), nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)

    purchase_order: Mapped[PurchaseOrder] = relationship("PurchaseOrder", back_populates="items")
    chemical_item: Mapped[ChemicalItem] = relationship("ChemicalItem")


class VendorInvoice(Base, TimestampMixin):
    __tablename__ = "vendor_invoices"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    vendor_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("vendors.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    invoice_number: Mapped[str] = mapped_column(String(60), nullable=False)
    purchase_order_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("purchase_orders.id", ondelete="SET NULL"), nullable=True, index=True
    )
    invoice_date: Mapped[date] = mapped_column(Date, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    paid_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    status: Mapped[InvoiceStatusEnum] = mapped_column(
        Enum(InvoiceStatusEnum), default=InvoiceStatusEnum.DRAFT, nullable=False
    )

    vendor: Mapped[Vendor] = relationship("Vendor")
    purchase_order: Mapped[Optional[PurchaseOrder]] = relationship("PurchaseOrder")

    __table_args__ = (
        UniqueConstraint("vendor_id", "invoice_number", name="uq_vendor_invoice_no"),
    )


class CustomerPayment(Base, TimestampMixin):
    __tablename__ = "customer_payments"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    payment_number: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    customer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    payment_date: Mapped[date] = mapped_column(Date, nullable=False)
    payment_method: Mapped[PaymentMethodEnum] = mapped_column(Enum(PaymentMethodEnum), nullable=False)
    reference_number: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    amount_received: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    unallocated_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    is_cleared: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    allocations: Mapped[List[CustomerPaymentAllocation]] = relationship(
        "CustomerPaymentAllocation", back_populates="payment", cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint("amount_received > 0.00", name="chk_cp_received_pos"),
        CheckConstraint("unallocated_amount >= 0.00", name="chk_cp_unalloc_nonneg"),
        CheckConstraint("unallocated_amount <= amount_received", name="chk_cp_unalloc_ceiling"),
    )


class CustomerPaymentAllocation(Base):
    __tablename__ = "customer_payment_allocations"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    customer_payment_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("customer_payments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sales_invoice_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("sales_invoices.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    allocated_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    allocated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)

    payment: Mapped[CustomerPayment] = relationship("CustomerPayment", back_populates="allocations")
    invoice: Mapped[SalesInvoice] = relationship("SalesInvoice")

    __table_args__ = (
        CheckConstraint("allocated_amount > 0.00", name="chk_cpa_amount_pos"),
    )


class FiscalPeriod(Base):
    __tablename__ = "fiscal_periods"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    period_code: Mapped[str] = mapped_column(String(10), unique=True, nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    is_closed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    closed_by_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class PeriodInventorySnapshot(Base):
    __tablename__ = "period_inventory_snapshots"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    fiscal_period_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("fiscal_periods.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    chemical_item_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("chemical_items.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    location_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("inventory_locations.id", ondelete="RESTRICT"), nullable=False
    )
    closing_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    moving_avg_unit_cost: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    total_valuation: Mapped[Decimal] = mapped_column(Numeric(16, 4), nullable=False)
    snapshot_timestamp: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)


class PeriodWIPValuation(Base):
    __tablename__ = "period_wip_valuations"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    fiscal_period_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("fiscal_periods.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    production_batch_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("production_batches.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    unprocessed_pieces: Mapped[int] = mapped_column(Integer, nullable=False)
    absorbed_chemical_cost: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    absorbed_utility_overhead: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    total_wip_valuation: Mapped[Decimal] = mapped_column(Numeric(16, 2), nullable=False)
    valuation_date: Mapped[date] = mapped_column(Date, nullable=False)
