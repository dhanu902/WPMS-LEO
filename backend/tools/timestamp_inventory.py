"""Read-only historical timestamp inventory and conversion preview (Step 9.3.1D.3).

Before Step 9.3.1C, created_at / updated_at / audit timestamps were written by
MySQL's NOW() in the server's local time zone, while GRN confirmed_at /
cancelled_at and lot cancelled_at were written by Python as UTC. This tool
measures, and never assumes, which basis each stored value uses, and previews
what a later conversion (migration 0007, separately approved) would do.

STRICTLY READ-ONLY
  * one connection, inside START TRANSACTION READ ONLY, rolled back at the end;
  * every statement is checked before it is sent: only SELECT / SHOW / WITH
    and the read-only transaction statements are allowed;
  * the connection's session time zone is NOT changed (NOW() must show the
    server's own zone);
  * nothing is created, altered or written, not even a log table.

Usage (from the backend folder, with the application's virtual environment):

    python -m tools.timestamp_inventory --env development \\
        --output ~/Desktop/wpms_timestamp_inventory.json

The database is the application's configured database (--env, default
FLASK_ENV or "development"), or the URL in the environment variable named by
--database-url-env. The report never contains passwords or connection details.

Classifications of each server-written value
  paired_local        its own row has a paired local/UTC event showing the
                      verified offset (independently verified)
  covered             inside the window spanned by verified paired events
                      (verified by surrounding evidence)
  assumed_local       outside the evidence window but inside a historical
                      interval stated with --assumption-start/-end/-offset.
                      Eligible ONLY under that documented assumption; never
                      reported as verified. Requires explicit owner approval.
  already_utc         its own pair shows ~0 offset; never converted
  unresolved:*        unknown or conflicting basis; blocks conversion

Verdicts
  NOTHING_TO_CONVERT        no server-written timestamps hold data
  ALREADY_CONVERTED         the tracking table records a completed run
                            (migration 0007 must still verify its checksums)
  READY_FOR_REVIEW          every candidate is verified (paired or covered)
  READY_FOR_OWNER_APPROVAL  every candidate is verified or assumption-based;
                            the stated assumption needs the owner's approval
  NO_LOCAL_EVIDENCE         candidates exist but no pair shows a local offset
                            (this does NOT mean the data is UTC)
  BLOCKED                   schema/policy problems, inconsistent offsets or
                            unresolved values
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

TOOL_VERSION = "2.0"
POLICY_VERSION = "wpms-timestamp-policy-v1"
DATASET_FORMAT = "wpms-timestamp-dataset-v1"
TRACKING_TABLE = "wpms_timestamp_conversion"     # created only by the future migration 0007
DEFAULT_TOLERANCE = 2                             # seconds (MySQL rounds Python microseconds)
AUDIT_INSERT_TOLERANCE = 120                      # seconds between entity created_at and its audit INSERT

# ---------------------------------------------------------------------------
# Provenance (explicit allowlists, shared with the migration 0007 design)
# ---------------------------------------------------------------------------

# Written by MySQL NOW()/CURRENT_TIMESTAMP before 9.3.1C -> server-local candidates.
SERVER_LOCAL_COLUMNS: Dict[str, Tuple[str, ...]] = {
    "audit_logs": ("timestamp",),
    "batch_chemical_dispensations": ("dispensed_at",),
    "chemical_items": ("created_at", "updated_at"),
    "chemical_lots": ("created_at", "updated_at"),
    "customer_payment_allocations": ("allocated_at",),
    "customer_payments": ("created_at", "updated_at"),
    "customer_process_rates": ("created_at", "updated_at"),
    "customers": ("created_at", "updated_at"),
    "delivery_notes": ("created_at", "updated_at"),
    "garment_styles": ("created_at", "updated_at"),
    "grn_items": ("created_at", "updated_at"),
    "grns": ("created_at", "updated_at"),
    "period_inventory_snapshots": ("snapshot_timestamp",),
    "production_batches": ("created_at", "updated_at"),
    "production_lots": ("created_at", "updated_at"),
    "purchase_orders": ("created_at", "updated_at"),
    "quality_inspections": ("created_at", "updated_at"),
    "sales_invoices": ("created_at", "updated_at"),
    "stock_movements": ("created_at",),
    "users": ("created_at", "updated_at"),
    "vendor_invoices": ("created_at", "updated_at"),
    "vendors": ("created_at", "updated_at"),
}
# Written by Python as UTC -> never converted.
PYTHON_UTC_COLUMNS: Dict[str, Tuple[str, ...]] = {
    "grns": ("confirmed_at", "cancelled_at"),
    "production_lots": ("cancelled_at",),
}
# Defined by preliminary models but never written by the application yet.
UNWRITTEN_COLUMNS: Dict[str, Tuple[str, ...]] = {
    "batch_processes": ("started_at", "ended_at"),
    "delivery_notes": ("delivery_date",),
    "fiscal_periods": ("closed_at",),
    "production_batches": ("started_at", "completed_at"),
}
# Paired events: (table, local column, UTC column, row condition) written in one flush.
PAIRS = (
    ("production_lots", "updated_at", "cancelled_at", "status = 'CANCELLED'"),
    ("grns", "updated_at", "confirmed_at", "status = 'CONFIRMED'"),
    ("grns", "updated_at", "cancelled_at", "status = 'CANCELLED'"),
)
AUDITED_ENTITY_TABLES = {"customers", "garment_styles", "grns", "grn_items", "production_lots", "users",
                         "vendors", "chemical_items", "chemical_lots", "customer_process_rates"}
PRESERVED = ["Python-generated UTC columns (grns.confirmed_at, grns.cancelled_at, production_lots.cancelled_at)",
             "DATE columns (business dates)", "document numbers and document_sequences.period",
             "audit_logs.old_state / new_state JSON", "all non-timestamp business data"]

VERIFIED_CLASSES = ("paired_local", "covered")
ASSUMED_CLASSES = ("assumed_local",)
CONVERTIBLE_CLASSES = VERIFIED_CLASSES + ASSUMED_CLASSES

_ALLOWED_SQL = re.compile(r"^\s*(SELECT|SHOW|WITH|SET\s+SESSION\s+TRANSACTION\s+READ\s+ONLY|"
                          r"START\s+TRANSACTION\s+READ\s+ONLY|ROLLBACK)\b", re.IGNORECASE)


class ReadOnlyViolation(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Pure analysis (unit-tested without a database)
# ---------------------------------------------------------------------------

def nearest_quarter_hour(seconds: float) -> int:
    return int(round(seconds / 900.0)) * 900


def classify_pair(diff_seconds: float, tolerance: int = DEFAULT_TOLERANCE) -> Tuple[str, Optional[int]]:
    """'utc' (≈0), 'offset' (≈ a whole quarter-hour, returned) or 'inconsistent'."""
    offset = nearest_quarter_hour(diff_seconds)
    if abs(diff_seconds - offset) > tolerance or abs(offset) > 14 * 3600:
        return "inconsistent", None
    return ("utc", 0) if offset == 0 else ("offset", offset)


def format_offset(seconds: Optional[int]) -> str:
    if seconds is None:
        return "unknown"
    sign = "+" if seconds >= 0 else "-"
    s = abs(seconds)
    return f"{sign}{s // 3600:02d}:{(s % 3600) // 60:02d}"


def parse_offset(text: str) -> int:
    """'+05:30' / '-0500' -> seconds. Raises ValueError for anything else."""
    m = re.fullmatch(r"([+-])(\d{2}):?(\d{2})", (text or "").strip())
    if not m:
        raise ValueError(f"offset must look like +05:30 (got {text!r})")
    hours, minutes = int(m.group(2)), int(m.group(3))
    if minutes not in (0, 15, 30, 45) or hours > 14:
        raise ValueError(f"offset out of range: {text!r}")
    seconds = hours * 3600 + minutes * 60
    return seconds if m.group(1) == "+" else -seconds


@dataclass(frozen=True)
class Assumption:
    """A reviewer-stated historical interval [start, end] (stored local values) and its offset.

    Both boundaries are mandatory and are never widened by the tool.
    """
    start: datetime
    end: datetime
    offset: int

    def as_dict(self) -> Dict[str, Any]:
        return {"start": canon(self.start), "end": canon(self.end), "offset": format_offset(self.offset)}


@dataclass
class PairSummary:
    total: int = 0
    by_class: Counter = field(default_factory=Counter)
    offsets: Counter = field(default_factory=Counter)
    inconsistent: List[Dict[str, Any]] = field(default_factory=list)
    local_window: Optional[Tuple[datetime, datetime]] = None
    utc_window: Optional[Tuple[datetime, datetime]] = None
    utc_locals: List[datetime] = field(default_factory=list)

    @property
    def verified_offset(self) -> Optional[int]:
        """A single non-zero offset shared by all local pairs, else None."""
        if len(self.offsets) == 1 and not self.inconsistent:
            return next(iter(self.offsets))
        return None


def summarise_pairs(pairs: Iterable[Dict[str, Any]], tolerance: int = DEFAULT_TOLERANCE) -> PairSummary:
    """*pairs*: dicts with 'local' and 'utc' naive datetimes (+ identifying keys)."""
    summary = PairSummary()
    local_times: List[datetime] = []
    for p in pairs:
        summary.total += 1
        diff = (p["local"] - p["utc"]).total_seconds()
        kind, offset = classify_pair(diff, tolerance)
        p["diff_seconds"] = int(diff)
        p["class"] = kind
        summary.by_class[kind] += 1
        if kind == "offset":
            summary.offsets[offset] += 1
            local_times.append(p["local"])
        elif kind == "utc":
            summary.utc_locals.append(p["local"])
        else:
            summary.inconsistent.append(p)
    if local_times:
        summary.local_window = (min(local_times), max(local_times))
    if summary.utc_locals:
        summary.utc_window = (min(summary.utc_locals), max(summary.utc_locals))
    return summary


def assumption_problems(assumption: Optional[Assumption], summary: PairSummary,
                        server_now_local: datetime) -> List[str]:
    """Reasons a stated assumption cannot be used (each one blocks)."""
    if assumption is None:
        return []
    problems = []
    if assumption.start >= assumption.end:
        problems.append("assumption interval start must be earlier than its end")
    if assumption.end > server_now_local:
        problems.append("assumption interval end is later than the server's current time; "
                        "future writes cannot be pre-approved")
    if summary.verified_offset is None:
        problems.append("no single verified offset exists to support the assumption")
    elif assumption.offset != summary.verified_offset:
        problems.append(f"assumption offset {format_offset(assumption.offset)} differs from the verified "
                        f"offset {format_offset(summary.verified_offset)}")
    inside_utc = [t for t in summary.utc_locals if assumption.start <= t <= assumption.end]
    if inside_utc:
        problems.append(f"assumption interval contains {len(inside_utc)} already-UTC paired event(s); "
                        "the interval contradicts the evidence")
    return problems


def classify_row(value: datetime, summary: PairSummary, server_now_local: datetime, paired_utc: bool,
                 paired_local: bool, tolerance: int = DEFAULT_TOLERANCE,
                 assumption: Optional[Assumption] = None, assumption_usable: bool = False,
                 audit_conflict: bool = False) -> str:
    """Classification of one server-written value (see module docstring).

    Once any already-UTC pair exists, values at or after (end of the local
    window - offset) could belong to either era and are never classified
    automatically, not even under an assumption.
    """
    if value > server_now_local + timedelta(seconds=tolerance):
        return "unresolved:future_value"
    if paired_utc:
        return "already_utc"
    if summary.verified_offset is None:
        return "unresolved:no_verified_offset"
    if audit_conflict:
        return "unresolved:conflicts_with_audit_insert"
    if paired_local:
        return "paired_local"
    start, end = summary.local_window
    if summary.utc_window and value >= end - timedelta(seconds=abs(summary.verified_offset)):
        return "unresolved:after_utc_evidence"
    if start - timedelta(seconds=tolerance) <= value <= end + timedelta(seconds=tolerance):
        return "covered"
    if assumption is not None and assumption_usable and assumption.start <= value <= assumption.end:
        return "assumed_local"
    if assumption is not None:
        return "unresolved:outside_assumption_interval"
    return "unresolved:outside_evidence_window"


def decide(problems: Sequence[str], summary: PairSummary, row_status: Counter, candidate_rows: int,
           tracking_completed: bool) -> str:
    if tracking_completed:
        return "ALREADY_CONVERTED"
    if problems:
        return "BLOCKED"
    if candidate_rows == 0:
        return "NOTHING_TO_CONVERT"
    if summary.inconsistent or len(summary.offsets) > 1:
        return "BLOCKED"
    if not summary.offsets:
        return "NO_LOCAL_EVIDENCE"
    if any(k.startswith("unresolved") for k in row_status):
        return "BLOCKED"
    if any(row_status.get(k) for k in ASSUMED_CLASSES):
        return "READY_FOR_OWNER_APPROVAL"
    return "READY_FOR_REVIEW"


# ---------------------------------------------------------------------------
# Deterministic fingerprints
# ---------------------------------------------------------------------------

def canon(value: Any) -> Any:
    """Canonical text for values that enter a fingerprint."""
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    return value


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)


def sha256_of(obj: Any) -> str:
    return hashlib.sha256(canonical_json(obj).encode("ascii")).hexdigest()


def dataset_fingerprint(schema: Dict[str, Any], candidates: Sequence[Dict[str, Any]],
                        pairs: Sequence[Dict[str, Any]], tracking: Dict[str, Any]) -> str:
    """SHA-256 over every conversion-relevant stored fact (independent of runtime and display limits).

    candidates: dicts with table, column, id, value (all of them).
    pairs: dicts with source, table, id, local, utc (all of them).
    """
    schema_part = {t: {"engine": info.get("engine"),
                       "columns": {c: {k: e.get(k) for k in ("data_type", "column_type", "precision", "nullable",
                                                             "default", "extra", "provenance")}
                                   for c, e in info["columns"].items()}}
                   for t, info in schema.items()}
    return sha256_of({
        "format": DATASET_FORMAT,
        "schema": schema_part,
        "candidates": sorted([c["table"], c["column"], c["id"], canon(c["value"])] for c in candidates),
        "pairs": sorted([p["source"], p["table"], p["id"], canon(p["local"]), canon(p["utc"])] for p in pairs),
        # Rows are the conversion state. An empty table (left by DDL of an interrupted run, which
        # cannot be rolled back) records no conversion and does not change the fingerprint.
        "tracking": sorted(canonical_json(r) for r in tracking["rows"]),
    })


def policy_fingerprint(dataset_fp: str, policy: Dict[str, Any], decisions: Sequence[Dict[str, Any]],
                       problems: Sequence[str], verdict: str) -> str:
    """SHA-256 binding the dataset to the conversion policy, assumption and every per-value decision."""
    return sha256_of({
        "policy_version": POLICY_VERSION,
        "dataset_fingerprint": dataset_fp,
        "policy": policy,
        "decisions": sorted([d["table"], d["column"], d["id"], d["classification"], d.get("after")]
                            for d in decisions),
        "problems": sorted(problems),
        "verdict": verdict,
    })


# ---------------------------------------------------------------------------
# Database access (read-only)
# ---------------------------------------------------------------------------

def _guard_statements(engine) -> None:
    from sqlalchemy import event

    @event.listens_for(engine, "before_cursor_execute")
    def _only_reads(conn, cursor, statement, parameters, context, executemany):
        if not _ALLOWED_SQL.match(statement):
            raise ReadOnlyViolation(f"refused non-read statement: {statement.strip()[:80]}")


def open_read_only(url):
    """Engine + connection inside a READ ONLY transaction (session time zone untouched)."""
    from sqlalchemy import create_engine
    from sqlalchemy.pool import NullPool

    engine = create_engine(url, poolclass=NullPool, hide_parameters=True)
    if engine.dialect.name not in ("mysql", "mariadb"):
        raise SystemExit(f"Only MySQL/MariaDB databases are supported (got {engine.dialect.name}).")
    _guard_statements(engine)
    conn = engine.connect()
    conn.exec_driver_sql("ROLLBACK")
    conn.exec_driver_sql("SET SESSION TRANSACTION READ ONLY")
    conn.exec_driver_sql("START TRANSACTION READ ONLY")
    return engine, conn


def _rows(conn, sql: str, **params):
    from sqlalchemy import text
    return conn.execute(text(sql), params).mappings().all()


def _parse_snapshot_time(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _range(values: List[datetime]) -> Optional[List[str]]:
    return [canon(min(values)), canon(max(values))] if values else None


def collect(conn, tolerance: int = DEFAULT_TOLERANCE, max_rows: int = 5000,
            assumption: Optional[Assumption] = None) -> Dict[str, Any]:
    server = _rows(conn, "SELECT VERSION() AS version, DATABASE() AS db, @@GLOBAL.time_zone AS global_tz, "
                         "@@SESSION.time_zone AS session_tz, @@system_time_zone AS system_tz, NOW() AS now_local, "
                         "UTC_TIMESTAMP() AS now_utc, TIMESTAMPDIFF(SECOND, UTC_TIMESTAMP(), NOW()) AS offset_s")[0]
    report: Dict[str, Any] = {
        "tool": {"name": "timestamp_inventory", "version": TOOL_VERSION, "read_only": True},
        "generated_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "server": {
            "version": server["version"], "database": server["db"], "global_time_zone": server["global_tz"],
            "session_time_zone": server["session_tz"], "system_time_zone": server["system_tz"],
            "now_local": str(server["now_local"]), "now_utc": str(server["now_utc"]),
            "current_offset": format_offset(int(server["offset_s"])),
            "note": "The current offset describes the server today; it is NOT assumed for historical rows.",
        },
        "tolerance_seconds": tolerance,
        "historical_assumption": (dict(assumption.as_dict(), status="STATED_NOT_APPROVED",
                                       note="Stated for this preview only. It is not owner approval and the "
                                            "values it covers are not independently verified.")
                                  if assumption else None),
    }
    server_now_local = server["now_local"]

    # -- schema --------------------------------------------------------------
    tables = {r["TABLE_NAME"]: r for r in _rows(conn,
              "SELECT TABLE_NAME, ENGINE, TABLE_TYPE FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE()")}
    columns = _rows(conn, "SELECT TABLE_NAME, COLUMN_NAME, DATA_TYPE, COLUMN_TYPE, DATETIME_PRECISION, "
                          "IS_NULLABLE, COLUMN_DEFAULT, EXTRA FROM information_schema.COLUMNS "
                          "WHERE TABLE_SCHEMA = DATABASE() AND DATA_TYPE IN ('datetime', 'timestamp') "
                          "ORDER BY TABLE_NAME, ORDINAL_POSITION")
    problems: List[str] = []
    schema: Dict[str, Any] = {}
    for c in columns:
        table, col = c["TABLE_NAME"], c["COLUMN_NAME"]
        if table == TRACKING_TABLE or table == "alembic_version":
            continue
        if col in SERVER_LOCAL_COLUMNS.get(table, ()):
            provenance = "server_now_local_before_9.3.1C"
        elif col in PYTHON_UTC_COLUMNS.get(table, ()):
            provenance = "python_utc"
        elif col in UNWRITTEN_COLUMNS.get(table, ()):
            provenance = "not_written_by_application"
        else:
            provenance = "unclassified"
        extra = (c["EXTRA"] or "").lower()
        entry = {"data_type": c["DATA_TYPE"], "column_type": c["COLUMN_TYPE"], "precision": c["DATETIME_PRECISION"],
                 "nullable": c["IS_NULLABLE"] == "YES", "default": c["COLUMN_DEFAULT"], "extra": c["EXTRA"],
                 "provenance": provenance}
        schema.setdefault(table, {"engine": tables.get(table, {}).get("ENGINE"), "columns": {}})["columns"][col] = entry
        if c["DATA_TYPE"].lower() == "timestamp":
            problems.append(f"{table}.{col} is TIMESTAMP (converted by MySQL on read/write); expected DATETIME")
        if "on update" in extra:
            problems.append(f"{table}.{col} has automatic ON UPDATE behaviour ({c['EXTRA']}); "
                            "a conversion would also change it")
    for table, info in schema.items():
        if info["engine"] and info["engine"].lower() != "innodb":
            problems.append(f"{table} uses storage engine {info['engine']} (not transactional)")

    # unclassified / unexpected columns that hold data block conversion
    for table, info in schema.items():
        for col, entry in info["columns"].items():
            if entry["provenance"] in ("unclassified", "not_written_by_application"):
                count = _rows(conn, f"SELECT COUNT(*) AS n FROM `{table}` WHERE `{col}` IS NOT NULL")[0]["n"]
                entry["non_null_rows"] = int(count)
                if count and entry["provenance"] == "unclassified":
                    problems.append(f"{table}.{col} is an unclassified timestamp column holding {count} value(s)")
                if count and entry["provenance"] == "not_written_by_application":
                    problems.append(f"{table}.{col} holds {count} value(s) but the application never writes it "
                                    "(written by an external process; basis unknown)")
    for table, cols in SERVER_LOCAL_COLUMNS.items():
        if table in schema:
            for col in cols:
                if col not in schema[table]["columns"]:
                    problems.append(f"{table}.{col} expected but missing")
    report["schema"] = schema

    # -- previous conversion -----------------------------------------------
    tracking = {"table_present": TRACKING_TABLE in tables, "rows": [], "completed": False}
    if tracking["table_present"]:
        rows = _rows(conn, f"SELECT * FROM `{TRACKING_TABLE}`")
        tracking["rows"] = [{k: str(v) for k, v in r.items()} for r in rows]
        tracking["completed"] = any(str(r.get("status", "")).upper() == "COMPLETED" for r in rows)
        if rows and not tracking["completed"]:
            problems.append(f"{TRACKING_TABLE} holds rows but no COMPLETED record (an unexpected or incomplete "
                            "conversion state); recovery review is required")
    report["previous_conversion"] = dict(tracking, note="A COMPLETED record must still be verified against its "
                                                        "stored checksums by migration 0007.")

    # -- paired events -------------------------------------------------------
    pair_rows: List[Dict[str, Any]] = []
    for table, local_col, utc_col, condition in PAIRS:
        if table not in schema:
            continue
        for r in _rows(conn, f"SELECT id, `{local_col}` AS local_value, `{utc_col}` AS utc_value FROM `{table}` "
                             f"WHERE {condition} AND `{utc_col}` IS NOT NULL AND `{local_col}` IS NOT NULL"):
            pair_rows.append({"source": f"{table}.{local_col} vs {table}.{utc_col}", "table": table,
                              "id": r["id"], "local": r["local_value"], "utc": r["utc_value"]})
    if "audit_logs" in schema:
        for r in _rows(conn, "SELECT id, entity_name, entity_id, `timestamp` AS ts, new_state FROM audit_logs "
                             "WHERE action = 'STATUS_TRANSITION' AND entity_name IN ('grns', 'production_lots')"):
            state = r["new_state"]
            if isinstance(state, (str, bytes)):
                try:
                    state = json.loads(state)
                except ValueError:
                    state = None
            if not isinstance(state, dict):
                continue
            utc_value = _parse_snapshot_time(state.get("cancelled_at") or state.get("confirmed_at"))
            if utc_value is None:
                continue
            pair_rows.append({"source": "audit_logs.timestamp vs snapshot", "table": "audit_logs", "id": r["id"],
                              "entity": f"{r['entity_name']}:{r['entity_id']}", "local": r["ts"],
                              "utc": utc_value})
    summary = summarise_pairs(pair_rows, tolerance)
    paired_local_ids = defaultdict(set)
    paired_utc_ids = defaultdict(set)
    for p in pair_rows:
        if p["class"] == "offset":
            paired_local_ids[p["table"]].add(p["id"])
        elif p["class"] == "utc":
            paired_utc_ids[p["table"]].add(p["id"])
    report["pairs"] = {
        "total": summary.total,
        "by_class": dict(summary.by_class),
        "offsets_found": {format_offset(k): v for k, v in summary.offsets.items()},
        "verified_offset": format_offset(summary.verified_offset) if summary.verified_offset is not None else None,
        "local_evidence_window": [canon(x) for x in summary.local_window] if summary.local_window else None,
        "utc_evidence_window": [canon(x) for x in summary.utc_window] if summary.utc_window else None,
        "inconsistent": [_jsonable_pair(p) for p in summary.inconsistent],
        "detail": [_jsonable_pair(p) for p in pair_rows[:max_rows]],
        "detail_truncated": len(pair_rows) > max_rows,
    }

    a_problems = assumption_problems(assumption, summary, server_now_local)
    problems.extend(a_problems)
    assumption_usable = assumption is not None and not a_problems

    # -- audit INSERT cross-check (same writer, same transaction) -------------
    audit_insert_time: Dict[Tuple[str, str], datetime] = {}
    if "audit_logs" in schema:
        for r in _rows(conn, "SELECT entity_name, entity_id, MIN(`timestamp`) AS ts FROM audit_logs "
                             "WHERE action = 'INSERT' GROUP BY entity_name, entity_id"):
            audit_insert_time[(r["entity_name"], str(r["entity_id"]))] = r["ts"]
    audit_check = Counter()

    # -- candidates (all of them) --------------------------------------------
    candidates: List[Dict[str, Any]] = []
    decisions: List[Dict[str, Any]] = []
    status_counts: Counter = Counter()
    per_column: Dict[str, Dict[str, Any]] = {}
    ranges: Dict[str, List[datetime]] = defaultdict(list)
    offset = summary.verified_offset
    for table, cols in SERVER_LOCAL_COLUMNS.items():
        if table not in schema:
            continue
        for col in cols:
            if col not in schema[table]["columns"]:
                continue
            rows = _rows(conn, f"SELECT `id` AS id, `{col}` AS value FROM `{table}` WHERE `{col}` IS NOT NULL "
                               f"ORDER BY `id`")
            stats = Counter()
            for r in rows:
                value = r["value"]
                candidates.append({"table": table, "column": col, "id": r["id"], "value": value})
                audit_conflict = False
                audit_ts = None
                if col == "created_at" and table in AUDITED_ENTITY_TABLES:
                    audit_ts = audit_insert_time.get((table, str(r["id"])))
                    if audit_ts is None:
                        audit_check["without_audit_insert"] += 1
                    elif abs((value - audit_ts).total_seconds()) > AUDIT_INSERT_TOLERANCE:
                        audit_conflict = True
                        audit_check["conflicting"] += 1
                    else:
                        audit_check["consistent"] += 1
                status = classify_row(value, summary, server_now_local,
                                      paired_utc=r["id"] in paired_utc_ids.get(table, set())
                                      and col in ("updated_at", "timestamp"),
                                      paired_local=r["id"] in paired_local_ids.get(table, set())
                                      and col in ("updated_at", "timestamp"),
                                      tolerance=tolerance, assumption=assumption,
                                      assumption_usable=assumption_usable, audit_conflict=audit_conflict)
                stats[status] += 1
                status_counts[status] += 1
                ranges[status].append(value)
                item = {"table": table, "column": col, "id": r["id"], "before": canon(value),
                        "classification": status, "basis": _basis(status), "after": None}
                if status in CONVERTIBLE_CLASSES and offset is not None:
                    item["after"] = canon(value - timedelta(seconds=offset))
                if audit_ts is not None:
                    item["audit_insert_timestamp"] = canon(audit_ts)
                decisions.append(item)
            per_column[f"{table}.{col}"] = {"non_null": len(rows), **stats}
        if "created_at" in cols and "updated_at" in cols:
            bad = _rows(conn, f"SELECT COUNT(*) AS n FROM `{table}` WHERE created_at > updated_at")[0]["n"]
            if bad:
                status_counts["unresolved:created_after_updated"] += int(bad)
                per_column.setdefault(f"{table}.created_at", {})["created_after_updated"] = int(bad)

    preserved_counts = {}
    for table, cols in PYTHON_UTC_COLUMNS.items():
        if table in schema:
            for col in cols:
                if col in schema[table]["columns"]:
                    preserved_counts[f"{table}.{col}"] = int(_rows(
                        conn, f"SELECT COUNT(*) AS n FROM `{table}` WHERE `{col}` IS NOT NULL")[0]["n"])

    verdict = decide(problems, summary, status_counts, len(candidates), tracking["completed"])
    ready = verdict in ("READY_FOR_REVIEW", "READY_FOR_OWNER_APPROVAL")
    for d in decisions:
        d["would_convert"] = ready and d["after"] is not None

    policy = {
        "convert": {"columns": {t: list(c) for t, c in sorted(SERVER_LOCAL_COLUMNS.items())},
                    "classes": list(CONVERTIBLE_CLASSES), "operation": "subtract verified offset"},
        "verified_offset": format_offset(offset) if offset is not None else None,
        "tolerance_seconds": tolerance,
        "audit_insert_tolerance_seconds": AUDIT_INSERT_TOLERANCE,
        "historical_assumption": assumption.as_dict() if assumption else None,
        "preserve": {t: list(c) for t, c in sorted(PYTHON_UTC_COLUMNS.items())},
    }
    ds_fp = dataset_fingerprint(schema, candidates, pair_rows, tracking)
    pol_fp = policy_fingerprint(ds_fp, policy, decisions, problems, verdict)

    def count(classes):
        return sum(status_counts.get(k, 0) for k in classes)

    report["consistency"] = {
        "audit_insert_vs_created_at": dict(audit_check),
        "tolerance_seconds": AUDIT_INSERT_TOLERANCE,
        "note": "The audit INSERT row is written by the same NOW() in the same transaction as the entity row. "
                "Agreement shows a consistent writer, not the offset; disagreement blocks.",
    }
    report["classification_summary"] = {
        "candidate_values": len(candidates),
        "independently_verified": {"paired_local": status_counts.get("paired_local", 0),
                                   "covered": status_counts.get("covered", 0),
                                   "total": count(VERIFIED_CLASSES)},
        "assumption_based": {"assumed_local": status_counts.get("assumed_local", 0)},
        "already_utc": status_counts.get("already_utc", 0),
        "unresolved_or_conflicting": {k: v for k, v in sorted(status_counts.items()) if k.startswith("unresolved")},
        "stored_value_ranges": {k: _range(v) for k, v in sorted(ranges.items())},
    }
    report["candidates"] = {"status_counts": dict(status_counts), "per_column": per_column}
    report["conversion_policy"] = dict(policy, preserved=PRESERVED)
    report["conversion_preview"] = {
        "complete": True,
        "rows": decisions,
        "values_eligible": sum(1 for d in decisions if d["after"] is not None),
        "values_that_would_convert": sum(1 for d in decisions if d["would_convert"]),
        "preserved_python_utc_values": preserved_counts,
        "note": "Read-only preview. Nothing has been converted. 'would_convert' is true only when the verdict "
                "is READY_*; assumption-based rows additionally require the owner's explicit approval.",
    }
    report["schema_problems"] = problems
    report["verdict"] = verdict
    report["fingerprints"] = {
        "dataset_sha256": ds_fp,
        "approval_policy_sha256": pol_fp,
        "covers": "all candidate values, pairs, schema metadata and tracking state; independent of --max-rows "
                  "and of report-generation time",
    }
    return report


def _basis(status: str) -> str:
    if status in VERIFIED_CLASSES:
        return "independently_verified"
    if status in ASSUMED_CLASSES:
        return "documented_assumption_only"
    if status == "already_utc":
        return "already_utc"
    return "unresolved"


def _jsonable_pair(p: Dict[str, Any]) -> Dict[str, Any]:
    return {k: (canon(v) if isinstance(v, datetime) else v) for k, v in p.items()}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _database_url(args):
    if args.database_url_env:
        value = os.getenv(args.database_url_env)
        if not value:
            raise SystemExit(f"Environment variable {args.database_url_env} is not set.")
        return value
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from app.config import get_database_url
    return get_database_url(args.env)


def _assumption_from_args(args, parser) -> Optional[Assumption]:
    given = [args.assumption_start, args.assumption_end, args.assumption_offset]
    if not any(v is not None for v in given):
        return None
    if not all(v is not None for v in given):
        parser.error("--assumption-start, --assumption-end and --assumption-offset must be given together")
    try:
        return Assumption(start=args.assumption_start, end=args.assumption_end,
                          offset=parse_offset(args.assumption_offset))
    except ValueError as exc:
        parser.error(str(exc))


def print_summary(report: Dict[str, Any]) -> None:
    s, p, c = report["server"], report["pairs"], report["classification_summary"]
    print(f"Database          : {s['database']} on {s['version']}")
    print(f"Server time zone  : global={s['global_time_zone']} session={s['session_time_zone']} "
          f"system={s['system_time_zone']} (current offset {s['current_offset']}; not assumed for history)")
    print(f"Previous run      : {'COMPLETED' if report['previous_conversion']['completed'] else 'none recorded'}")
    print(f"Paired events     : {p['total']} {p['by_class']}  offsets found: {p['offsets_found'] or 'none'}")
    print(f"Verified offset   : {p['verified_offset'] or 'NOT VERIFIED'}  window: {p['local_evidence_window']}")
    a = report["historical_assumption"]
    print(f"Assumption        : {'none stated' if not a else a['start'] + ' .. ' + a['end'] + ' at ' + a['offset'] + ' (stated, NOT approved)'}")
    print(f"Candidate values  : {c['candidate_values']}")
    print(f"  verified        : {c['independently_verified']['total']} "
          f"(paired {c['independently_verified']['paired_local']}, covered {c['independently_verified']['covered']})")
    print(f"  assumption-based: {c['assumption_based']['assumed_local']}")
    print(f"  already UTC     : {c['already_utc']}")
    print(f"  unresolved      : {c['unresolved_or_conflicting'] or 0}")
    print(f"Audit cross-check : {report['consistency']['audit_insert_vs_created_at']}")
    print(f"Would convert     : {report['conversion_preview']['values_that_would_convert']} value(s)")
    for problem in report["schema_problems"]:
        print(f"PROBLEM           : {problem}")
    print(f"VERDICT           : {report['verdict']}")
    print(f"Dataset SHA-256   : {report['fingerprints']['dataset_sha256']}")
    print(f"Policy SHA-256    : {report['fingerprints']['approval_policy_sha256']}")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--env", default=os.getenv("FLASK_ENV", "development"),
                        help="application environment whose database to read (default: development)")
    parser.add_argument("--database-url-env", help="read the database URL from this environment variable instead")
    parser.add_argument("--output", help="write the full JSON report here")
    parser.add_argument("--tolerance", type=int, default=DEFAULT_TOLERANCE, help="pair tolerance in seconds")
    parser.add_argument("--max-rows", type=int, default=5000,
                        help="paired-event detail rows shown (the preview and fingerprints always cover everything)")
    parser.add_argument("--assumption-start", type=datetime.fromisoformat, default=None,
                        help="historical assumption: first stored local value it covers (YYYY-MM-DD HH:MM:SS)")
    parser.add_argument("--assumption-end", type=datetime.fromisoformat, default=None,
                        help="historical assumption: last stored local value it covers (YYYY-MM-DD HH:MM:SS)")
    parser.add_argument("--assumption-offset", default=None,
                        help="historical assumption: offset of those values, e.g. +05:30 (must equal the verified one)")
    args = parser.parse_args(argv)
    assumption = _assumption_from_args(args, parser)
    engine, conn = open_read_only(_database_url(args))
    try:
        report = collect(conn, tolerance=args.tolerance, max_rows=args.max_rows, assumption=assumption)
    finally:
        try:
            conn.exec_driver_sql("ROLLBACK")
        finally:
            conn.close()
            engine.dispose()
    print_summary(report)
    if args.output:
        out = Path(os.path.expanduser(args.output))
        out.write_text(json.dumps(report, indent=2, default=str))
        print(f"Full report       : {out}")
    return 0 if report["verdict"] in ("READY_FOR_REVIEW", "READY_FOR_OWNER_APPROVAL", "NOTHING_TO_CONVERT",
                                      "ALREADY_CONVERTED") else 2


if __name__ == "__main__":
    sys.exit(main())
