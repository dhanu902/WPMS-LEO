"""Steps 9.3.1C / 9.3.1D.3: read-only historical timestamp inventory (tools/timestamp_inventory.py).

Pure classification and fingerprint rules always run. Database scenarios are
opt-in and use a disposable database built by the real migrations:

    WPMS_TEST_MIGRATION_MYSQL_URL=mysql+pymysql://user:pw@127.0.0.1:3306/<name>_test

Every table in that database is dropped and recreated. All data is fictional.
"""
import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

import tools.timestamp_inventory as inv
from app.models.base import Base
from sqlalchemy import DateTime

BACKEND = Path(__file__).resolve().parents[1]
L = timedelta(hours=5, minutes=30)


# ---------------------------------------------------------------------------
# Pure rules
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("diff, expected", [
    (19800, ("offset", 19800)), (19799, ("offset", 19800)), (19802, ("offset", 19800)),
    (0, ("utc", 0)), (1, ("utc", 0)), (-1, ("utc", 0)),
    (-18000, ("offset", -18000)), (10800, ("offset", 10800)),
    (19700, ("inconsistent", None)), (500, ("inconsistent", None)), (60 * 3600, ("inconsistent", None)),
])
def test_classify_pair(diff, expected):
    assert inv.classify_pair(diff) == expected


def pair(local, utc):
    return {"local": local, "utc": utc}


def test_summary_single_verified_offset_and_windows():
    t0 = datetime(2026, 11, 20, 4)
    s = inv.summarise_pairs([pair(t0 + L, t0), pair(t0 + timedelta(hours=2) + L, t0 + timedelta(hours=2, seconds=1))])
    assert s.verified_offset == 19800 and s.local_window == (t0 + L, t0 + timedelta(hours=2) + L)
    mixed = inv.summarise_pairs([pair(t0 + L, t0), pair(t0 + timedelta(hours=3), t0)])
    assert mixed.verified_offset is None and set(mixed.offsets) == {19800, 10800}
    bad = inv.summarise_pairs([pair(t0 + L, t0), pair(t0 + timedelta(seconds=700), t0)])
    assert bad.verified_offset is None and len(bad.inconsistent) == 1


NOW = datetime(2026, 12, 12, 20, 0)


def _summary():
    t0 = datetime(2026, 11, 20, 4)
    return t0, inv.summarise_pairs([pair(t0 + L, t0), pair(t0 + timedelta(hours=4) + L, t0 + timedelta(hours=4))])


def test_row_classification():
    t0, s = _summary()
    c = lambda v, **k: inv.classify_row(v, s, NOW, paired_utc=k.get("u", False), paired_local=k.get("p", False),  # noqa: E731
                                        audit_conflict=k.get("a", False))
    assert c(t0 + timedelta(hours=1) + L) == "covered"
    assert c(t0 + L, p=True) == "paired_local"
    assert c(t0 - timedelta(days=3)) == "unresolved:outside_evidence_window"
    assert c(NOW + timedelta(hours=1)) == "unresolved:future_value"
    assert c(t0 + timedelta(hours=1), u=True) == "already_utc"
    assert c(t0 + timedelta(hours=1) + L, a=True) == "unresolved:conflicts_with_audit_insert"
    none = inv.summarise_pairs([])
    assert inv.classify_row(t0, none, NOW, False, False) == "unresolved:no_verified_offset"
    with_utc_era = inv.summarise_pairs([pair(t0 + L, t0), pair(t0 + timedelta(hours=4) + L, t0 + timedelta(hours=4)),
                                        pair(t0 + timedelta(hours=9), t0 + timedelta(hours=9))])
    assert inv.classify_row(t0 + timedelta(hours=4) + L - timedelta(minutes=1), with_utc_era, NOW, False, False) \
        == "unresolved:after_utc_evidence"
    assert inv.classify_row(t0 + timedelta(hours=1) + L, with_utc_era, NOW, False, False) \
        == "unresolved:after_utc_evidence"


def test_assumption_classifies_only_inside_both_boundaries():
    t0, s = _summary()
    a = inv.Assumption(start=t0 - timedelta(days=10), end=t0 + timedelta(days=1), offset=19800)
    c = lambda v, usable=True: inv.classify_row(v, s, NOW, False, False, assumption=a, assumption_usable=usable)  # noqa: E731
    assert c(t0 - timedelta(days=3)) == "assumed_local"                       # never relabelled as covered
    assert c(t0 + timedelta(hours=1) + L) == "covered"                         # evidence still wins
    assert c(t0 - timedelta(days=11)) == "unresolved:outside_assumption_interval"   # before start
    assert c(t0 + timedelta(days=2)) == "unresolved:outside_assumption_interval"    # after end: no extension
    assert c(t0 - timedelta(days=3), usable=False) == "unresolved:outside_assumption_interval"
    assert inv.classify_row(t0 - timedelta(days=3), s, NOW, False, False) == "unresolved:outside_evidence_window"


def test_assumption_problems():
    t0, s = _summary()
    ok = inv.Assumption(t0 - timedelta(days=1), t0 + timedelta(days=1), 19800)
    assert inv.assumption_problems(None, s, NOW) == []
    assert inv.assumption_problems(ok, s, NOW) == []
    p = lambda a, summ=s: " | ".join(inv.assumption_problems(a, summ, NOW))  # noqa: E731
    assert "earlier than its end" in p(inv.Assumption(t0, t0, 19800))
    assert "later than the server's current time" in p(inv.Assumption(t0, NOW + timedelta(minutes=1), 19800))
    assert "differs from the verified offset" in p(inv.Assumption(ok.start, ok.end, 18000))
    assert "no single verified offset" in p(ok, inv.summarise_pairs([]))
    with_utc = inv.summarise_pairs([pair(t0 + L, t0), pair(t0 + timedelta(hours=9), t0 + timedelta(hours=9))])
    assert "already-UTC paired event" in p(ok, with_utc)


def test_parse_offset():
    assert inv.parse_offset("+05:30") == 19800 and inv.parse_offset("-0500") == -18000
    for bad in ("05:30", "+5:30", "+05:31", "+15:00", "UTC", ""):
        with pytest.raises(ValueError):
            inv.parse_offset(bad)


def test_verdicts():
    s_ok = inv.summarise_pairs([pair(datetime(2026, 1, 1) + L, datetime(2026, 1, 1))])
    assert inv.decide([], s_ok, Counter(covered=3), 3, False) == "READY_FOR_REVIEW"
    assert inv.decide([], s_ok, Counter(covered=3, assumed_local=2), 5, False) == "READY_FOR_OWNER_APPROVAL"
    assert inv.decide([], s_ok, Counter(covered=3), 3, True) == "ALREADY_CONVERTED"
    assert inv.decide(["x"], s_ok, Counter(covered=3), 3, False) == "BLOCKED"
    assert inv.decide([], s_ok, Counter(), 0, False) == "NOTHING_TO_CONVERT"
    assert inv.decide([], s_ok, Counter({"covered": 2, "unresolved:outside_evidence_window": 1}), 3, False) == "BLOCKED"
    assert inv.decide([], s_ok, Counter({"assumed_local": 2, "unresolved:outside_assumption_interval": 1}), 3,
                      False) == "BLOCKED"
    assert inv.decide([], inv.summarise_pairs([]), Counter(), 3, False) == "NO_LOCAL_EVIDENCE"


def _fp_inputs():
    schema = {"t": {"engine": "InnoDB", "columns": {"created_at": {"data_type": "datetime", "column_type": "datetime",
                                                                   "precision": 0, "nullable": False,
                                                                   "default": "CURRENT_TIMESTAMP", "extra": "",
                                                                   "provenance": "x", "non_null_rows": 9}}}}
    cands = [{"table": "t", "column": "created_at", "id": i, "value": datetime(2026, 1, 1, 0, 0, i)} for i in (1, 2, 3)]
    pairs = [{"source": "s", "table": "t", "id": 1, "local": datetime(2026, 1, 1, 5, 30), "utc": datetime(2026, 1, 1)}]
    return schema, cands, pairs, {"table_present": False, "rows": []}


def test_dataset_fingerprint_is_canonical_and_sensitive_to_every_relevant_fact():
    schema, cands, pairs, tracking = _fp_inputs()
    base = inv.dataset_fingerprint(schema, cands, pairs, tracking)
    assert base == inv.dataset_fingerprint(schema, list(reversed(cands)), pairs, tracking)      # order-free
    assert len(base) == 64
    changed = [dict(c) for c in cands]
    changed[0]["value"] += timedelta(seconds=1)
    variants = [
        (schema, changed, pairs, tracking),                                                    # value changed
        (schema, cands[:2], pairs, tracking),                                                  # row deleted
        (schema, cands + [dict(cands[0], id=4)], pairs, tracking),                             # row inserted
        (schema, cands, [dict(pairs[0], utc=datetime(2026, 1, 1, 0, 0, 1))], tracking),        # evidence changed
        (schema, cands, pairs, {"table_present": True, "rows": [{"status": "COMPLETED"}]}),    # tracking state
    ]
    s2 = json.loads(json.dumps(schema))
    s2["t"]["columns"]["created_at"]["precision"] = 3
    variants.append((s2, cands, pairs, tracking))                                              # schema changed
    for v in variants:
        assert inv.dataset_fingerprint(*v) != base
    s3 = json.loads(json.dumps(schema))
    s3["t"]["columns"]["created_at"]["non_null_rows"] = 1                                      # display-only count
    assert inv.dataset_fingerprint(s3, cands, pairs, tracking) == base
    # an empty tracking table (DDL left by an interrupted run) records no conversion
    assert inv.dataset_fingerprint(schema, cands, pairs, {"table_present": True, "rows": []}) == base


def test_policy_fingerprint_binds_policy_and_decisions():
    decisions = [{"table": "t", "column": "c", "id": 1, "classification": "covered", "after": "2026-01-01 00:00:00"}]
    policy = {"verified_offset": "+05:30", "historical_assumption": None}
    base = inv.policy_fingerprint("d" * 64, policy, decisions, [], "READY_FOR_REVIEW")
    assert base == inv.policy_fingerprint("d" * 64, dict(policy), list(decisions), [], "READY_FOR_REVIEW")
    assert inv.policy_fingerprint("e" * 64, policy, decisions, [], "READY_FOR_REVIEW") != base
    assert inv.policy_fingerprint("d" * 64, dict(policy, historical_assumption={"start": "x"}), decisions, [],
                                  "READY_FOR_REVIEW") != base
    assert inv.policy_fingerprint("d" * 64, policy, [dict(decisions[0], classification="assumed_local")], [],
                                  "READY_FOR_REVIEW") != base
    assert inv.policy_fingerprint("d" * 64, policy, decisions, [], "BLOCKED") != base


def test_provenance_lists_cover_every_model_timestamp_column():
    import app.models  # noqa: F401
    classified = {(t, c) for d in (inv.SERVER_LOCAL_COLUMNS, inv.PYTHON_UTC_COLUMNS, inv.UNWRITTEN_COLUMNS)
                  for t, cs in d.items() for c in cs}
    model_cols = {(t.name, c.name) for t in Base.metadata.tables.values() for c in t.columns
                  if isinstance(c.type, DateTime)}
    assert model_cols == classified
    for t, cs in inv.SERVER_LOCAL_COLUMNS.items():          # every server-local column has a server default
        for c in cs:
            assert Base.metadata.tables[t].c[c].server_default is not None, (t, c)
    for t, cs in inv.PYTHON_UTC_COLUMNS.items():
        for c in cs:
            assert Base.metadata.tables[t].c[c].server_default is None, (t, c)


def test_read_only_statement_guard():
    for ok in ("SELECT 1", "  show tables", "WITH x AS (SELECT 1) SELECT * FROM x", "START TRANSACTION READ ONLY",
               "SET SESSION TRANSACTION READ ONLY", "ROLLBACK"):
        assert inv._ALLOWED_SQL.match(ok)
    for bad in ("UPDATE customers SET x=1", "INSERT INTO t VALUES (1)", "DELETE FROM t", "SET time_zone='+00:00'",
                "CREATE TABLE t (a int)", "DROP TABLE t", "ALTER TABLE t ADD c int", "COMMIT", "SET GLOBAL x=1",
                "TRUNCATE t", "REPLACE INTO t VALUES (1)", "CALL p()", "LOCK TABLES t WRITE"):
        assert not inv._ALLOWED_SQL.match(bad), bad


# ---------------------------------------------------------------------------
# Database scenarios (opt-in)
# ---------------------------------------------------------------------------

URL = os.getenv("WPMS_TEST_MIGRATION_MYSQL_URL")
needs_db = pytest.mark.skipif(not URL, reason="set WPMS_TEST_MIGRATION_MYSQL_URL to a dedicated *_test database")


def _alembic(*args):
    url = make_url(URL)
    with tempfile.TemporaryDirectory(prefix="wpms-inventory-") as tmp:
        env = {k: v for k, v in os.environ.items() if k not in {"DATABASE_URL", "SECRET_KEY"}}
        env.update(HOME=tmp, FLASK_ENV="production", ALEMBIC_EXPECTED_DATABASE=url.database, ALEMBIC_DATABASE_URL=URL)
        return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND, env=env,
                              capture_output=True, text=True, timeout=300)


def _drop_all(engine):
    with engine.begin() as c:
        c.exec_driver_sql("SET FOREIGN_KEY_CHECKS = 0")
        for (name,) in c.execute(text("SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE()")):
            c.exec_driver_sql(f"DROP TABLE `{name}`")
        c.exec_driver_sql("SET FOREIGN_KEY_CHECKS = 1")


@pytest.fixture(scope="module")
def engine():
    url = make_url(URL)
    if url.get_backend_name() != "mysql" or not (url.database or "").endswith("_test"):
        pytest.fail("WPMS_TEST_MIGRATION_MYSQL_URL must be a MySQL URL whose database name ends in '_test'")
    eng = create_engine(url)
    with eng.connect() as c:
        assert c.execute(text("SELECT DATABASE()")).scalar() == url.database
    _drop_all(eng)
    result = _alembic("upgrade", "head")
    assert result.returncode == 0, result.stderr[-1500:]
    yield eng
    _drop_all(eng)
    eng.dispose()


DATA_TABLES = ("audit_logs", "production_lots", "grn_items", "grns", "garment_styles", "user_roles",
               "customers", "users", "document_sequences", "vendors")


@pytest.fixture
def db(engine):
    def clean():
        with engine.begin() as c:
            c.exec_driver_sql("SET FOREIGN_KEY_CHECKS = 0")
            for t in DATA_TABLES:
                c.exec_driver_sql(f"DELETE FROM `{t}`")
            c.exec_driver_sql(f"DROP TABLE IF EXISTS `{inv.TRACKING_TABLE}`")
            c.exec_driver_sql("SET FOREIGN_KEY_CHECKS = 1")
    clean()
    yield engine
    clean()


def run_inventory(engine, **kw):
    eng, conn = inv.open_read_only(engine.url.render_as_string(hide_password=False))
    try:
        return inv.collect(conn, **kw)
    finally:
        conn.close()
        eng.dispose()


T0 = datetime(2026, 11, 20, 4, 0, 0)          # true UTC instants of the fixture


def seed(engine, *, grn_off=L, lot_off=L, other_off=L, extra_grn_off=None):
    """Fictional history. *_off = how the server-written columns of that group were stored."""
    def loc(t, off):
        return t + off
    with engine.begin() as c:
        x = lambda sql, **p: c.execute(text(sql), p)  # noqa: E731
        x("INSERT INTO users (id, username, email, password_hash, full_name, is_active, must_change_password, "
          "created_at, updated_at) VALUES (1, 'hist', 'hist@example.test', 'x', 'Hist User', 1, 0, :t, :t)",
          t=loc(T0 + timedelta(hours=1), other_off))
        x("INSERT INTO customers (id, code, company_name, billing_address, payment_terms_days, credit_limit, is_active, "
          "created_at, updated_at) VALUES (1, 'CUST-H', 'Hist Co', '1 Road', 30, 0, 1, :t, :t)",
          t=loc(T0 + timedelta(hours=1, minutes=10), other_off))
        x("INSERT INTO garment_styles (id, customer_id, style_code, style_code_key, standard_unit_weight_kg, "
          "created_at, updated_at) VALUES (101, 1, 'H-1', 'H-1', 0.6, :t, :t)",
          t=loc(T0 + timedelta(hours=1, minutes=20), other_off))
        x("INSERT INTO grns (id, grn_number, customer_id, received_date, status, row_version, created_by_id, "
          "confirmed_by_id, confirmed_at, created_at, updated_at) VALUES (1, 'GRN-2026-000001', 1, '2026-11-20', "
          "'CONFIRMED', 2, 1, 1, :conf, :created, :updated)",
          conf=T0 + timedelta(hours=2), created=loc(T0 + timedelta(hours=1, minutes=30), grn_off),
          updated=loc(T0 + timedelta(hours=2), grn_off))
        x("INSERT INTO grn_items (id, grn_id, customer_id, style_id, received_qty, created_at, updated_at) "
          "VALUES (1, 1, 1, 101, 550, :t, :t)", t=loc(T0 + timedelta(hours=1, minutes=30), grn_off))
        x("INSERT INTO production_lots (id, lot_number, grn_item_id, planned_qty, status, row_version, created_by_id, "
          "updated_by_id, cancelled_by_id, cancelled_at, cancel_reason, created_at, updated_at) VALUES "
          "(1, 'LOT-2026-000001', 1, 100, 'CANCELLED', 2, 1, 1, 1, :canc, 'Re-plan', :created, :updated)",
          canc=T0 + timedelta(hours=4, seconds=1), created=loc(T0 + timedelta(hours=3), lot_off),
          updated=loc(T0 + timedelta(hours=4), lot_off))
        x("INSERT INTO production_lots (id, lot_number, grn_item_id, planned_qty, status, row_version, created_by_id, "
          "created_at, updated_at) VALUES (2, 'LOT-2026-000002', 1, 50, 'DRAFT', 1, 1, :t, :t)",
          t=loc(T0 + timedelta(hours=3, minutes=10), lot_off))
        for i, (entity, eid, action, ts, state) in enumerate([
            ("grns", "1", "INSERT", loc(T0 + timedelta(hours=1, minutes=30), grn_off), None),
            ("grns", "1", "STATUS_TRANSITION", loc(T0 + timedelta(hours=2), grn_off),
             {"status": "CONFIRMED", "confirmed_at": (T0 + timedelta(hours=2, microseconds=412000)).isoformat()}),
            ("production_lots", "1", "INSERT", loc(T0 + timedelta(hours=3), lot_off), None),
            ("production_lots", "1", "STATUS_TRANSITION", loc(T0 + timedelta(hours=4), lot_off),
             {"status": "CANCELLED", "cancelled_at": (T0 + timedelta(hours=4, microseconds=612345)).isoformat()}),
        ], start=1):
            x("INSERT INTO audit_logs (id, user_id, entity_name, entity_id, action, new_state, `timestamp`) "
              "VALUES (:id, 1, :e, :eid, :a, :s, :ts)", id=i, e=entity, eid=eid, a=action,
              s=json.dumps(state) if state else None, ts=ts)
        if extra_grn_off is not None:
            x("INSERT INTO grns (id, grn_number, customer_id, received_date, status, row_version, created_by_id, "
              "confirmed_by_id, confirmed_at, created_at, updated_at) VALUES (2, 'GRN-2026-000002', 1, '2026-11-21', "
              "'CONFIRMED', 2, 1, 1, :conf, :t, :t)", conf=T0 + timedelta(days=1), t=T0 + timedelta(days=1) + extra_grn_off)


def checksums(engine):
    with engine.connect() as c:
        return {t: c.exec_driver_sql(f"CHECKSUM TABLE `{t}`").fetchone()[1] for t in DATA_TABLES}


def add_vendor(engine, vid, when):
    with engine.begin() as c:
        c.execute(text("INSERT INTO vendors (id, code, company_name, address, is_active, payment_terms_days, "
                       "created_at, updated_at) VALUES (:id, :code, 'Later Vendor', '2 Road', 1, 30, :t, :t)"),
                  {"id": vid, "code": f"V-{vid}", "t": when})


ALL = inv.Assumption(start=T0, end=T0 + timedelta(hours=8) + L, offset=19800)      # reviewer-stated, for tests


def preview(report):
    return {(r["table"], r["column"], r["id"]): r for r in report["conversion_preview"]["rows"]}


@needs_db
def test_default_is_blocked_and_values_are_classified_by_basis(db):
    seed(db)
    before = checksums(db)
    report = run_inventory(db)
    assert report["pairs"]["verified_offset"] == "+05:30"            # measured from data, not the server
    assert report["verdict"] == "BLOCKED" and report["historical_assumption"] is None
    s = report["classification_summary"]
    assert s["candidate_values"] == 18
    assert s["independently_verified"] == {"paired_local": 4, "covered": 4, "total": 8}
    assert s["assumption_based"] == {"assumed_local": 0}
    assert s["unresolved_or_conflicting"] == {"unresolved:outside_evidence_window": 10}
    assert report["conversion_preview"]["values_that_would_convert"] == 0
    p = preview(report)
    assert p[("customers", "created_at", 1)]["after"] is None and p[("customers", "created_at", 1)]["basis"] == "unresolved"
    lot = p[("production_lots", "updated_at", 1)]
    assert lot["classification"] == "paired_local" and lot["basis"] == "independently_verified"
    assert lot["before"] == str(T0 + timedelta(hours=4) + L) and lot["after"] == str(T0 + timedelta(hours=4))
    assert lot["would_convert"] is False                               # verdict is BLOCKED
    assert report["consistency"]["audit_insert_vs_created_at"] == {"without_audit_insert": 5, "consistent": 2}
    assert report["conversion_preview"]["preserved_python_utc_values"] == {
        "grns.confirmed_at": 1, "grns.cancelled_at": 0, "production_lots.cancelled_at": 1}
    assert checksums(db) == before                                    # nothing written


@needs_db
def test_values_before_and_after_the_evidence_window(db):
    seed(db)
    add_vendor(db, 1, T0 + timedelta(hours=6) + L)                     # after the paired window
    report = run_inventory(db)
    p = preview(report)
    assert p[("users", "created_at", 1)]["classification"] == "unresolved:outside_evidence_window"     # before
    assert p[("vendors", "created_at", 1)]["classification"] == "unresolved:outside_evidence_window"   # after
    ranges = report["classification_summary"]["stored_value_ranges"]["unresolved:outside_evidence_window"]
    assert ranges == [str(T0 + timedelta(hours=1) + L), str(T0 + timedelta(hours=6) + L)]


@needs_db
def test_stated_assumption_is_labelled_and_needs_owner_approval(db):
    seed(db)
    report = run_inventory(db, assumption=ALL)
    assert report["verdict"] == "READY_FOR_OWNER_APPROVAL"
    assert report["historical_assumption"]["status"] == "STATED_NOT_APPROVED"
    s = report["classification_summary"]
    assert s["independently_verified"]["total"] == 8                  # unchanged by the assumption
    assert s["assumption_based"] == {"assumed_local": 10}
    p = preview(report)
    user = p[("users", "created_at", 1)]
    assert user["classification"] == "assumed_local" and user["basis"] == "documented_assumption_only"
    assert user["after"] == str(T0 + timedelta(hours=1)) and user["would_convert"] is True
    assert report["conversion_preview"]["values_that_would_convert"] == 18


@needs_db
def test_assumption_interval_is_never_extended(db):
    seed(db)
    add_vendor(db, 1, T0 + timedelta(hours=6) + L)
    narrow = inv.Assumption(start=T0 + L, end=T0 + timedelta(hours=5) + L, offset=19800)
    report = run_inventory(db, assumption=narrow)
    assert report["verdict"] == "BLOCKED"
    assert preview(report)[("vendors", "created_at", 1)]["classification"] == "unresolved:outside_assumption_interval"
    late_start = inv.Assumption(start=T0 + timedelta(hours=1, minutes=15) + L, end=ALL.end, offset=19800)
    report = run_inventory(db, assumption=late_start)
    assert report["verdict"] == "BLOCKED"
    assert preview(report)[("users", "created_at", 1)]["classification"] == "unresolved:outside_assumption_interval"
    assert run_inventory(db, assumption=ALL)["verdict"] == "READY_FOR_OWNER_APPROVAL"


@needs_db
def test_invalid_assumptions_block(db):
    seed(db)
    for bad, words in [(inv.Assumption(ALL.start, ALL.end, 18000), "differs from the verified offset"),
                       (inv.Assumption(ALL.end, ALL.start, 19800), "earlier than its end"),
                       (inv.Assumption(ALL.start, datetime(2030, 1, 1), 19800), "later than the server's current")]:
        report = run_inventory(db, assumption=bad)
        assert report["verdict"] == "BLOCKED" and any(words in x for x in report["schema_problems"])
        assert report["classification_summary"]["assumption_based"] == {"assumed_local": 0}


@needs_db
def test_already_utc_database_is_never_proposed_and_assumption_cannot_rescue_it(db):
    zero = timedelta(0)
    seed(db, grn_off=zero, lot_off=zero, other_off=zero)
    report = run_inventory(db)
    assert report["pairs"]["by_class"] == {"utc": 4} and report["pairs"]["verified_offset"] is None
    assert report["verdict"] == "NO_LOCAL_EVIDENCE"
    assert report["conversion_preview"]["values_eligible"] == 0
    assert report["classification_summary"]["already_utc"] >= 2
    rescued = run_inventory(db, assumption=ALL)
    assert rescued["verdict"] == "BLOCKED"
    assert any("no single verified offset" in x for x in rescued["schema_problems"])


@needs_db
def test_mixed_provenance_is_blocked(db):
    seed(db, lot_off=timedelta(0), extra_grn_off=timedelta(hours=3))
    report = run_inventory(db, assumption=ALL)
    assert set(report["pairs"]["offsets_found"]) == {"+05:30", "+03:00"}
    assert report["pairs"]["by_class"]["utc"] == 2
    assert report["verdict"] == "BLOCKED" and report["pairs"]["verified_offset"] is None
    assert report["conversion_preview"]["values_eligible"] == 0


@needs_db
def test_assumption_contradicted_by_utc_evidence_blocks(db):
    seed(db)
    with db.begin() as c:        # a later GRN whose updated_at matches its UTC confirmed_at (already-UTC writer)
        c.execute(text("INSERT INTO grns (id, grn_number, customer_id, received_date, status, row_version, "
                       "created_by_id, confirmed_by_id, confirmed_at, created_at, updated_at) VALUES (2, "
                       "'GRN-2026-000002', 1, '2026-11-20', 'CONFIRMED', 2, 1, 1, :t, :t, :t)"),
                  {"t": T0 + timedelta(hours=7)})
    report = run_inventory(db, assumption=ALL)
    assert report["verdict"] == "BLOCKED"
    assert any("already-UTC paired event" in x for x in report["schema_problems"])


@needs_db
def test_conflicting_offsets_are_reported(db):
    seed(db, lot_off=L + timedelta(minutes=7))
    report = run_inventory(db, assumption=ALL)
    assert report["verdict"] == "BLOCKED" and len(report["pairs"]["inconsistent"]) == 2


@needs_db
def test_audit_insert_disagreement_is_a_conflict(db):
    seed(db)
    with db.begin() as c:        # the GRN's own audit INSERT was written 5:30 earlier: different writer basis
        c.execute(text("UPDATE audit_logs SET `timestamp` = :t WHERE id = 1"), {"t": T0 + timedelta(hours=1, minutes=30)})
    report = run_inventory(db, assumption=ALL)
    assert report["verdict"] == "BLOCKED"
    assert report["consistency"]["audit_insert_vs_created_at"]["conflicting"] == 1
    assert preview(report)[("grns", "created_at", 1)]["classification"] == "unresolved:conflicts_with_audit_insert"


@needs_db
def test_empty_database(db):
    report = run_inventory(db)
    assert report["verdict"] == "NOTHING_TO_CONVERT" and report["classification_summary"]["candidate_values"] == 0
    assert report["schema"]["customers"]["engine"] == "InnoDB"
    assert report["schema"]["customers"]["columns"]["created_at"]["provenance"] == "server_now_local_before_9.3.1C"


@needs_db
def test_previous_conversion_states(db):
    seed(db)
    before = run_inventory(db, assumption=ALL)
    with db.begin() as c:
        c.exec_driver_sql(f"CREATE TABLE `{inv.TRACKING_TABLE}` (conversion_key VARCHAR(64) PRIMARY KEY, "
                          "status VARCHAR(20) NOT NULL, completed_at DATETIME NULL)")
    empty = run_inventory(db, assumption=ALL)            # interrupted run: table created, nothing converted
    assert empty["verdict"] == "READY_FOR_OWNER_APPROVAL" and empty["previous_conversion"]["table_present"]
    assert empty["fingerprints"] == before["fingerprints"]
    with db.begin() as c:
        c.exec_driver_sql(f"INSERT INTO `{inv.TRACKING_TABLE}` VALUES ('utc-normalisation-v1', 'STARTED', NULL)")
    report = run_inventory(db, assumption=ALL)
    assert report["verdict"] == "BLOCKED"
    assert any("no COMPLETED record" in x for x in report["schema_problems"])
    with db.begin() as c:
        c.exec_driver_sql(f"UPDATE `{inv.TRACKING_TABLE}` SET status = 'COMPLETED', completed_at = '2026-12-20 01:00:00'")
    report = run_inventory(db)
    assert report["verdict"] == "ALREADY_CONVERTED" and report["previous_conversion"]["completed"]


@needs_db
def test_fingerprints_are_stable_and_independent_of_truncation(db):
    seed(db)
    a = run_inventory(db, assumption=ALL)
    b = run_inventory(db, assumption=ALL, max_rows=1)
    c = run_inventory(db, assumption=ALL)
    assert a["fingerprints"] == b["fingerprints"] == c["fingerprints"]
    assert len(b["pairs"]["detail"]) == 1 and b["pairs"]["detail_truncated"] is True
    assert len(b["conversion_preview"]["rows"]) == 18 and b["conversion_preview"]["complete"] is True


@needs_db
def test_fingerprints_change_with_data_policy_and_schema(engine, db):
    seed(db)
    base = run_inventory(db, assumption=ALL)["fingerprints"]
    no_assumption = run_inventory(db)["fingerprints"]
    assert no_assumption["dataset_sha256"] == base["dataset_sha256"]               # same data
    assert no_assumption["approval_policy_sha256"] != base["approval_policy_sha256"]
    other_tol = run_inventory(db, assumption=ALL, tolerance=3)["fingerprints"]
    assert other_tol["dataset_sha256"] == base["dataset_sha256"]
    assert other_tol["approval_policy_sha256"] != base["approval_policy_sha256"]

    def changed(sql, **params):
        with db.begin() as c:
            c.execute(text(sql), params)
        return run_inventory(db, assumption=ALL)["fingerprints"]

    unrelated = changed("UPDATE customers SET company_name = 'Renamed Co' WHERE id = 1")
    assert unrelated == base                                           # unrelated business data excluded
    seen = {base["dataset_sha256"]}
    for sql in ("UPDATE customers SET created_at = created_at + INTERVAL 1 SECOND WHERE id = 1",
                "UPDATE grns SET confirmed_at = confirmed_at + INTERVAL 1 SECOND WHERE id = 1",
                "DELETE FROM production_lots WHERE id = 2"):
        fp = changed(sql)
        assert fp["dataset_sha256"] not in seen and fp["approval_policy_sha256"] != base["approval_policy_sha256"]
        seen.add(fp["dataset_sha256"])
    add_vendor(db, 1, T0 + timedelta(hours=3) + L)
    fp = run_inventory(db, assumption=ALL)["fingerprints"]
    assert fp["dataset_sha256"] not in seen
    seen.add(fp["dataset_sha256"])
    try:
        with engine.begin() as c:
            c.exec_driver_sql("ALTER TABLE vendors MODIFY created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3)")
        assert run_inventory(db, assumption=ALL)["fingerprints"]["dataset_sha256"] not in seen
    finally:
        _drop_all(engine)
        assert _alembic("upgrade", "head").returncode == 0


@needs_db
def test_unexpected_schema_and_automatic_updates_block(engine):
    try:
        with engine.begin() as c:
            c.exec_driver_sql("ALTER TABLE customers MODIFY updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP "
                              "ON UPDATE CURRENT_TIMESTAMP")
            c.exec_driver_sql("ALTER TABLE vendors ADD COLUMN legacy_seen_at DATETIME NULL")
            c.exec_driver_sql("ALTER TABLE users ADD COLUMN last_seen TIMESTAMP NULL")
            c.exec_driver_sql("INSERT INTO vendors (code, company_name, address, is_active, payment_terms_days, created_at, "
                              "updated_at, legacy_seen_at) VALUES ('V-1', 'Legacy Vendor', '1 Road', 1, 30, NOW(), NOW(), NOW())")
        report = run_inventory(engine)
        problems = " | ".join(report["schema_problems"])
        assert report["verdict"] == "BLOCKED"
        assert "customers.updated_at has automatic ON UPDATE" in problems
        assert "vendors.legacy_seen_at is an unclassified timestamp column holding 1" in problems
        assert "users.last_seen is TIMESTAMP" in problems
    finally:
        _drop_all(engine)
        assert _alembic("upgrade", "head").returncode == 0


@needs_db
def test_connection_is_read_only_and_session_zone_untouched(db):
    seed(db)
    eng, conn = inv.open_read_only(db.url.render_as_string(hide_password=False))
    try:
        with pytest.raises(inv.ReadOnlyViolation):
            conn.exec_driver_sql("UPDATE customers SET company_name = 'x'")
        cursor = conn.connection.dbapi_connection.cursor()
        with pytest.raises(Exception) as err:                 # even bypassing the guard, the server refuses
            cursor.execute("UPDATE customers SET company_name = 'x'")
        assert "READ ONLY" in str(err.value).upper()
        tz = conn.exec_driver_sql("SELECT @@SESSION.time_zone, @@GLOBAL.time_zone").fetchone()
        assert tz[0] == tz[1]                                  # the tool does not set UTC
    finally:
        conn.close()
        eng.dispose()
    with db.connect() as c:
        assert c.exec_driver_sql("SELECT company_name FROM customers WHERE id = 1").scalar() == "Hist Co"


def _cli(args, home):
    env = {k: v for k, v in os.environ.items() if k not in {"DATABASE_URL", "SECRET_KEY"}}
    env.update(HOME=home, WPMS_INVENTORY_URL=URL)
    return subprocess.run([sys.executable, "-m", "tools.timestamp_inventory", "--database-url-env",
                           "WPMS_INVENTORY_URL", *args], cwd=BACKEND, env=env, capture_output=True, text=True,
                          timeout=120)


@needs_db
def test_command_line_and_sensitive_information(db, tmp_path):
    seed(db)
    with db.begin() as c:      # sentinel values that must never reach the report
        c.exec_driver_sql("UPDATE users SET password_hash = 'SENTINEL_PWHASH', email = 'sentinel-mail@example.test', "
                          "full_name = 'SENTINEL_PERSON'")
        c.exec_driver_sql("UPDATE customers SET billing_address = 'SENTINEL_ADDR', company_name = 'SENTINEL_CO'")
        c.exec_driver_sql("UPDATE production_lots SET cancel_reason = 'SENTINEL_REASON' WHERE id = 1")
        c.exec_driver_sql("UPDATE audit_logs SET new_state = JSON_SET(new_state, '$.secret', 'SENTINEL_AUDIT') "
                          "WHERE new_state IS NOT NULL")
    out = tmp_path / "report.json"
    with tempfile.TemporaryDirectory() as home:
        result = _cli(["--output", str(out)], home)
        assisted = _cli(["--assumption-start", str(ALL.start), "--assumption-end", str(ALL.end),
                         "--assumption-offset", "+05:30"], home)
        partial = _cli(["--assumption-start", str(ALL.start)], home)
    assert result.returncode == 2, result.stderr                    # BLOCKED -> exit code 2
    assert "VERDICT           : BLOCKED" in result.stdout and "Verified offset   : +05:30" in result.stdout
    assert assisted.returncode == 0 and "READY_FOR_OWNER_APPROVAL" in assisted.stdout
    assert "(stated, NOT approved)" in assisted.stdout
    assert partial.returncode == 2 and "must be given together" in partial.stderr
    url = make_url(URL)
    blob = (result.stdout + result.stderr + assisted.stdout + out.read_text()).lower()
    for secret in ("sentinel", url.password, f"{url.username}@", url.host, f":{url.port}", "mysql+", "pymysql"):
        assert secret.lower() not in blob, secret
    report = json.loads(out.read_text())
    assert report["verdict"] == "BLOCKED" and report["conversion_preview"]["complete"] is True
