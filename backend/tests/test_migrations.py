"""
Alembic migration tests.

Each test runs Alembic in a subprocess against a throwaway SQLite database
inside a ``tempfile.TemporaryDirectory()``. HOME is overridden ONLY in that
subprocess's environment and points at the temporary directory, which holds
a test-only backend.env with a freshly generated random SECRET_KEY. The real
home directory, real environment files and real databases are never touched;
the context manager removes everything afterwards.
"""
import os
import secrets
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

import pytest
from sqlalchemy import create_engine

BACKEND_DIR = Path(__file__).resolve().parent.parent
HEAD = "0006_production_lot_foundation"


@contextmanager
def isolated_migration_env():
    with tempfile.TemporaryDirectory(prefix="wpms-migration-test-") as tmp:
        tmp_path = Path(tmp)
        db_path = tmp_path / "migration_test.db"
        env_dir = tmp_path / "Documents" / "Private" / "WPMS-LEO"
        env_dir.mkdir(parents=True)
        (env_dir / "backend.env").write_text(
            f"SECRET_KEY={secrets.token_hex(32)}\n"
            f"DATABASE_URL=sqlite:///{db_path}\n"
        )
        env = {
            k: v for k, v in os.environ.items()
            if k not in {"SECRET_KEY", "DATABASE_URL", "FLASK_ENV"}
        }
        env.update({"HOME": str(tmp_path), "FLASK_ENV": "development"})

        def alembic(*args, flask_env="development"):
            run_env = dict(env, FLASK_ENV=flask_env)
            return subprocess.run(
                [sys.executable, "-m", "alembic", *args],
                cwd=BACKEND_DIR, env=run_env, capture_output=True, text=True, timeout=120,
            )

        yield alembic, db_path, tmp_path


def query(db_path, sql, params=()):
    with sqlite3.connect(db_path) as conn:
        return conn.execute(sql, params).fetchall()


def execute(db_path, sql, params=()):
    with sqlite3.connect(db_path) as conn:
        conn.execute(sql, params)
        conn.commit()


def test_temporary_home_is_isolated():
    real_home = Path.home()
    with isolated_migration_env() as (_, db_path, tmp_path):
        assert tmp_path != real_home and real_home not in tmp_path.parents
        assert str(db_path).startswith(str(tmp_path))
    assert not tmp_path.exists()  # cleaned up by the context manager


def test_upgrade_to_head_creates_schema():
    with isolated_migration_env() as (alembic, db_path, _):
        result = alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        tables = {r[0] for r in query(db_path, "SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"users", "roles", "user_roles", "audit_logs", "customers", "machines"} <= tables
        assert query(db_path, "SELECT version_num FROM alembic_version") == [(HEAD,)]


def test_upgrade_preserves_existing_data_and_accepts_new_actions():
    with isolated_migration_env() as (alembic, db_path, _):
        assert alembic("upgrade", "0001_phase1_master_data").returncode == 0
        execute(db_path, "INSERT INTO customers (code, company_name, billing_address, payment_terms_days, "
                         "credit_limit, is_active) VALUES ('C-KEEP', 'Kept Ltd', 'Colombo', 30, 0, 1)")
        execute(db_path, "INSERT INTO audit_logs (entity_name, entity_id, action) VALUES ('customers', '1', 'INSERT')")

        result = alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr

        assert query(db_path, "SELECT code, company_name FROM customers") == [("C-KEEP", "Kept Ltd")]
        assert query(db_path, "SELECT entity_name, action FROM audit_logs") == [("customers", "INSERT")]
        for action in ("LOGIN_SUCCESS", "LOGIN_FAILED", "LOGOUT"):
            execute(db_path, "INSERT INTO audit_logs (entity_name, entity_id, action) VALUES ('auth', '1', ?)", (action,))
        assert len(query(db_path, "SELECT id FROM audit_logs")) == 4


def test_downgrade_refuses_when_auth_events_exist():
    with isolated_migration_env() as (alembic, db_path, _):
        assert alembic("upgrade", "head").returncode == 0
        execute(db_path, "INSERT INTO audit_logs (entity_name, entity_id, action) VALUES ('auth', '1', 'LOGIN_SUCCESS')")

        result = alembic("downgrade", "0001_phase1_master_data")
        assert result.returncode != 0
        assert "Cannot downgrade" in result.stderr
        assert query(db_path, "SELECT action FROM audit_logs") == [("LOGIN_SUCCESS",)]  # nothing deleted
        # 0003 downgrades cleanly first; 0002 then refuses, so we stop at 0002.
        assert query(db_path, "SELECT version_num FROM alembic_version") == [("0002_auth_audit_actions",)]


def test_downgrade_succeeds_when_safe():
    with isolated_migration_env() as (alembic, db_path, _):
        assert alembic("upgrade", "head").returncode == 0
        execute(db_path, "INSERT INTO audit_logs (entity_name, entity_id, action) VALUES ('customers', '1', 'UPDATE')")
        result = alembic("downgrade", "0001_phase1_master_data")
        assert result.returncode == 0, result.stderr
        assert query(db_path, "SELECT action FROM audit_logs") == [("UPDATE",)]
        assert query(db_path, "SELECT version_num FROM alembic_version") == [("0001_phase1_master_data",)]


@pytest.mark.parametrize("bad_env", ["staging", "prodution"])
def test_invalid_environment_rejected(bad_env):
    with isolated_migration_env() as (alembic, db_path, _):
        result = alembic("upgrade", "head", flask_env=bad_env)
        assert result.returncode != 0
        assert "Unknown environment" in result.stderr
        assert not db_path.exists()  # nothing was created


def test_missing_private_env_file_rejected():
    with isolated_migration_env() as (alembic, db_path, tmp_path):
        (tmp_path / "Documents" / "Private" / "WPMS-LEO" / "backend.env").unlink()
        result = alembic("upgrade", "head")
        assert result.returncode != 0
        assert "Private environment file not found" in result.stderr


def test_migrated_schema_matches_models():
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    import app.models  # noqa: F401
    from app.models.base import Base

    phase1_tables = {"users", "roles", "user_roles", "audit_logs", "customers", "garment_styles",
                     "customer_process_rates", "vendors", "chemical_items", "inventory_locations",
                     "process_definitions", "machines", "grns", "grn_items", "document_sequences",
                     "production_lots"}
    with isolated_migration_env() as (alembic, db_path, _):
        assert alembic("upgrade", "head").returncode == 0
        engine = create_engine(f"sqlite:///{db_path}")
        try:
            with engine.connect() as conn:
                diffs = compare_metadata(MigrationContext.configure(conn), Base.metadata)
        finally:
            engine.dispose()
    relevant = [
        d for d in diffs
        if isinstance(d, tuple) and d[0] not in ("add_table", "add_index", "remove_index")
        and any(t in str(d) for t in phase1_tables)
    ]
    relevant += [
        d for d in diffs
        if isinstance(d, list) and any(t in str(d) for t in phase1_tables)
    ]
    assert relevant == []


# ---------------------------------------------------------------------------
# 0003: users.must_change_password + password audit events
# ---------------------------------------------------------------------------

USER_ROW = ("INSERT INTO users (username, email, password_hash, full_name, is_active) "
            "VALUES ('existingadmin', 'admin@wpms.example', 'scrypt:fictional', 'Existing Admin', 1)")


def test_0003_preserves_existing_users_with_flag_false():
    with isolated_migration_env() as (alembic, db_path, _):
        assert alembic("upgrade", "0002_auth_audit_actions").returncode == 0
        execute(db_path, USER_ROW)
        execute(db_path, "INSERT INTO audit_logs (entity_name, entity_id, action) VALUES ('auth', '1', 'LOGIN_SUCCESS')")
        result = alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        assert query(db_path, "SELECT username, password_hash, is_active, must_change_password FROM users") == [
            ("existingadmin", "scrypt:fictional", 1, 0)
        ]
        assert query(db_path, "SELECT action FROM audit_logs") == [("LOGIN_SUCCESS",)]
        for action in ("PASSWORD_RESET", "PASSWORD_CHANGED"):
            execute(db_path, "INSERT INTO audit_logs (entity_name, entity_id, action) VALUES ('users', '1', ?)", (action,))


def test_0003_downgrade_refuses_while_temporary_passwords_exist():
    with isolated_migration_env() as (alembic, db_path, _):
        assert alembic("upgrade", "head").returncode == 0
        execute(db_path, USER_ROW)
        execute(db_path, "UPDATE users SET must_change_password = 1")
        result = alembic("downgrade", "0002_auth_audit_actions")
        assert result.returncode != 0 and "temporary password" in result.stderr
        assert query(db_path, "SELECT must_change_password FROM users") == [(1,)]
        # 0004 downgrades cleanly (no GRNs); 0003 then refuses and stays.
        assert query(db_path, "SELECT version_num FROM alembic_version") == [("0003_user_admin_password_flags",)]


def test_0003_downgrade_refuses_when_password_events_exist():
    with isolated_migration_env() as (alembic, db_path, _):
        assert alembic("upgrade", "head").returncode == 0
        execute(db_path, "INSERT INTO audit_logs (entity_name, entity_id, action) VALUES ('users', '1', 'PASSWORD_RESET')")
        result = alembic("downgrade", "0002_auth_audit_actions")
        assert result.returncode != 0 and "password event types" in result.stderr
        assert query(db_path, "SELECT action FROM audit_logs") == [("PASSWORD_RESET",)]


def test_0003_downgrade_when_safe_keeps_users():
    with isolated_migration_env() as (alembic, db_path, _):
        assert alembic("upgrade", "head").returncode == 0
        execute(db_path, USER_ROW)
        result = alembic("downgrade", "0002_auth_audit_actions")
        assert result.returncode == 0, result.stderr
        columns = [r[1] for r in query(db_path, "PRAGMA table_info(users)")]
        assert "must_change_password" not in columns
        assert query(db_path, "SELECT username, password_hash FROM users") == [("existingadmin", "scrypt:fictional")]
        assert query(db_path, "SELECT version_num FROM alembic_version") == [("0002_auth_audit_actions",)]


# ---------------------------------------------------------------------------
# 0004: garment style master + GRNs
# ---------------------------------------------------------------------------

CUSTOMER_ROW = ("INSERT INTO customers (id, code, company_name, billing_address, payment_terms_days, "
                "credit_limit, is_active) VALUES (1, 'CUST-A', 'Fictional Apparel', '1 Test Road', 30, 0, 1)")


def _style_row(style_id, code, customer_id=1):
    return ("INSERT INTO garment_styles (id, customer_id, style_code, style_description, garment_type, "
            f"standard_unit_weight_kg) VALUES ({style_id}, {customer_id}, '{code}', 'Fictional style', 'Jeans', 0.65)")


def test_0004_preserves_existing_styles_and_populates_key():
    with isolated_migration_env() as (alembic, db_path, _):
        assert alembic("upgrade", "0003_user_admin_password_flags").returncode == 0
        execute(db_path, CUSTOMER_ROW)
        execute(db_path, _style_row(1, "DNM-SLIM-501"))
        execute(db_path, _style_row(2, "abc  001"))
        result = alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        assert query(db_path, "SELECT id, style_code, style_code_key, is_active, style_description "
                              "FROM garment_styles ORDER BY id") == [
            (1, "DNM-SLIM-501", "DNM-SLIM-501", 1, "Fictional style"),
            (2, "abc  001", "ABC 001", 1, "Fictional style"),  # stored number untouched
        ]
        tables = {r[0] for r in query(db_path, "SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"grns", "grn_items", "document_sequences"} <= tables


def test_0004_refuses_when_existing_styles_collide():
    with isolated_migration_env() as (alembic, db_path, _):
        assert alembic("upgrade", "0003_user_admin_password_flags").returncode == 0
        execute(db_path, CUSTOMER_ROW)
        execute(db_path, _style_row(1, "ABC-001"))
        execute(db_path, _style_row(2, "abc-001"))
        result = alembic("upgrade", "head")
        assert result.returncode != 0
        assert "would become duplicates" in result.stderr and "nothing was changed" in result.stderr
        assert query(db_path, "SELECT version_num FROM alembic_version") == [("0003_user_admin_password_flags",)]
        columns = [r[1] for r in query(db_path, "PRAGMA table_info(garment_styles)")]
        assert "style_code_key" not in columns  # nothing changed
        assert len(query(db_path, "SELECT id FROM garment_styles")) == 2


def test_0004_new_style_key_is_unique_per_customer():
    import sqlite3
    with isolated_migration_env() as (alembic, db_path, _):
        assert alembic("upgrade", "head").returncode == 0
        execute(db_path, CUSTOMER_ROW)
        execute(db_path, "INSERT INTO garment_styles (customer_id, style_code, style_code_key, "
                         "standard_unit_weight_kg) VALUES (1, 'X-1', 'X-1', 0.65)")
        with pytest.raises(sqlite3.IntegrityError):
            execute(db_path, "INSERT INTO garment_styles (customer_id, style_code, style_code_key, "
                             "standard_unit_weight_kg) VALUES (1, 'x-1', 'X-1', 0.65)")


def test_0004_downgrade_refuses_when_grns_exist():
    with isolated_migration_env() as (alembic, db_path, _):
        assert alembic("upgrade", "head").returncode == 0
        execute(db_path, CUSTOMER_ROW)
        execute(db_path, USER_ROW)
        execute(db_path, "INSERT INTO grns (grn_number, customer_id, received_date, status, row_version, "
                         "created_by_id) VALUES ('GRN-2026-000001', 1, '2026-11-01', 'DRAFT', 1, 1)")
        result = alembic("downgrade", "0003_user_admin_password_flags")
        assert result.returncode != 0 and "goods received note" in result.stderr
        assert query(db_path, "SELECT grn_number FROM grns") == [("GRN-2026-000001",)]
        # 0005 (no paper numbers recorded) stepped back; 0004 refused and stayed.
        assert query(db_path, "SELECT version_num FROM alembic_version") == [("0004_garment_styles_grn",)]


def test_0004_downgrade_refuses_when_style_data_would_be_lost():
    with isolated_migration_env() as (alembic, db_path, _):
        assert alembic("upgrade", "head").returncode == 0
        execute(db_path, CUSTOMER_ROW)
        execute(db_path, "INSERT INTO garment_styles (customer_id, style_code, style_code_key, "
                         "standard_unit_weight_kg) VALUES (1, 'X-1', 'X-1', 0.65)")
        result = alembic("downgrade", "0003_user_admin_password_flags")
        assert result.returncode != 0 and "no description" in result.stderr
        assert query(db_path, "SELECT style_code FROM garment_styles") == [("X-1",)]


def test_0004_downgrade_when_safe_keeps_styles():
    with isolated_migration_env() as (alembic, db_path, _):
        assert alembic("upgrade", "0003_user_admin_password_flags").returncode == 0
        execute(db_path, CUSTOMER_ROW)
        execute(db_path, _style_row(1, "DNM-SLIM-501"))
        assert alembic("upgrade", "head").returncode == 0
        result = alembic("downgrade", "0003_user_admin_password_flags")
        assert result.returncode == 0, result.stderr
        columns = [r[1] for r in query(db_path, "PRAGMA table_info(garment_styles)")]
        assert "style_code_key" not in columns and "is_active" not in columns
        assert query(db_path, "SELECT id, style_code FROM garment_styles") == [(1, "DNM-SLIM-501")]
        tables = {r[0] for r in query(db_path, "SELECT name FROM sqlite_master WHERE type='table'")}
        assert not {"grns", "grn_items", "document_sequences"} & tables
        # And back up again.
        assert alembic("upgrade", "head").returncode == 0


def test_0004_resumes_after_an_interrupted_run():
    """MySQL commits each DDL statement on its own: if a run stops half way,
    re-running the upgrade must skip finished steps and complete the rest."""
    with isolated_migration_env() as (alembic, db_path, _):
        assert alembic("upgrade", "0003_user_admin_password_flags").returncode == 0
        execute(db_path, CUSTOMER_ROW)
        execute(db_path, _style_row(1, "dnm  501"))
        # Simulate a run that stopped after the first steps (version still 0003).
        execute(db_path, "ALTER TABLE garment_styles ADD COLUMN style_code_key VARCHAR(120)")
        execute(db_path, "ALTER TABLE garment_styles ADD COLUMN style_name VARCHAR(150)")
        execute(db_path, "CREATE TABLE document_sequences (sequence_name VARCHAR(30) NOT NULL, "
                         "period VARCHAR(10) NOT NULL, next_value INTEGER NOT NULL, "
                         "PRIMARY KEY (sequence_name, period))")
        result = alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        assert query(db_path, "SELECT style_code, style_code_key, is_active FROM garment_styles") == [
            ("dnm  501", "DNM 501", 1)]
        assert query(db_path, "SELECT version_num FROM alembic_version") == [(HEAD,)]
        tables = {r[0] for r in query(db_path, "SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"grns", "grn_items", "document_sequences"} <= tables


def test_0004_refuses_when_leftover_tables_hold_data():
    with isolated_migration_env() as (alembic, db_path, _):
        assert alembic("upgrade", "0003_user_admin_password_flags").returncode == 0
        execute(db_path, "CREATE TABLE document_sequences (sequence_name VARCHAR(30) NOT NULL, "
                         "period VARCHAR(10) NOT NULL, next_value INTEGER NOT NULL, "
                         "PRIMARY KEY (sequence_name, period))")
        execute(db_path, "INSERT INTO document_sequences VALUES ('GRN', '2026', 5)")
        result = alembic("upgrade", "head")
        assert result.returncode != 0 and "already exists and contains 1 row" in result.stderr
        columns = [r[1] for r in query(db_path, "PRAGMA table_info(garment_styles)")]
        assert "style_code_key" not in columns


# ---------------------------------------------------------------------------
# 0005: paper GRN reference
# ---------------------------------------------------------------------------

V4 = "0004_garment_styles_grn"
V5 = "0005_paper_grn_reference"
GRN_ROW = ("INSERT INTO grns (id, grn_number, customer_id, received_date, status, row_version, created_by_id"
           "{extra_cols}) VALUES ({id}, '{number}', 1, '2026-11-01', '{status}', 1, 1{extra_vals})")


def _grn(db_path, grn_id, number, status="DRAFT", paper=None):
    extra_cols = extra_vals = ""
    if status == "CONFIRMED":
        extra_cols, extra_vals = ", confirmed_by_id, confirmed_at", ", 1, '2026-11-02 10:00:00'"
    if paper is not None:
        extra_cols += ", paper_grn_number"
        extra_vals += f", '{paper}'"
    execute(db_path, GRN_ROW.format(id=grn_id, number=number, status=status,
                                    extra_cols=extra_cols, extra_vals=extra_vals))


def _seed_v4(alembic, db_path):
    assert alembic("upgrade", V4).returncode == 0
    execute(db_path, CUSTOMER_ROW)
    execute(db_path, USER_ROW)
    execute(db_path, "INSERT INTO garment_styles (id, customer_id, style_code, style_code_key, "
                     "standard_unit_weight_kg) VALUES (1, 1, 'DNM-1', 'DNM-1', 0.65)")
    _grn(db_path, 1, "GRN-2026-000001", "CONFIRMED")
    _grn(db_path, 2, "GRN-2026-000002", "DRAFT")
    execute(db_path, "INSERT INTO grn_items (grn_id, customer_id, style_id, received_qty) VALUES (1, 1, 1, 40)")


def test_0005_keeps_existing_grns_with_null_paper_number():
    with isolated_migration_env() as (alembic, db_path, _):
        _seed_v4(alembic, db_path)
        result = alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        assert query(db_path, "SELECT id, grn_number, status, paper_grn_number FROM grns ORDER BY id") == [
            (1, "GRN-2026-000001", "CONFIRMED", None),   # not fabricated, not copied
            (2, "GRN-2026-000002", "DRAFT", None),
        ]
        assert query(db_path, "SELECT grn_id, received_qty FROM grn_items") == [(1, 40)]
        assert query(db_path, "SELECT version_num FROM alembic_version") == [(HEAD,)]


def test_0005_paper_number_is_globally_unique_in_database():
    import sqlite3
    with isolated_migration_env() as (alembic, db_path, _):
        _seed_v4(alembic, db_path)
        assert alembic("upgrade", "head").returncode == 0
        execute(db_path, "UPDATE grns SET paper_grn_number = '000123' WHERE id = 1")
        with pytest.raises(sqlite3.IntegrityError):
            execute(db_path, "UPDATE grns SET paper_grn_number = '000123' WHERE id = 2")
        # Several legacy NULLs are allowed.
        _grn(db_path, 3, "GRN-2026-000003")
        assert len(query(db_path, "SELECT id FROM grns WHERE paper_grn_number IS NULL")) == 2


def test_0005_resumes_after_an_interrupted_run():
    with isolated_migration_env() as (alembic, db_path, _):
        _seed_v4(alembic, db_path)
        # Simulate a run that added the column but stopped before the constraint.
        execute(db_path, "ALTER TABLE grns ADD COLUMN paper_grn_number VARCHAR(50)")
        result = alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        assert query(db_path, "SELECT version_num FROM alembic_version") == [(HEAD,)]
        indexes = query(db_path, "SELECT sql FROM sqlite_master WHERE tbl_name = 'grns'")
        assert any("uq_grns_paper_grn_number" in (row[0] or "") for row in indexes)


def test_0005_resume_refuses_duplicates_typed_in_meanwhile():
    with isolated_migration_env() as (alembic, db_path, _):
        _seed_v4(alembic, db_path)
        execute(db_path, "ALTER TABLE grns ADD COLUMN paper_grn_number VARCHAR(50)")
        execute(db_path, "UPDATE grns SET paper_grn_number = '000777' WHERE id = 1")
        execute(db_path, "UPDATE grns SET paper_grn_number = '000777' WHERE id = 2")
        result = alembic("upgrade", "head")
        assert result.returncode != 0 and "duplicate paper GRN numbers" in result.stderr
        assert query(db_path, "SELECT version_num FROM alembic_version") == [(V4,)]


def test_0005_downgrade_refuses_when_paper_numbers_recorded():
    with isolated_migration_env() as (alembic, db_path, _):
        _seed_v4(alembic, db_path)
        assert alembic("upgrade", "head").returncode == 0
        execute(db_path, "UPDATE grns SET paper_grn_number = '000123' WHERE id = 2")
        result = alembic("downgrade", V4)
        assert result.returncode != 0 and "would be lost" in result.stderr
        assert query(db_path, "SELECT paper_grn_number FROM grns WHERE id = 2") == [("000123",)]
        # 0006 (no production lots) stepped back; 0005 refused and stayed.
        assert query(db_path, "SELECT version_num FROM alembic_version") == [(V5,)]


def test_0005_downgrade_when_safe_and_upgrade_again():
    with isolated_migration_env() as (alembic, db_path, _):
        _seed_v4(alembic, db_path)
        assert alembic("upgrade", "head").returncode == 0
        result = alembic("downgrade", V4)
        assert result.returncode == 0, result.stderr
        columns = [r[1] for r in query(db_path, "PRAGMA table_info(grns)")]
        assert "paper_grn_number" not in columns
        assert len(query(db_path, "SELECT id FROM grns")) == 2
        assert alembic("upgrade", "head").returncode == 0


# ---------------------------------------------------------------------------
# 0006: production lot foundation
# ---------------------------------------------------------------------------

LOT_ROW = ("INSERT INTO production_lots (id, lot_number, grn_item_id, planned_qty, status, row_version, "
           "created_by_id{cols}) VALUES ({id}, '{number}', {item}, {qty}, '{status}', 1, 1{vals})")


def execute_fk(db_path, sql):
    """Like execute(), with SQLite foreign-key enforcement switched on."""
    with sqlite3.connect(db_path) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute(sql)
        conn.commit()


def _lot(db_path, lot_id, number, item=1, qty=10, status="DRAFT", cancel=None):
    cols = vals = ""
    if cancel is not None:
        cols = ", cancelled_by_id, cancelled_at, cancel_reason"
        vals = f", 1, '2026-12-01 10:00:00', '{cancel}'"
    execute_fk(db_path, LOT_ROW.format(id=lot_id, number=number, item=item, qty=qty, status=status,
                                       cols=cols, vals=vals))


def _seed_v5(alembic, db_path):
    _seed_v4(alembic, db_path)
    assert alembic("upgrade", V5).returncode == 0
    execute(db_path, "UPDATE grns SET paper_grn_number = '000125' WHERE id = 1")


def test_0006_fresh_database_reaches_head():
    with isolated_migration_env() as (alembic, db_path, _):
        result = alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        assert query(db_path, "SELECT version_num FROM alembic_version") == [(HEAD,)]
        assert [r[1] for r in query(db_path, "PRAGMA table_info(production_lots)")] == [
            "id", "lot_number", "grn_item_id", "planned_qty", "lot_name", "customer_instructions", "remarks",
            "status", "row_version", "created_by_id", "updated_by_id", "cancelled_by_id", "cancelled_at",
            "cancel_reason", "created_at", "updated_at"]


def test_0006_upgrade_from_0005_preserves_grn_data():
    with isolated_migration_env() as (alembic, db_path, _):
        _seed_v5(alembic, db_path)
        before = query(db_path, "SELECT * FROM grns ORDER BY id"), query(db_path, "SELECT * FROM grn_items ORDER BY id")
        result = alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        after = query(db_path, "SELECT * FROM grns ORDER BY id"), query(db_path, "SELECT * FROM grn_items ORDER BY id")
        assert before == after
        assert query(db_path, "SELECT COUNT(*) FROM production_lots") == [(0,)]
        tables = {r[0] for r in query(db_path, "SELECT name FROM sqlite_master WHERE type='table'")}
        assert not {"production_batches", "batch_processes", "delivery_notes", "invoices"} & tables


def test_0006_constraints():
    import sqlite3
    with isolated_migration_env() as (alembic, db_path, _):
        _seed_v5(alembic, db_path)
        assert alembic("upgrade", "head").returncode == 0
        _lot(db_path, 1, "LOT-2026-000001", qty=30)
        bad = [
            lambda: _lot(db_path, 2, "LOT-2026-000001"),                         # duplicate number
            lambda: _lot(db_path, 3, "LOT-2026-000003", qty=0),                  # qty >= 1
            lambda: _lot(db_path, 4, "LOT-2026-000004", qty=1_000_001),          # qty <= max
            lambda: _lot(db_path, 5, "LOT-2026-000005", item=999),               # FK grn_items
            lambda: _lot(db_path, 6, "LOT-2026-000006", status="CANCELLED"),     # cancel metadata missing
            lambda: _lot(db_path, 7, "LOT-2026-000007", status="CANCELLED", cancel="  "),   # blank reason
            lambda: _lot(db_path, 8, "LOT-2026-000008", cancel="draft with reason"),        # draft + metadata
        ]
        for attempt in bad:
            with pytest.raises(sqlite3.IntegrityError):
                attempt()
        _lot(db_path, 9, "LOT-2026-000009", status="CANCELLED", cancel="Customer changed plan")
        with pytest.raises(sqlite3.IntegrityError):   # a referenced GRN item cannot be deleted
            execute_fk(db_path, "DELETE FROM grn_items WHERE id = 1")
        assert query(db_path, "SELECT COUNT(*) FROM production_lots") == [(2,)]


def test_0006_resumes_when_table_exists_with_matching_schema():
    with isolated_migration_env() as (alembic, db_path, _):
        _seed_v5(alembic, db_path)
        assert alembic("upgrade", "head").returncode == 0
        # Simulate an interrupted run: table created, indexes not yet, version still 0005.
        for name in ("ix_production_lots_item_status", "ix_production_lots_status_created"):
            execute(db_path, f"DROP INDEX {name}")
        execute(db_path, f"UPDATE alembic_version SET version_num = '{V5}'")
        result = alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        names = {r[0] for r in query(db_path, "SELECT name FROM sqlite_master WHERE type='index' "
                                              "AND tbl_name='production_lots'")}
        assert {"ix_production_lots_item_status", "ix_production_lots_status_created"} <= names
        assert query(db_path, "SELECT version_num FROM alembic_version") == [(HEAD,)]


def test_0006_refuses_incompatible_existing_table():
    with isolated_migration_env() as (alembic, db_path, _):
        _seed_v5(alembic, db_path)
        execute(db_path, "CREATE TABLE production_lots (id INTEGER PRIMARY KEY, lot_no VARCHAR(10), qty INTEGER)")
        execute(db_path, "INSERT INTO production_lots VALUES (1, 'OLD', 5)")
        result = alembic("upgrade", "head")
        assert result.returncode != 0
        assert "does not match the expected schema" in result.stderr and "nothing was changed" in result.stderr
        assert query(db_path, "SELECT version_num FROM alembic_version") == [(V5,)]
        assert query(db_path, "SELECT * FROM production_lots") == [(1, "OLD", 5)]


def test_0006_downgrade_refuses_when_lots_exist():
    with isolated_migration_env() as (alembic, db_path, _):
        _seed_v5(alembic, db_path)
        assert alembic("upgrade", "head").returncode == 0
        _lot(db_path, 1, "LOT-2026-000001")
        result = alembic("downgrade", V5)
        assert result.returncode != 0 and "would be destroyed" in result.stderr
        assert query(db_path, "SELECT lot_number FROM production_lots") == [("LOT-2026-000001",)]
        assert query(db_path, "SELECT version_num FROM alembic_version") == [(HEAD,)]


def test_0006_downgrade_when_empty_and_upgrade_again():
    with isolated_migration_env() as (alembic, db_path, _):
        _seed_v5(alembic, db_path)
        assert alembic("upgrade", "head").returncode == 0
        assert alembic("downgrade", V5).returncode == 0
        tables = {r[0] for r in query(db_path, "SELECT name FROM sqlite_master WHERE type='table'")}
        assert "production_lots" not in tables
        assert query(db_path, "SELECT paper_grn_number FROM grns WHERE id = 1") == [("000125",)]
        assert alembic("upgrade", "head").returncode == 0


# ---------------------------------------------------------------------------
# 0006 hardening: an existing production_lots table must match exactly
# ---------------------------------------------------------------------------

def _load_0006():
    import importlib.util
    path = BACKEND_DIR / "migrations" / "versions" / "0006_production_lot_foundation.py"
    spec = importlib.util.spec_from_file_location("migration_0006", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _lot_table_sql(db_path):
    table = query(db_path, "SELECT sql FROM sqlite_master WHERE type='table' AND name='production_lots'")[0][0]
    indexes = [r[0] for r in query(db_path, "SELECT sql FROM sqlite_master WHERE type='index' "
                                            "AND tbl_name='production_lots' AND sql IS NOT NULL")]
    return table, indexes


def _replace_lot_table(db_path, table_sql, index_sqls):
    with sqlite3.connect(db_path) as conn:
        conn.execute("DROP TABLE production_lots")
        conn.execute(table_sql)
        for sql in index_sqls:
            conn.execute(sql)
        conn.execute(f"UPDATE alembic_version SET version_num = '{V5}'")
        conn.commit()


def _snapshot(db_path):
    return (query(db_path, "SELECT type, name, sql FROM sqlite_master WHERE tbl_name='production_lots' ORDER BY name"),
            query(db_path, "SELECT * FROM production_lots ORDER BY id"),
            query(db_path, "SELECT version_num FROM alembic_version"))


# (id, replacements in the CREATE TABLE text, index changes, expected reason)
SQLITE_INCOMPATIBLE = [
    ("id-bigint", [("id INTEGER NOT NULL", "id BIGINT NOT NULL")], None, "id is declared BIGINT"),
    ("qty-bigint", [("planned_qty INTEGER NOT NULL", "planned_qty BIGINT NOT NULL")], None,
     "planned_qty is declared BIGINT"),
    ("row-version-unsigned", [("row_version INTEGER NOT NULL", "row_version INTEGER UNSIGNED NOT NULL")], None,
     "row_version is declared INTEGERUNSIGNED"),
    ("check-missing", [(", \n\tCONSTRAINT ck_production_lots_row_version CHECK (row_version >= 1)", "")], None,
     "CHECK constraint ck_production_lots_row_version is missing"),
    ("check-different", [("planned_qty >= 1 AND", "planned_qty >= 0 AND")], None,
     "CHECK constraint ck_production_lots_qty has a different expression"),
    ("check-renamed", [("ck_production_lots_qty", "ck_lots_qty")], None,
     "CHECK constraint ck_production_lots_qty is missing"),
    ("check-unnamed-extra", [("PRIMARY KEY (id)", "PRIMARY KEY (id), CHECK (planned_qty < 50)")], None,
     "unexpected unnamed CHECK"),
    ("fk-delete-cascade", [("REFERENCES grn_items (id) ON DELETE RESTRICT", "REFERENCES grn_items (id) ON DELETE CASCADE")],
     None, "grn_item_id has ON DELETE CASCADE"),
    ("fk-delete-set-null", [("FOREIGN KEY(updated_by_id) REFERENCES users (id) ON DELETE RESTRICT",
                             "FOREIGN KEY(updated_by_id) REFERENCES users (id) ON DELETE SET NULL")],
     None, "updated_by_id has ON DELETE SET NULL"),
    ("fk-update-cascade", [("FOREIGN KEY(created_by_id) REFERENCES users (id) ON DELETE RESTRICT",
                            "FOREIGN KEY(created_by_id) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE CASCADE")],
     None, "created_by_id has ON UPDATE CASCADE"),
    ("fk-wrong-column", [("REFERENCES grn_items (id)", "REFERENCES grn_items (grn_id)")], None,
     "grn_item_id references grn_items(grn_id), expected grn_items(id)"),
    ("fk-wrong-table", [("FOREIGN KEY(cancelled_by_id) REFERENCES users (id)", "FOREIGN KEY(cancelled_by_id) REFERENCES roles (id)")],
     None, "cancelled_by_id references roles(id)"),
    ("fk-deferrable", [("REFERENCES grn_items (id) ON DELETE RESTRICT",
                        "REFERENCES grn_items (id) ON DELETE RESTRICT DEFERRABLE INITIALLY DEFERRED")],
     None, "is DEFERRABLE"),
    ("unique-columns", [("UNIQUE (lot_number)", "UNIQUE (lot_number, grn_item_id)")], None,
     "uq_production_lots_lot_number is UNIQUE on (lot_number, grn_item_id)"),
    ("unique-missing", [(", \n\tCONSTRAINT uq_production_lots_lot_number UNIQUE (lot_number)", "")], None,
     "unique constraint uq_production_lots_lot_number is missing"),
    ("index-columns", [], ("ix_production_lots_status_created",
                           "CREATE INDEX ix_production_lots_status_created ON production_lots (created_at, status)"),
     "index ix_production_lots_status_created is on (created_at, status)"),
    ("index-unique", [], ("ix_production_lots_updated_by_id",
                          "CREATE UNIQUE INDEX ix_production_lots_updated_by_id ON production_lots (updated_by_id)"),
     "index ix_production_lots_updated_by_id is UNIQUE"),
    ("index-partial", [], ("ix_production_lots_item_status",
                           "CREATE INDEX ix_production_lots_item_status ON production_lots (grn_item_id, status) "
                           "WHERE status = 'DRAFT'"),
     "ix_production_lots_item_status is on (grn_item_id, status) (prefix/partial/expression)"),
    ("index-extra-unique", [], (None, "CREATE UNIQUE INDEX ix_extra ON production_lots (lot_name)"),
     "unexpected unique index ix_extra"),
    ("enum-representation", [("status VARCHAR(9) NOT NULL", "status VARCHAR(20) NOT NULL")], None,
     "status is declared VARCHAR(20), expected VARCHAR(9)"),
    ("pk-composite", [("PRIMARY KEY (id)", "PRIMARY KEY (id, lot_number)")], None,
     "primary key is (id, lot_number), expected (id)"),
    ("without-rowid", [("CREATE TABLE production_lots (", "CREATE TABLE production_lots ("), ("\n)", "\n) WITHOUT ROWID")],
     None, "WITHOUT ROWID"),
    ("nullability", [("lot_name VARCHAR(150),", "lot_name VARCHAR(150) NOT NULL,")], None,
     "lot_name does not allow NULL"),
    ("default-missing", [("created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL", "created_at DATETIME NOT NULL")],
     None, "created_at default is no default, expected CURRENT_TIMESTAMP"),
    ("default-unexpected", [("row_version INTEGER NOT NULL", "row_version INTEGER DEFAULT 5 NOT NULL")], None,
     "row_version default is 5"),
    ("extra-column", [("PRIMARY KEY (id)", "legacy_code VARCHAR(10), PRIMARY KEY (id)")], None,
     "unexpected columns: legacy_code"),
]


@pytest.mark.parametrize("case", SQLITE_INCOMPATIBLE, ids=[c[0] for c in SQLITE_INCOMPATIBLE])
def test_0006_rejects_incompatible_existing_table_sqlite(case):
    _, replacements, index_change, reason = case
    with isolated_migration_env() as (alembic, db_path, _):
        _seed_v5(alembic, db_path)
        assert alembic("upgrade", "head").returncode == 0
        table_sql, index_sqls = _lot_table_sql(db_path)
        for old, new in replacements:
            assert old in table_sql, old
            table_sql = table_sql.replace(old, new)
        if index_change:
            name, sql = index_change
            index_sqls = [s for s in index_sqls if name is None or f"INDEX {name} " not in s] + [sql]
        _replace_lot_table(db_path, table_sql, index_sqls)
        # A lot already in the incompatible table must survive untouched.
        execute(db_path, "INSERT INTO production_lots (id, lot_number, grn_item_id, planned_qty, lot_name, status, "
                         "row_version, created_by_id, created_at, updated_at) VALUES (7, 'LOT-OLD-1', 1, 10, 'kept', "
                         "'DRAFT', 1, 1, '2026-12-01 09:00:00', '2026-12-01 09:00:00')")
        before = _snapshot(db_path)
        result = alembic("upgrade", "head")
        assert result.returncode != 0
        assert "nothing was changed" in result.stderr and "does not match the expected schema" in result.stderr
        assert reason in result.stderr, result.stderr[-1500:]
        assert _snapshot(db_path) == before          # no DDL, no data change, still 0005


def test_0006_accepts_equivalent_formatting_sqlite():
    """Different but equivalent spelling of the same schema is accepted."""
    with isolated_migration_env() as (alembic, db_path, _):
        _seed_v5(alembic, db_path)
        assert alembic("upgrade", "head").returncode == 0
        table_sql, _ = _lot_table_sql(db_path)
        table_sql = (table_sql
                     .replace("CHECK (planned_qty >= 1 AND planned_qty <= 1000000)",
                              'check ((1 <= "planned_qty") and ("planned_qty" <= 1000000))')
                     .replace("TRIM(cancel_reason) <> ''", "trim(cancel_reason) != ''")
                     .replace("(status = 'DRAFT' AND cancelled_by_id IS NULL",
                              "('DRAFT' = status and cancelled_by_id is null")
                     .replace("REFERENCES users (id) ON DELETE RESTRICT",
                              "REFERENCES users (id) ON DELETE NO ACTION ON UPDATE RESTRICT")
                     .replace("id INTEGER NOT NULL", "id integer NOT NULL"))
        _replace_lot_table(db_path, table_sql, [])            # also: interrupted before the indexes
        execute(db_path, "INSERT INTO production_lots (id, lot_number, grn_item_id, planned_qty, status, "
                         "row_version, created_by_id) VALUES (3, 'LOT-2026-000003', 1, 5, 'DRAFT', 1, 1)")
        result = alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        assert query(db_path, "SELECT version_num FROM alembic_version") == [(HEAD,)]
        assert query(db_path, "SELECT lot_number FROM production_lots") == [("LOT-2026-000003",)]


def test_0006_resumes_after_table_created_without_any_index():
    with isolated_migration_env() as (alembic, db_path, _):
        _seed_v5(alembic, db_path)
        assert alembic("upgrade", "head").returncode == 0
        table_sql, _ = _lot_table_sql(db_path)
        _replace_lot_table(db_path, table_sql, [])
        _lot(db_path, 1, "LOT-2026-000001", qty=12)
        result = alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        names = {r[0] for r in query(db_path, "SELECT name FROM sqlite_master WHERE type='index' "
                                              "AND tbl_name='production_lots' AND sql IS NOT NULL")}
        assert names == {n for n, _ in _load_0006().INDEXES}
        assert query(db_path, "SELECT lot_number, planned_qty FROM production_lots") == [("LOT-2026-000001", 12)]
        assert query(db_path, "SELECT version_num FROM alembic_version") == [(HEAD,)]


def test_0006_check_expression_normaliser():
    m = _load_0006()
    expected = m.EXPECTED_CHECK_TREES
    mysql_8 = (r"(((`status` = _utf8mb4\'DRAFT\') and (`cancelled_by_id` is null) and (`cancelled_at` is null) "
               r"and (`cancel_reason` is null)) or ((`status` = _utf8mb4\'CANCELLED\') and (`cancelled_by_id` is "
               r"not null) and (`cancelled_at` is not null) and (`cancel_reason` is not null) and "
               r"(trim(`cancel_reason`) <> _utf8mb4\'\')))")
    mariadb = ("`status` = 'DRAFT' and `cancelled_by_id` is null and `cancelled_at` is null and `cancel_reason` "
               "is null or `status` = 'CANCELLED' and `cancelled_by_id` is not null and `cancelled_at` is not null "
               "and `cancel_reason` is not null and trim(`cancel_reason`) <> ''")
    assert m.normalise_expression(mysql_8) == expected["ck_production_lots_cancellation"]
    assert m.normalise_expression(mariadb) == expected["ck_production_lots_cancellation"]
    assert m.normalise_expression("((`planned_qty` >= 1) and (`planned_qty` <= 1000000))") == expected["ck_production_lots_qty"]
    assert m.normalise_expression("1 <= planned_qty AND 1000000 >= planned_qty") == expected["ck_production_lots_qty"]
    # Semantics still matter: precedence, operators, literals, columns.
    assert m.normalise_expression("a = 1 and (b is null or c is null)") != m.normalise_expression("a = 1 and b is null or c is null")
    assert m.normalise_expression("planned_qty > 1 AND planned_qty <= 1000000") != expected["ck_production_lots_qty"]
    assert m.normalise_expression("row_version >= 1 OR row_version IS NULL") != expected["ck_production_lots_row_version"]
    assert m.normalise_expression("status = 'draft'") != m.normalise_expression("status = 'DRAFT'")
    assert m.normalise_expression("row_version BETWEEN 1 AND 5") is None       # unparseable never matches


def test_0006_rejects_wrong_referenced_key_type_before_any_change():
    with isolated_migration_env() as (alembic, db_path, _):
        _seed_v5(alembic, db_path)
        table = query(db_path, "SELECT sql FROM sqlite_master WHERE type='table' AND name='grn_items'")[0][0]
        indexes = [r[0] for r in query(db_path, "SELECT sql FROM sqlite_master WHERE type='index' "
                                                "AND tbl_name='grn_items' AND sql IS NOT NULL")]
        rows = query(db_path, "SELECT * FROM grn_items")
        assert "id INTEGER NOT NULL" in table
        with sqlite3.connect(db_path) as conn:
            conn.execute("DROP TABLE grn_items")
            conn.execute(table.replace("id INTEGER NOT NULL", "id BIGINT NOT NULL", 1))
            for sql in indexes:
                conn.execute(sql)
            conn.executemany(f"INSERT INTO grn_items VALUES ({', '.join('?' * len(rows[0]))})", rows)
            conn.commit()
        result = alembic("upgrade", "head")
        assert result.returncode != 0 and "nothing was changed" in result.stderr
        assert "grn_items.id has type ('bigint',), expected ('integer',)" in result.stderr
        assert query(db_path, "SELECT name FROM sqlite_master WHERE name='production_lots'") == []
        assert query(db_path, "SELECT version_num FROM alembic_version") == [(V5,)]
        assert query(db_path, "SELECT * FROM grn_items") == rows
