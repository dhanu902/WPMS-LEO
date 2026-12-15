"""
Goods Received Notes (Step 9.2).

Lifecycle: DRAFT -> CONFIRMED (locked) or DRAFT -> CANCELLED.
Only drafts can be edited or cancelled; confirmed GRNs can never be edited
or deleted (no delete endpoint exists at all).

Concurrency:
  * Every change locks the GRN row (SELECT ... FOR UPDATE) and checks the
    client's ``version`` against ``row_version``; a stale or repeated
    request gets 409 instead of silently overwriting or double-confirming.
  * GRN numbers come from ``document_sequences`` under a row lock, inside
    the same transaction as the new GRN: numbers are unique; a rolled-back
    transaction may leave a gap (acceptable for GRNs, documented).
"""
from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models.customer import Customer, GarmentStyle
from ..models.grn import MAX_LINE_QTY, Grn, GrnItem, GrnStatusEnum
from ..models.user import User
from . import document_sequence_service as sequences
from .errors import ServiceError, conflict, not_found
from .style_service import _paging

GRN_SEQUENCE = "GRN"
MAX_LINES = 200
_HEADER_LIMITS = {"customer_reference": 60, "vehicle_number": 30, "remarks": 500}
ITEM_REMARKS_MAX = 255
CANCEL_REASON_MAX = 255


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def format_grn_number(year: int, value: int) -> str:
    return f"GRN-{year:04d}-{value:06d}"


def next_grn_number(session: Session, today: Optional[date] = None) -> str:
    """Allocate the next GRN number for the entry year (caller commits).

    Uses the shared yearly sequence logic (document_sequence_service); the
    behaviour, locking and first-use strategy are unchanged.
    """
    year, value = sequences.next_value(session, GRN_SEQUENCE, today, "GRN")
    return format_grn_number(year, value)


# Kept for backward compatibility with code that imported it from here.
_create_sequence_row = sequences.create_sequence_row


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

def _int(value: Any, field: str, *, minimum: int = 1, maximum: Optional[int] = None) -> int:
    if isinstance(value, bool) or value is None:
        raise ServiceError(f"{field} must be a whole number", errors={field: "Must be a whole number"})
    if isinstance(value, float):
        if not value.is_integer():
            raise ServiceError(f"{field} must be a whole number", errors={field: "Must be a whole number"})
        value = int(value)
    if isinstance(value, str):
        text = value.strip()
        if not text.isdigit():
            raise ServiceError(f"{field} must be a whole number", errors={field: "Must be a whole number"})
        value = int(text)
    if not isinstance(value, int):
        raise ServiceError(f"{field} must be a whole number", errors={field: "Must be a whole number"})
    if value < minimum or (maximum is not None and value > maximum):
        bound = f"between {minimum:,} and {maximum:,}" if maximum is not None else f"at least {minimum}"
        raise ServiceError(f"{field} must be {bound}", errors={field: f"Must be {bound}"})
    return value


def _text(value: Any, field: str, limit: int) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ServiceError(f"{field} must be text", errors={field: "Must be text"})
    value = value.strip()
    if len(value) > limit:
        raise ServiceError(f"{field} must be at most {limit} characters", errors={field: f"Max {limit} characters"})
    return value or None


def _received_date(value: Any) -> date:
    if not value or not isinstance(value, str):
        raise ServiceError("Received date is required", errors={"received_date": "Required"})
    try:
        parsed = date.fromisoformat(value.strip()[:10])
    except ValueError:
        raise ServiceError("Received date must be YYYY-MM-DD", errors={"received_date": "Invalid date"})
    if parsed > date.today():
        raise ServiceError("Received date cannot be in the future", errors={"received_date": "In the future"})
    if parsed.year < 2000:
        raise ServiceError("Received date is not plausible", errors={"received_date": "Invalid date"})
    return parsed


def _active_customer(session: Session, raw: Any) -> Customer:
    customer = session.get(Customer, _int(raw, "customer_id"))
    if not customer:
        raise not_found("Customer")
    if not customer.is_active:
        raise conflict("Customer is inactive", "CUSTOMER_INACTIVE")
    return customer


def _parse_items(session: Session, raw_items: Any, customer_id: int) -> List[Dict[str, Any]]:
    if raw_items is None:
        return []
    if not isinstance(raw_items, list):
        raise ServiceError("items must be a list")
    if len(raw_items) > MAX_LINES:
        raise ServiceError(f"A GRN can have at most {MAX_LINES} lines")
    lines: List[Dict[str, Any]] = []
    line_errors: Dict[str, Any] = {}
    seen: Dict[int, int] = {}
    for index, raw in enumerate(raw_items):
        if not isinstance(raw, dict):
            raise ServiceError(f"Line {index + 1}: invalid line")
        try:
            style_id = _int(raw.get("style_id"), "style_id")
            qty = _int(raw.get("received_qty"), "received_qty", maximum=MAX_LINE_QTY)
            remarks = _text(raw.get("remarks"), "remarks", ITEM_REMARKS_MAX)
            item_id = _int(raw["id"], "id") if raw.get("id") not in (None, "") else None
        except ServiceError as exc:
            line_errors[str(index)] = exc.message
            continue
        if style_id in seen:
            line_errors[str(index)] = f"Duplicate style (same as line {seen[style_id] + 1})"
            continue
        seen[style_id] = index
        lines.append({"index": index, "id": item_id, "style_id": style_id, "received_qty": qty, "remarks": remarks})
    if line_errors:
        raise ServiceError("Some lines are invalid", errors={"items": line_errors})

    if lines:
        styles = {
            s.id: s for s in session.scalars(
                select(GarmentStyle).where(GarmentStyle.id.in_([l["style_id"] for l in lines]))
            )
        }
        for line in lines:
            style = styles.get(line["style_id"])
            if style is None or style.customer_id != customer_id:
                line_errors[str(line["index"])] = "Style not found for this customer"
            elif not style.is_active:
                line_errors[str(line["index"])] = f"Style '{style.style_code}' is inactive"
        if line_errors:
            raise ServiceError("Some lines are invalid", errors={"items": line_errors})
    return lines


PAPER_GRN_MAX = 50
_PAPER_ALLOWED = re.compile(r"^[A-Z0-9 ./#_-]+$")
_HAS_ALNUM = re.compile(r"[A-Z0-9]")


def normalize_paper_grn_number(raw: Any) -> str:
    """Validate a physical GRN book number and return its canonical form.

    Trimmed, inner whitespace collapsed to one space, upper case (so
    '000123a' and '000123A' are the same reference). Leading zeros and
    punctuation are kept exactly. Allowed: letters, digits, space and
    . / # _ - ; at least one letter or digit; at most 50 characters.
    """
    if raw is None or not isinstance(raw, (str, int)) or isinstance(raw, bool):
        raise ServiceError("Paper GRN number is required", errors={"paper_grn_number": "Required"})
    value = " ".join(str(raw).split()).upper()
    if not value:
        raise ServiceError("Paper GRN number is required", errors={"paper_grn_number": "Required"})
    if len(value) > PAPER_GRN_MAX:
        raise ServiceError(f"Paper GRN number must be at most {PAPER_GRN_MAX} characters",
                           errors={"paper_grn_number": f"Max {PAPER_GRN_MAX} characters"})
    if not _PAPER_ALLOWED.match(value) or not _HAS_ALNUM.search(value):
        raise ServiceError(
            "Paper GRN number may contain only letters, digits, spaces and . / # _ -",
            errors={"paper_grn_number": "Invalid characters"},
        )
    return value


def _paper_owner(session: Session, paper: str, exclude_id: Optional[int] = None) -> Optional[Grn]:
    stmt = select(Grn).where(Grn.paper_grn_number == paper)
    if exclude_id is not None:
        stmt = stmt.where(Grn.id != exclude_id)
    return session.scalar(stmt)


def _duplicate_paper(paper: str, owner: Optional[Grn]) -> ServiceError:
    detail = f" by {owner.grn_number} ({owner.status.value.lower()})" if owner is not None else ""
    return conflict(
        f"Paper GRN number {paper} is already used{detail}. Paper GRN numbers cannot be reused, "
        "even from cancelled GRNs.",
        "DUPLICATE_PAPER_GRN",
        errors={"paper_grn_number": "Already used"},
    )


def _header(data: Dict[str, Any]) -> Dict[str, Any]:
    values = {"received_date": _received_date(data.get("received_date"))}
    for field, limit in _HEADER_LIMITS.items():
        values[field] = _text(data.get(field), field, limit)
    return values


def _locked_grn(session: Session, grn_id: int) -> Grn:
    grn = session.scalar(
        select(Grn).where(Grn.id == grn_id).with_for_update().execution_options(populate_existing=True)
    )
    if grn is None:
        raise not_found("GRN")
    return grn


def _check_version(grn: Grn, data: Dict[str, Any]) -> None:
    if "version" not in data:
        raise ServiceError("version is required", errors={"version": "Required"})
    version = _int(data.get("version"), "version")
    if version != grn.row_version:
        raise conflict(
            "This GRN was changed by someone else. Reload it and try again.", "STALE_VERSION",
            errors={"current_version": grn.row_version},
        )


def _require_draft(grn: Grn) -> None:
    if grn.status == GrnStatusEnum.CONFIRMED:
        raise conflict("This GRN is already confirmed and can no longer be changed", "GRN_ALREADY_CONFIRMED")
    if grn.status != GrnStatusEnum.DRAFT:
        raise conflict(f"This GRN is {grn.status.value.lower()} and can no longer be changed", "GRN_NOT_DRAFT")


# ---------------------------------------------------------------------------
# Serialisation
# ---------------------------------------------------------------------------

def _user_brief(session: Session, user_id: Optional[int]) -> Optional[Dict[str, Any]]:
    if user_id is None:
        return None
    user = session.get(User, user_id)
    if user is None:
        return {"id": user_id, "username": None, "full_name": None}
    return {"id": user.id, "username": user.username, "full_name": user.full_name}


def _iso(value) -> Optional[str]:
    return value.isoformat() if value else None


def grn_summary(grn: Grn, item_count: int, total_qty: int) -> Dict[str, Any]:
    return {
        "id": grn.id,
        "grn_number": grn.grn_number,
        "paper_grn_number": grn.paper_grn_number,
        "customer_id": grn.customer_id,
        "customer_code": grn.customer.code,
        "customer_name": grn.customer.company_name,
        "received_date": _iso(grn.received_date),
        "customer_reference": grn.customer_reference,
        "vehicle_number": grn.vehicle_number,
        "status": grn.status.value,
        "version": grn.row_version,
        "item_count": item_count,
        "total_qty": total_qty,
        "created_at": _iso(grn.created_at),
        "confirmed_at": _iso(grn.confirmed_at),
        "cancelled_at": _iso(grn.cancelled_at),
    }


def grn_detail(session: Session, grn: Grn) -> Dict[str, Any]:
    items = [item.to_dict() for item in grn.items]
    data = grn_summary(grn, len(items), sum(i["received_qty"] for i in items))
    data.update({
        "remarks": grn.remarks,
        "cancel_reason": grn.cancel_reason,
        "created_by": _user_brief(session, grn.created_by_id),
        "confirmed_by": _user_brief(session, grn.confirmed_by_id),
        "cancelled_by": _user_brief(session, grn.cancelled_by_id),
        "customer_is_active": bool(grn.customer.is_active),
        "updated_at": _iso(grn.updated_at),
        "items": items,
    })
    return data


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------

class GrnService:
    @staticmethod
    def list_grns(session: Session, args: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        totals = (
            select(GrnItem.grn_id.label("grn_id"), func.count(GrnItem.id).label("n"),
                   func.coalesce(func.sum(GrnItem.received_qty), 0).label("qty"))
            .group_by(GrnItem.grn_id).subquery()
        )
        stmt = (
            select(Grn, func.coalesce(totals.c.n, 0), func.coalesce(totals.c.qty, 0))
            .join(Customer, Customer.id == Grn.customer_id)
            .outerjoin(totals, totals.c.grn_id == Grn.id)
        )
        if args.get("customer_id"):
            stmt = stmt.where(Grn.customer_id == _int(args["customer_id"], "customer_id"))
        if args.get("status"):
            try:
                stmt = stmt.where(Grn.status == GrnStatusEnum(str(args["status"]).upper()))
            except ValueError:
                raise ServiceError("status must be DRAFT, CONFIRMED or CANCELLED")
        for name, op in (("date_from", "ge"), ("date_to", "le")):
            if args.get(name):
                try:
                    value = date.fromisoformat(str(args[name])[:10])
                except ValueError:
                    raise ServiceError(f"{name} must be YYYY-MM-DD")
                stmt = stmt.where(Grn.received_date >= value if op == "ge" else Grn.received_date <= value)
        q = (args.get("q") or "").strip()
        if q:
            if len(q) > 100:
                raise ServiceError("Search text is too long")
            like = f"%{q.upper().replace('%', '').replace('_', '')}%"
            stmt = stmt.where(or_(
                func.upper(Grn.grn_number).like(like),
                func.upper(Grn.paper_grn_number).like(like),
                func.upper(Grn.customer_reference).like(like),
                func.upper(Grn.vehicle_number).like(like),
                func.upper(Customer.company_name).like(like),
            ))
        total = session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
        page, size = _paging(args)
        rows = session.execute(
            stmt.order_by(Grn.received_date.desc(), Grn.id.desc()).offset((page - 1) * size).limit(size)
        ).all()
        return [grn_summary(g, int(n), int(qty)) for g, n, qty in rows], {
            "total": total, "page": page, "page_size": size,
        }

    @staticmethod
    def get_grn(session: Session, grn_id: int) -> Dict[str, Any]:
        grn = session.get(Grn, grn_id)
        if not grn:
            raise not_found("GRN")
        return grn_detail(session, grn)

    @staticmethod
    def create_draft(session: Session, data: Dict[str, Any], user_id: int) -> Dict[str, Any]:
        if not isinstance(data, dict):
            raise ServiceError("Invalid request body")
        customer = _active_customer(session, data.get("customer_id"))
        paper = normalize_paper_grn_number(data.get("paper_grn_number"))
        header = _header(data)
        lines = _parse_items(session, data.get("items"), customer.id)
        if any(l["id"] for l in lines):
            raise ServiceError("New GRN lines must not have an id")
        existing_owner = _paper_owner(session, paper)
        if existing_owner is not None:
            raise _duplicate_paper(paper, existing_owner)
        try:
            grn = Grn(
                grn_number=next_grn_number(session),
                paper_grn_number=paper,
                customer_id=customer.id,
                status=GrnStatusEnum.DRAFT,
                row_version=1,
                created_by_id=user_id,
                **header,
            )
            session.add(grn)
            session.flush()
            for line in lines:
                session.add(GrnItem(grn_id=grn.id, customer_id=customer.id, style_id=line["style_id"],
                                    received_qty=line["received_qty"], remarks=line["remarks"]))
            session.commit()
        except IntegrityError:
            session.rollback()
            # A concurrent request took the same paper number first.
            owner = _paper_owner(session, paper)
            if owner is not None:
                raise _duplicate_paper(paper, owner)
            raise
        except Exception:
            session.rollback()
            raise
        session.refresh(grn)
        return grn_detail(session, grn)

    @staticmethod
    def update_draft(session: Session, grn_id: int, data: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(data, dict):
            raise ServiceError("Invalid request body")
        new_paper: Optional[str] = None
        try:
            grn = _locked_grn(session, grn_id)
            _require_draft(grn)
            _check_version(grn, data)
            customer = _active_customer(session, data.get("customer_id", grn.customer_id))
            header = _header(data)
            # Paper number: changed only when sent (older clients may omit it).
            if "paper_grn_number" in data:
                paper = normalize_paper_grn_number(data["paper_grn_number"])
                if paper != grn.paper_grn_number:
                    owner = _paper_owner(session, paper, exclude_id=grn.id)
                    if owner is not None:
                        raise _duplicate_paper(paper, owner)
                    header["paper_grn_number"] = new_paper = paper
            lines = _parse_items(session, data.get("items", []), customer.id)

            existing = {item.id: item for item in grn.items}
            customer_changed = customer.id != grn.customer_id
            if customer_changed:
                # Lines belong to the old customer's styles: replace them all.
                for item in existing.values():
                    session.delete(item)
                session.flush()
                existing = {}
                for line in lines:
                    line["id"] = None
                grn.customer_id = customer.id
            else:
                unknown = [l["id"] for l in lines if l["id"] is not None and l["id"] not in existing]
                if unknown:
                    raise ServiceError("Some lines do not belong to this GRN", errors={"items": unknown})

            keep: Dict[int, Dict[str, Any]] = {}
            for line in lines:
                item = existing.get(line["id"]) if line["id"] else None
                if item is not None and item.style_id == line["style_id"]:
                    keep[item.id] = line
                else:
                    line["id"] = None  # changed style = new line
            for item_id, item in existing.items():
                if item_id not in keep:
                    session.delete(item)
            session.flush()
            for line in lines:
                if line["id"] is None:
                    session.add(GrnItem(grn_id=grn.id, customer_id=customer.id, style_id=line["style_id"],
                                        received_qty=line["received_qty"], remarks=line["remarks"]))
                else:
                    item = existing[line["id"]]
                    item.received_qty = line["received_qty"]
                    item.remarks = line["remarks"]
            for field, value in header.items():
                setattr(grn, field, value)
            grn.row_version += 1
            session.commit()
        except IntegrityError:
            session.rollback()
            owner = _paper_owner(session, new_paper, exclude_id=grn_id) if new_paper else None
            if owner is not None:  # taken concurrently
                raise _duplicate_paper(new_paper, owner)
            raise
        except Exception:
            session.rollback()
            raise
        session.expire_all()
        return grn_detail(session, session.get(Grn, grn_id))

    @staticmethod
    def confirm(session: Session, grn_id: int, data: Dict[str, Any], user_id: int) -> Dict[str, Any]:
        data = data if isinstance(data, dict) else {}
        try:
            grn = _locked_grn(session, grn_id)
            _require_draft(grn)
            _check_version(grn, data)
            if not grn.paper_grn_number:
                raise ServiceError(
                    "Enter the paper GRN number before confirming",
                    code="PAPER_GRN_REQUIRED", errors={"paper_grn_number": "Required"},
                )
            if not grn.customer.is_active:
                raise conflict("Customer is inactive; this GRN cannot be confirmed", "CUSTOMER_INACTIVE")
            items = list(grn.items)
            if not items:
                raise ServiceError("Add at least one line before confirming", code="GRN_EMPTY")
            styles = session.scalars(
                select(GarmentStyle).where(GarmentStyle.id.in_([i.style_id for i in items]))
                .with_for_update(read=True)
            ).all()
            inactive = sorted(s.style_code for s in styles if not s.is_active)
            if inactive:
                raise conflict(
                    "These styles are inactive: " + ", ".join(inactive) + ". Reactivate them or remove the lines.",
                    "STYLE_INACTIVE", errors={"styles": inactive},
                )
            grn.status = GrnStatusEnum.CONFIRMED
            grn.confirmed_by_id = user_id
            grn.confirmed_at = _utcnow()
            grn.row_version += 1
            session.commit()
        except Exception:
            session.rollback()
            raise
        session.expire_all()
        return grn_detail(session, session.get(Grn, grn_id))

    @staticmethod
    def cancel(session: Session, grn_id: int, data: Dict[str, Any], user_id: int) -> Dict[str, Any]:
        data = data if isinstance(data, dict) else {}
        try:
            grn = _locked_grn(session, grn_id)
            _require_draft(grn)
            _check_version(grn, data)
            grn.cancel_reason = _text(data.get("reason"), "reason", CANCEL_REASON_MAX)
            grn.status = GrnStatusEnum.CANCELLED
            grn.cancelled_by_id = user_id
            grn.cancelled_at = _utcnow()
            grn.row_version += 1
            session.commit()
        except Exception:
            session.rollback()
            raise
        session.expire_all()
        return grn_detail(session, session.get(Grn, grn_id))
