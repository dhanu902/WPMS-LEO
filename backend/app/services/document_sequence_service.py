"""
Yearly document numbers from the shared ``document_sequences`` table.

Used by GRNs (``GRN-YYYY-NNNNNN``, sequence GRN) and Production Lots
(``LOT-YYYY-NNNNNN``, sequence LOT). One row per (sequence_name, period),
period = entry year; values 1..999,999 per year.

Concurrency (unchanged from the original GRN implementation, now shared):
  * The year's counter row is locked FOR UPDATE inside the caller's
    transaction, so concurrent callers queue for it and each gets the next
    value. The caller commits (or rolls back) together with its document:
    numbers are unique; a rolled-back transaction leaves no committed
    number, so its value may be handed out again (gapless numbering is not
    required, duplicates are impossible).
  * The counter row is created on first use. On MySQL/MariaDB this happens
    in a separate, immediately committed transaction: creating it inside
    the caller's transaction makes concurrent first-of-year requests
    deadlock (each holds a shared lock from its duplicate-key check and then
    wants the exclusive lock). The existence check is a plain read, which
    takes no InnoDB gap lock; if it is stale (REPEATABLE READ snapshot), the
    insert just hits the duplicate key and is ignored, and the FOR UPDATE
    read that follows always sees the current row.
  * Lock order: callers take their own document locks first (e.g. a GRN
    item) and the sequence row last, so the order is the same everywhere.
"""
from __future__ import annotations

from datetime import date
from typing import Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models.grn import DocumentSequence
from .errors import ServiceError

MAX_VALUE = 999_999


def format_number(prefix: str, year: int, value: int) -> str:
    return f"{prefix}-{year:04d}-{value:06d}"


def next_value(session: Session, sequence_name: str, today: Optional[date] = None,
               label: str = "document") -> Tuple[int, int]:
    """Reserve the next value of *sequence_name* for the entry year.

    Returns (year, value). The caller's transaction owns the reservation.
    """
    year = (today or date.today()).year
    period = f"{year:04d}"
    exists = session.scalar(select(func.count()).select_from(DocumentSequence).where(
        DocumentSequence.sequence_name == sequence_name, DocumentSequence.period == period))
    if not exists:
        create_sequence_row(session, sequence_name, period)
    seq = session.scalar(
        select(DocumentSequence)
        .where(DocumentSequence.sequence_name == sequence_name, DocumentSequence.period == period)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    value = seq.next_value
    if value > MAX_VALUE:
        raise ServiceError(f"The {label} number range for {year} is exhausted",
                           status_code=409, code="SEQUENCE_EXHAUSTED")
    seq.next_value = value + 1
    session.flush()  # sessions do not autoflush; write the new counter now
    return year, value


def next_number(session: Session, sequence_name: str, prefix: str, today: Optional[date] = None,
                label: str = "document") -> str:
    year, value = next_value(session, sequence_name, today, label)
    return format_number(prefix, year, value)


# SQLAlchemy names the dialect "mysql" for mysql+pymysql:// URLs (also when the
# server is MariaDB) and "mariadb" for mariadb+pymysql:// URLs. Both are InnoDB
# servers and need the separate-transaction initialisation below.
MYSQL_FAMILY = ("mysql", "mariadb")


def create_sequence_row(session: Session, name: str, period: str) -> None:
    bind = session.get_bind()
    if bind.dialect.name in MYSQL_FAMILY:
        with bind.engine.connect() as conn:  # own short transaction
            try:
                conn.execute(DocumentSequence.__table__.insert().values(
                    sequence_name=name, period=period, next_value=1))
                conn.commit()
            except IntegrityError:
                conn.rollback()  # created concurrently: fine
        return
    # SQLite (tests) shares one connection per thread: use a savepoint.
    try:
        with session.begin_nested():
            session.add(DocumentSequence(sequence_name=name, period=period, next_value=1))
    except IntegrityError:
        pass
