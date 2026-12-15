"""
Production Lots (Step 9.3.1): allocate portions of confirmed GRN items.

Quantities
    allocated(item) = sum(planned_qty) of the item's DRAFT lots
    available(item) = received_qty - allocated(item)
A draft lot reserves its planned quantity; a cancelled lot reserves nothing
(its record and number are kept). The rule "allocated <= received" spans
several rows, so it cannot be a database constraint; it is enforced here.

Transaction / locking design (one consistent order for every operation
that changes a reservation — create, update, cancel):

    0. start a fresh transaction at READ COMMITTED (MySQL/MariaDB)
    1. plain read of the immutable keys (lot -> grn_item_id)
    2. GRN item row       SELECT ... FOR UPDATE  (the allocation mutex)
    3. its GRN            current read of the status (must be CONFIRMED)
    4. the lot itself     SELECT ... FOR UPDATE  (update / cancel only)
    5. the item's DRAFT lots, SELECT ... FOR UPDATE (current rows)
    6. document_sequences row FOR UPDATE         (create only, last)

* Every writer of an item's reservations holds the item's exclusive lock,
  so the reservations of one item change strictly one at a time.
* READ COMMITTED (per transaction; the connection's default is restored
  when it returns to the pool) is used deliberately:
    - every statement reads the latest committed rows, so a request can
      never decide from an old REPEATABLE READ snapshot taken before it
      waited for the item lock (any earlier read-only transaction of the
      request — e.g. loading the signed-in user — is ended first);
    - InnoDB takes no gap locks at READ COMMITTED. Under REPEATABLE READ the
      "FOR UPDATE ... WHERE grn_item_id = ?" range read locks index gaps
      that neighbouring items share, and concurrent first lots on
      *different* items then block each other's INSERTs (found by the
      MySQL tests: lock-wait timeouts on simultaneous first-use numbering).
  ``populate_existing`` refreshes any ORM objects already in the session.
* CONFIRMED is a terminal GRN status, so reading it after the item lock is
  sufficient; no GRN row lock is taken (GRN edits lock the GRN first, so
  not locking it here also rules out lock-order deadlocks with them).
* Lock waits that end in a deadlock or lock-wait timeout are rolled back
  completely and reported as 409 CONCURRENT_UPDATE (nothing is written,
  no audit row is kept); the employee simply retries.
* Row versions add optimistic protection for edits (STALE_VERSION), but
  quantity safety never depends on them or on the frontend.
* Changes go through the ORM, so the automatic audit listener records
  INSERT / UPDATE / STATUS_TRANSITION rows in the same transaction.

PUT semantics (update_draft): partial update. Only the fields present in
the body change; an absent optional field keeps its value; an optional
field sent as null or "" is cleared. ``version`` is required. The source
GRN item, lot number and status are immutable here (sending the current
value is tolerated, a different value is refused).

Timestamps are returned as stored (naive; database server time for
created_at/updated_at, UTC for cancelled_at — same convention as GRNs).

Response construction and commit (Step 9.3.1A)
    create / update / cancel: validate -> lock -> change -> flush (the audit
    listener inserts its rows in the same transaction) -> build the complete
    response as plain JSON values -> COMMIT -> return the prepared dict.
    Nothing touches the ORM or the database after COMMIT, so a committed
    change can no longer be reported as failed by a later query. If building
    the response fails, the change and its audit rows roll back together.
    Outcomes the caller sees:
      * any error before COMMIT          -> rolled back; nothing was saved
        (deadlock / lock-wait timeout -> 409 CONCURRENT_UPDATE)
      * the server rejects the COMMIT     -> rolled back; deadlock / lock-wait
        timeout -> 409 CONCURRENT_UPDATE, otherwise the error is raised
      * connection lost during COMMIT     -> 503 COMMIT_OUTCOME_UNKNOWN: the
        change may or may not have been saved. It is never retried
        automatically; the employee is told to check before trying again.
    Limitation: this narrows the post-commit failure window but is not
    request idempotency — a client that times out and resubmits a creation
    can still create a second lot. There is no idempotency key yet.

Transaction ownership
    Each write runs in a transaction owned by the service: it ends the
    caller's read-only transaction and starts its own. It therefore refuses
    to start (TransactionOwnershipError, a programming error -> HTTP 500)
    if the session holds unsaved work — pending objects or changes flushed
    but not committed — and in that case touches nothing: it neither
    commits nor discards that work. Once the service owns the transaction,
    any failure rolls it back completely. These standalone write services
    are NOT designed to be composed inside a larger caller-owned
    transaction.

*** Step 9.3.2 compatibility — reservations ***
    Reserved quantity is computed from DRAFT lots only (``RESERVING_STATUSES``)
    because 9.3.1 has just DRAFT and CANCELLED. When 9.3.2 adds approved /
    released / in-process statuses they MUST be added to RESERVING_STATUSES
    (and to every query that uses it); otherwise approving or releasing a
    lot would silently release its reserved quantity and allow
    over-allocation.
"""
from __future__ import annotations

import math
import re
from datetime import date, datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from sqlalchemy import case, event, func, or_, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from ..models.customer import Customer, GarmentStyle, normalize_style_code
from ..models.grn import MAX_LINE_QTY, Grn, GrnItem, GrnStatusEnum
from ..models.production_lot import (
    CANCEL_REASON_MAX, CUSTOMER_INSTRUCTIONS_MAX, LOT_NAME_MAX, REMARKS_MAX,
    ProductionLot, ProductionLotStatusEnum,
)
from ..models.user import User
from . import document_sequence_service as sequences
from .errors import ServiceError, conflict, not_found
from .style_service import _paging

LOT_SEQUENCE = "LOT"
LOT_PREFIX = "LOT"
DRAFT = ProductionLotStatusEnum.DRAFT
CANCELLED = ProductionLotStatusEnum.CANCELLED
# Statuses whose planned quantity is reserved against the GRN item.
# Step 9.3.2 MUST extend this when it adds active/approved statuses (see module docstring).
RESERVING_STATUSES = (DRAFT,)

# Upper bounds that keep values inside their database column types, so an
# oversized identifier or version is a 400/404, never a driver overflow (500).
INT_MAX = 2_147_483_647                 # INT columns (customers.id, row_version)
BIGINT_MAX = 9_223_372_036_854_775_807  # BIGINT columns (grn_items.id, production_lots.id)
MAX_PAGE = 1_000_000
_ASCII_DIGITS = re.compile(r"[0-9]+")   # str.isdigit() also accepts e.g. superscripts

UNALLOCATED = "UNALLOCATED"
PARTIALLY_ALLOCATED = "PARTIALLY_ALLOCATED"
FULLY_ALLOCATED = "FULLY_ALLOCATED"

_EDITABLE_TEXT = {
    "lot_name": LOT_NAME_MAX,
    "customer_instructions": CUSTOMER_INSTRUCTIONS_MAX,
    "remarks": REMARKS_MAX,
}
_IMMUTABLE = ("grn_item_id", "lot_number", "status")
_SYSTEM_FIELDS = ("lot_number", "status", "row_version", "version", "created_by_id", "updated_by_id",
                  "cancelled_by_id", "cancelled_at", "cancel_reason", "id")
# MySQL/MariaDB: 1213 deadlock, 1205 lock wait timeout.
_RETRYABLE_DB_ERRORS = {1205, 1213}
# Client-side MySQL errors (>= 2000, e.g. 2006 server gone, 2013 lost
# connection) mean the server's answer never arrived.
_CLIENT_ERROR_MIN = 2000


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def allocation_status(received: int, allocated: int) -> str:
    if allocated <= 0:
        return UNALLOCATED
    if allocated >= received:
        return FULLY_ALLOCATED
    return PARTIALLY_ALLOCATED


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _whole(value: Any, field: str, *, minimum: int = 1, maximum: Optional[int] = None) -> int:
    """Strict whole number: ints, ASCII digit strings or finite integral floats.

    Booleans, null, NaN/Infinity, fractions, signs, non-ASCII digits (e.g.
    superscripts) and over-long strings are refused with a 400, never a 500.
    """
    bad = ServiceError(f"{field} must be a whole number", errors={field: "Must be a whole number"})
    bound = f"between {minimum:,} and {maximum:,}" if maximum is not None else f"at least {minimum}"
    out_of_range = ServiceError(f"{field} must be {bound}", errors={field: f"Must be {bound}"})
    if isinstance(value, bool) or value is None:
        raise bad
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            raise bad
        if abs(value) > 2 ** 53:            # beyond exact float integers
            raise out_of_range
        value = int(value)
    elif isinstance(value, str):
        text = value.strip()
        if not _ASCII_DIGITS.fullmatch(text):
            raise bad
        if len(text) > 19:                  # longer than any permitted bound
            raise out_of_range
        value = int(text)
    elif not isinstance(value, int):
        raise bad
    if value < minimum or (maximum is not None and value > maximum):
        raise out_of_range
    return value


def _lot_paging(args: Dict[str, Any]) -> Tuple[int, int]:
    page, size = _paging(args)
    if page > MAX_PAGE:
        raise ServiceError(f"page must be at most {MAX_PAGE:,}")
    return page, size


def _existing_lot_id(lot_id: Any) -> int:
    """Path ids beyond BIGINT cannot exist: report 404 instead of overflowing the driver."""
    if isinstance(lot_id, bool) or not isinstance(lot_id, int) or not 1 <= lot_id <= BIGINT_MAX:
        raise not_found("Production lot")
    return lot_id


def _text(value: Any, field: str, limit: int) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ServiceError(f"{field} must be text", errors={field: "Must be text"})
    value = value.strip()
    if len(value) > limit:
        raise ServiceError(f"{field} must be at most {limit:,} characters",
                           errors={field: f"Max {limit:,} characters"})
    return value or None


def _body(data: Any) -> Dict[str, Any]:
    if not isinstance(data, dict):
        raise ServiceError("Invalid request body")
    return data


def _check_version(lot: ProductionLot, data: Dict[str, Any]) -> None:
    if "version" not in data:
        raise ServiceError("version is required", errors={"version": "Required"})
    version = _whole(data.get("version"), "version", maximum=INT_MAX)
    if version != lot.row_version:
        raise conflict(
            "This production lot was changed by someone else. Reload it and try again.",
            "STALE_VERSION", errors={"current_version": lot.row_version},
        )


def _require_draft(lot: ProductionLot) -> None:
    if lot.status != DRAFT:
        raise conflict(
            f"Production lot {lot.lot_number} is {lot.status.value.lower()} and can no longer be changed",
            "LOT_NOT_DRAFT",
        )


def _insufficient(available: int, requested: int, received: int) -> ServiceError:
    return conflict(
        f"Only {available:,} of {received:,} pieces are available for allocation on this GRN item "
        f"({requested:,} requested). The available quantity may have just changed; review it and try again.",
        "INSUFFICIENT_AVAILABLE_QTY",
        errors={"planned_qty": f"At most {available:,}", "available_qty": available},
    )


def _is_retryable(exc: DBAPIError) -> bool:
    orig = getattr(exc, "orig", None)
    code = orig.args[0] if orig is not None and getattr(orig, "args", None) else None
    return code in _RETRYABLE_DB_ERRORS


def _concurrent_update() -> ServiceError:
    return conflict(
        "Another employee was changing this GRN item at the same time. Nothing was saved; please try again.",
        "CONCURRENT_UPDATE",
    )


# ---------------------------------------------------------------------------
# Locking helpers (see module docstring for the order)
# ---------------------------------------------------------------------------

def _lock_source(session: Session, grn_item_id: int) -> Tuple[Grn, GrnItem]:
    item = session.scalar(
        select(GrnItem).where(GrnItem.id == grn_item_id)
        .with_for_update().execution_options(populate_existing=True)
    )
    if item is None:
        raise ServiceError("GRN item not found", status_code=404, code="NOT_FOUND",
                           errors={"grn_item_id": "Not found"})
    grn = session.scalar(select(Grn).where(Grn.id == item.grn_id).execution_options(populate_existing=True))
    if grn.status != GrnStatusEnum.CONFIRMED:
        raise conflict(
            f"GRN {grn.paper_grn_number or grn.grn_number} is {grn.status.value.lower()}; "
            "only items of confirmed GRNs can be allocated to production lots",
            "GRN_NOT_CONFIRMED",
        )
    return grn, item


def _lock_lot(session: Session, lot_id: int) -> ProductionLot:
    return session.scalar(
        select(ProductionLot).where(ProductionLot.id == lot_id)
        .with_for_update().execution_options(populate_existing=True)
    )


def _locked_draft_lots(session: Session, grn_item_id: int) -> List[ProductionLot]:
    """Current (locking) read of the item's reserving lots."""
    return list(session.scalars(
        select(ProductionLot)
        .where(ProductionLot.grn_item_id == grn_item_id, ProductionLot.status.in_(RESERVING_STATUSES))
        .order_by(ProductionLot.id)
        .with_for_update().execution_options(populate_existing=True)
    ))


class TransactionOwnershipError(RuntimeError):
    """The caller's session holds unsaved work, so the service will not start
    its own write transaction (programming error; nothing is touched)."""


class CommitOutcomeUnknown(ServiceError):
    """The connection failed while COMMIT was in flight: saved or not is unknown."""


# Session.info flag: this session flushed changes in its current (not yet
# committed or rolled back) transaction. Maintained for every Session.
_FLUSHED_UNCOMMITTED = "wpms_flushed_uncommitted"


@event.listens_for(Session, "after_flush")
def _mark_flushed(session: Session, _flush_context) -> None:
    session.info[_FLUSHED_UNCOMMITTED] = True


@event.listens_for(Session, "after_transaction_end")
def _clear_flushed(session: Session, transaction) -> None:
    if transaction.parent is None:          # the outermost transaction ended
        session.info.pop(_FLUSHED_UNCOMMITTED, None)


def _ensure_owned(session: Session) -> None:
    """Refuse — without committing or discarding anything — when the caller has unsaved work."""
    pending = bool(session.new or session.dirty or session.deleted)
    if pending or session.info.get(_FLUSHED_UNCOMMITTED):
        raise TransactionOwnershipError(
            "Production lot writes own their transaction and cannot run while the session holds "
            "unsaved changes; commit or roll back the caller's work first. Nothing was changed."
        )


def _begin_write(session: Session) -> None:
    """Start the write in its own READ COMMITTED transaction (see module docstring)."""
    session.rollback()  # ends the caller's read-only transaction (e.g. the signed-in user lookup)
    if session.get_bind().dialect.name in sequences.MYSQL_FAMILY:
        session.connection(execution_options={"isolation_level": "READ COMMITTED"})


def _server_error_code(exc: BaseException) -> Optional[int]:
    orig = getattr(exc, "orig", None)
    code = orig.args[0] if orig is not None and getattr(orig, "args", None) else None
    return code if isinstance(code, int) and not isinstance(code, bool) else None


def _commit_outcome_unknown() -> ServiceError:
    return CommitOutcomeUnknown(
        "The connection to the database was interrupted while this change was being saved, so it is "
        "not known whether it was saved. Check the production lot (or the Production Lots list) "
        "before trying again.",
        status_code=503, code="COMMIT_OUTCOME_UNKNOWN",
    )


def _quiet_rollback(session: Session) -> None:
    try:
        session.rollback()
    except Exception:  # pragma: no cover - connection already gone; the session is reset anyway
        pass


def _write(session: Session, operation: Callable[[], Dict[str, Any]]) -> Dict[str, Any]:
    """Run *operation* (lock, change, flush, build the response) in a
    transaction owned by the service, then COMMIT and return the prepared
    response. No ORM or database access happens after COMMIT."""
    _ensure_owned(session)                  # outside the try: refusing must not roll back the caller
    try:
        _begin_write(session)
        response = operation()
        if session.new or session.dirty or session.deleted:
            session.flush()                 # every statement runs before COMMIT
    except ServiceError:
        session.rollback()
        raise
    except DBAPIError as exc:
        session.rollback()
        if _is_retryable(exc):
            raise _concurrent_update()
        raise
    except Exception:
        session.rollback()
        raise
    try:
        session.commit()                    # emits only COMMIT: all changes are already flushed
    except DBAPIError as exc:
        code = _server_error_code(exc)
        _quiet_rollback(session)
        if code is not None and code < _CLIENT_ERROR_MIN and not exc.connection_invalidated:
            # The server answered and rejected the COMMIT: the transaction was rolled back.
            if code in _RETRYABLE_DB_ERRORS:
                raise _concurrent_update()
            raise
        raise _commit_outcome_unknown() from exc
    except Exception as exc:
        _quiet_rollback(session)
        raise _commit_outcome_unknown() from exc
    return response


# ---------------------------------------------------------------------------
# Serialisation
# ---------------------------------------------------------------------------

def _iso(value) -> Optional[str]:
    return value.isoformat() if value else None


def _user_brief(session: Session, user_id: Optional[int]) -> Optional[Dict[str, Any]]:
    if user_id is None:
        return None
    user = session.get(User, user_id)
    if user is None:
        return {"id": user_id, "username": None, "full_name": None}
    return {"id": user.id, "username": user.username, "full_name": user.full_name}


def _source_dict(item: GrnItem, grn: Grn, customer: Customer, style: GarmentStyle) -> Dict[str, Any]:
    return {
        "grn_item_id": item.id,
        "grn_id": grn.id,
        "grn_number": grn.grn_number,
        "paper_grn_number": grn.paper_grn_number,
        "received_date": _iso(grn.received_date),
        "customer_id": customer.id,
        "customer_code": customer.code,
        "customer_name": customer.company_name,
        "customer_is_active": bool(customer.is_active),
        "style_id": style.id,
        "style_code": style.style_code,
        "style_name": style.style_name,
        "style_is_active": bool(style.is_active),
        "received_qty": item.received_qty,
    }


def _lot_summary(lot: ProductionLot, item: GrnItem, grn: Grn, customer: Customer,
                 style: GarmentStyle) -> Dict[str, Any]:
    data = {
        "id": lot.id,
        "lot_number": lot.lot_number,
        "lot_name": lot.lot_name,
        "planned_qty": lot.planned_qty,
        "status": lot.status.value,
        "version": lot.row_version,
        "created_at": _iso(lot.created_at),
        "updated_at": _iso(lot.updated_at),
        "cancelled_at": _iso(lot.cancelled_at),
    }
    data.update(_source_dict(item, grn, customer, style))
    return data


def _allocated(session: Session, grn_item_id: int) -> Tuple[int, int]:
    """(allocated qty, draft lot count) — plain read, for display only."""
    row = session.execute(
        select(func.coalesce(func.sum(ProductionLot.planned_qty), 0), func.count(ProductionLot.id))
        .where(ProductionLot.grn_item_id == grn_item_id, ProductionLot.status.in_(RESERVING_STATUSES))
    ).one()
    return int(row[0]), int(row[1])


def lot_detail(session: Session, lot: ProductionLot) -> Dict[str, Any]:
    item = session.get(GrnItem, lot.grn_item_id)
    grn = session.get(Grn, item.grn_id)
    customer = session.get(Customer, grn.customer_id)
    style = session.get(GarmentStyle, item.style_id)
    data = _lot_summary(lot, item, grn, customer, style)
    allocated, lot_count = _allocated(session, item.id)
    reserved_here = lot.planned_qty if lot.status in RESERVING_STATUSES else 0
    data.update({
        "customer_instructions": lot.customer_instructions,
        "remarks": lot.remarks,
        "cancel_reason": lot.cancel_reason,
        "created_by": _user_brief(session, lot.created_by_id),
        "updated_by": _user_brief(session, lot.updated_by_id),
        "cancelled_by": _user_brief(session, lot.cancelled_by_id),
        "allocation": {
            "received_qty": item.received_qty,
            "allocated_qty": allocated,
            "available_qty": item.received_qty - allocated,
            "allocation_status": allocation_status(item.received_qty, allocated),
            "draft_lot_count": lot_count,
            # Largest planned_qty this lot could be given right now (drafts only).
            "max_planned_qty": (item.received_qty - allocated + reserved_here) if lot.status == DRAFT else None,
        },
    })
    return data


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------

def _allocation_subquery():
    return (
        select(
            ProductionLot.grn_item_id.label("grn_item_id"),
            func.sum(ProductionLot.planned_qty).label("allocated"),
            func.count(ProductionLot.id).label("lots"),
        )
        .where(ProductionLot.status.in_(RESERVING_STATUSES))
        .group_by(ProductionLot.grn_item_id)
        .subquery()
    )


def _like(q: str) -> str:
    return f"%{q.upper().replace('%', '').replace('_', '')}%"


class ProductionLotService:
    @staticmethod
    def list_available_items(session: Session, args: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """Items of CONFIRMED GRNs with their allocation summary.

        allocation filter: open (default: unallocated or partial), unallocated,
        partial, full, all.
        """
        alloc = _allocation_subquery()
        allocated = func.coalesce(alloc.c.allocated, 0)
        stmt = (
            select(GrnItem, Grn, Customer, GarmentStyle, allocated, func.coalesce(alloc.c.lots, 0))
            .join(Grn, Grn.id == GrnItem.grn_id)
            .join(Customer, Customer.id == Grn.customer_id)
            .join(GarmentStyle, GarmentStyle.id == GrnItem.style_id)
            .outerjoin(alloc, alloc.c.grn_item_id == GrnItem.id)
            .where(Grn.status == GrnStatusEnum.CONFIRMED)
        )
        mode = (args.get("allocation") or "open").lower()
        if mode == "open":
            stmt = stmt.where(allocated < GrnItem.received_qty)
        elif mode == "unallocated":
            stmt = stmt.where(allocated == 0)
        elif mode == "partial":
            stmt = stmt.where(allocated > 0, allocated < GrnItem.received_qty)
        elif mode == "full":
            stmt = stmt.where(allocated >= GrnItem.received_qty)
        elif mode != "all":
            raise ServiceError("allocation must be open, unallocated, partial, full or all")
        if args.get("customer_id"):
            stmt = stmt.where(Grn.customer_id == _whole(args["customer_id"], "customer_id", maximum=INT_MAX))
        if args.get("grn_item_id"):
            stmt = stmt.where(GrnItem.id == _whole(args["grn_item_id"], "grn_item_id", maximum=BIGINT_MAX))
        q = (args.get("q") or "").strip()
        if q:
            if len(q) > 100:
                raise ServiceError("Search text is too long")
            like = _like(q)
            stmt = stmt.where(or_(
                func.upper(Grn.paper_grn_number).like(like),
                func.upper(Grn.grn_number).like(like),
                GarmentStyle.style_code_key.like(f"%{normalize_style_code(q).replace('%', '').replace('_', '')}%"),
                func.upper(GarmentStyle.style_name).like(like),
                func.upper(Customer.company_name).like(like),
                func.upper(Customer.code).like(like),
            ))
        total = session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
        page, size = _lot_paging(args)
        rows = session.execute(
            stmt.order_by(Grn.received_date.desc(), Grn.id.desc(), GrnItem.id)
            .offset((page - 1) * size).limit(size)
        ).all()
        data = []
        for item, grn, customer, style, alloc_qty, lots in rows:
            alloc_qty = int(alloc_qty)
            entry = _source_dict(item, grn, customer, style)
            entry.update({
                "allocated_qty": alloc_qty,
                "available_qty": item.received_qty - alloc_qty,
                "allocation_status": allocation_status(item.received_qty, alloc_qty),
                "lot_count": int(lots),
            })
            data.append(entry)
        return data, {"total": total, "page": page, "page_size": size}

    @staticmethod
    def summary(session: Session) -> Dict[str, Any]:
        """Global totals over all confirmed GRN items (list filters do not apply)."""
        alloc = _allocation_subquery()
        allocated = func.coalesce(alloc.c.allocated, 0)
        row = session.execute(
            select(
                func.coalesce(func.sum(GrnItem.received_qty), 0),
                func.coalesce(func.sum(allocated), 0),
                func.count(GrnItem.id),
                func.coalesce(func.sum(case((allocated >= GrnItem.received_qty, 1), else_=0)), 0),
                func.coalesce(func.sum(case((allocated == 0, 1), else_=0)), 0),
            )
            .select_from(GrnItem)
            .join(Grn, Grn.id == GrnItem.grn_id)
            .outerjoin(alloc, alloc.c.grn_item_id == GrnItem.id)
            .where(Grn.status == GrnStatusEnum.CONFIRMED)
        ).one()
        received, allocated_qty, items, full_items, unallocated_items = (int(v) for v in row)
        counts = dict(session.execute(
            select(ProductionLot.status, func.count(ProductionLot.id)).group_by(ProductionLot.status)
        ).all())
        return {
            "confirmed_received_qty": received,
            "allocated_qty": allocated_qty,
            "unallocated_qty": received - allocated_qty,
            "draft_lot_count": int(counts.get(DRAFT, 0)),
            "cancelled_lot_count": int(counts.get(CANCELLED, 0)),
            "confirmed_item_count": items,
            "fully_allocated_item_count": full_items,
            "unallocated_item_count": unallocated_items,
            "partially_allocated_item_count": items - full_items - unallocated_items,
        }

    @staticmethod
    def list_lots(session: Session, args: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        stmt = (
            select(ProductionLot, GrnItem, Grn, Customer, GarmentStyle)
            .join(GrnItem, GrnItem.id == ProductionLot.grn_item_id)
            .join(Grn, Grn.id == GrnItem.grn_id)
            .join(Customer, Customer.id == Grn.customer_id)
            .join(GarmentStyle, GarmentStyle.id == GrnItem.style_id)
        )
        if args.get("status"):
            try:
                stmt = stmt.where(ProductionLot.status == ProductionLotStatusEnum(str(args["status"]).upper()))
            except ValueError:
                raise ServiceError("status must be DRAFT or CANCELLED")
        if args.get("customer_id"):
            stmt = stmt.where(Grn.customer_id == _whole(args["customer_id"], "customer_id", maximum=INT_MAX))
        if args.get("grn_item_id"):
            stmt = stmt.where(ProductionLot.grn_item_id == _whole(args["grn_item_id"], "grn_item_id", maximum=BIGINT_MAX))
        q = (args.get("q") or "").strip()
        if q:
            if len(q) > 100:
                raise ServiceError("Search text is too long")
            like = _like(q)
            stmt = stmt.where(or_(
                func.upper(ProductionLot.lot_number).like(like),
                func.upper(ProductionLot.lot_name).like(like),
                func.upper(Grn.paper_grn_number).like(like),
                func.upper(Grn.grn_number).like(like),
                GarmentStyle.style_code_key.like(f"%{normalize_style_code(q).replace('%', '').replace('_', '')}%"),
                func.upper(Customer.company_name).like(like),
            ))
        sort = (args.get("sort") or "newest").lower()
        orders = {
            "newest": (ProductionLot.id.desc(),),
            "oldest": (ProductionLot.id.asc(),),
            "lot_number": (ProductionLot.lot_number.asc(),),
            "qty_desc": (ProductionLot.planned_qty.desc(), ProductionLot.id.desc()),
            "qty_asc": (ProductionLot.planned_qty.asc(), ProductionLot.id.desc()),
        }
        if sort not in orders:
            raise ServiceError("sort must be newest, oldest, lot_number, qty_desc or qty_asc")
        total = session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
        page, size = _lot_paging(args)
        rows = session.execute(stmt.order_by(*orders[sort]).offset((page - 1) * size).limit(size)).all()
        return [_lot_summary(*row) for row in rows], {"total": total, "page": page, "page_size": size}

    @staticmethod
    def get_lot(session: Session, lot_id: int) -> Dict[str, Any]:
        lot = session.get(ProductionLot, _existing_lot_id(lot_id))
        if lot is None:
            raise not_found("Production lot")
        return lot_detail(session, lot)

    # -- writes ------------------------------------------------------------

    @staticmethod
    def create_draft(session: Session, data: Any, user_id: int, today: Optional[date] = None) -> Dict[str, Any]:
        _ensure_owned(session)
        data = _body(data)
        given_system = [f for f in _SYSTEM_FIELDS if f in data]
        if given_system:
            raise ServiceError("These fields are set by the system: " + ", ".join(given_system),
                               code="IMMUTABLE_FIELD", errors={f: "Set by the system" for f in given_system})
        if data.get("grn_item_id") in (None, ""):
            raise ServiceError("Select the source GRN item", errors={"grn_item_id": "Required"})
        grn_item_id = _whole(data.get("grn_item_id"), "grn_item_id", maximum=BIGINT_MAX)
        if data.get("planned_qty") in (None, ""):
            raise ServiceError("Planned quantity is required", errors={"planned_qty": "Required"})
        planned = _whole(data.get("planned_qty"), "planned_qty", maximum=MAX_LINE_QTY)
        texts = {f: _text(data.get(f), f, limit) for f, limit in _EDITABLE_TEXT.items()}

        def operation():
            _grn, item = _lock_source(session, grn_item_id)
            allocated = sum(l.planned_qty for l in _locked_draft_lots(session, item.id))
            available = item.received_qty - allocated
            if planned > available:
                raise _insufficient(available, planned, item.received_qty)
            lot = ProductionLot(
                lot_number=sequences.next_number(session, LOT_SEQUENCE, LOT_PREFIX, today, "production lot"),
                grn_item_id=item.id,
                planned_qty=planned,
                status=DRAFT,
                row_version=1,
                created_by_id=user_id,
                **texts,
            )
            session.add(lot)
            session.flush()                 # lot INSERT + automatic audit INSERT
            return lot_detail(session, lot)  # plain values, built before COMMIT

        return _write(session, operation)

    @staticmethod
    def update_draft(session: Session, lot_id: int, data: Any, user_id: int) -> Dict[str, Any]:
        _ensure_owned(session)
        lot_id = _existing_lot_id(lot_id)
        data = _body(data)
        ref = session.execute(
            select(ProductionLot.id, ProductionLot.grn_item_id, ProductionLot.lot_number)
            .where(ProductionLot.id == lot_id)
        ).first()
        if ref is None:
            raise not_found("Production lot")
        # Immutable fields: same value tolerated, different value refused.
        changed_immutable = []
        if "grn_item_id" in data and str(data["grn_item_id"]).strip() != str(ref.grn_item_id):
            changed_immutable.append("grn_item_id")
        if "lot_number" in data and str(data["lot_number"]).strip().upper() != ref.lot_number:
            changed_immutable.append("lot_number")
        if "status" in data and str(data["status"]).strip().upper() != DRAFT.value:
            changed_immutable.append("status")
        for field in ("created_by_id", "updated_by_id", "cancelled_by_id", "cancelled_at", "cancel_reason"):
            if field in data:
                changed_immutable.append(field)
        if changed_immutable:
            raise ServiceError(
                "These fields cannot be changed: " + ", ".join(changed_immutable)
                + ("" if "status" not in changed_immutable else " (use the cancel action to cancel a lot)"),
                code="IMMUTABLE_FIELD", errors={f: "Cannot be changed" for f in changed_immutable},
            )
        planned = (_whole(data.get("planned_qty"), "planned_qty", maximum=MAX_LINE_QTY)
                   if "planned_qty" in data else None)
        texts = {f: _text(data.get(f), f, limit) for f, limit in _EDITABLE_TEXT.items() if f in data}

        def operation():
            _grn, item = _lock_source(session, ref.grn_item_id)
            lot = _lock_lot(session, lot_id)
            _require_draft(lot)
            _check_version(lot, data)
            changes = dict(texts)
            if planned is not None and planned != lot.planned_qty:
                others = sum(l.planned_qty for l in _locked_draft_lots(session, item.id) if l.id != lot.id)
                maximum = item.received_qty - others
                if planned > maximum:
                    raise _insufficient(maximum, planned, item.received_qty)
                changes["planned_qty"] = planned
            changes = {k: v for k, v in changes.items() if getattr(lot, k) != v}
            if changes:
                for field, value in changes.items():
                    setattr(lot, field, value)
                lot.updated_by_id = user_id
                lot.row_version += 1
                session.flush()             # lot UPDATE + automatic audit INSERT
            return lot_detail(session, lot)

        return _write(session, operation)

    @staticmethod
    def cancel(session: Session, lot_id: int, data: Any, user_id: int) -> Dict[str, Any]:
        _ensure_owned(session)
        lot_id = _existing_lot_id(lot_id)
        data = _body(data)
        ref = session.execute(
            select(ProductionLot.id, ProductionLot.grn_item_id).where(ProductionLot.id == lot_id)
        ).first()
        if ref is None:
            raise not_found("Production lot")
        reason = _text(data.get("reason"), "reason", CANCEL_REASON_MAX)
        if not reason:
            raise ServiceError("Enter the reason for cancelling this lot", code="VALIDATION_ERROR",
                               errors={"reason": "Required"})

        def operation():
            _lock_source(session, ref.grn_item_id)
            lot = _lock_lot(session, lot_id)
            _require_draft(lot)
            _check_version(lot, data)
            lot.status = CANCELLED
            lot.cancelled_by_id = user_id
            lot.cancelled_at = _utcnow()
            lot.cancel_reason = reason
            lot.updated_by_id = user_id
            lot.row_version += 1
            session.flush()                 # lot UPDATE + automatic STATUS_TRANSITION audit
            return lot_detail(session, lot)

        return _write(session, operation)
