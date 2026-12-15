"""
Migration 0006 schema verification on a real MySQL / MariaDB server (opt-in).

    WPMS_TEST_MIGRATION_MYSQL_URL=mysql+pymysql://user:pw@127.0.0.1:3306/<name>_test

The database name MUST end in "_test" and SELECT DATABASE() must confirm it:
every table in that database is dropped and recreated by these tests.
Without the variable every test here is reported as SKIPPED (never passed).

Alembic runs in a subprocess with a temporary HOME (no private environment
file is read) using the migration-only override, so the same code path as a
real upgrade is exercised. Each incompatible case starts from the state an
interrupted 0006 run leaves (table created, named indexes not yet), breaks
one property with DDL, stores a lot, and asserts the upgrade refuses before
any change: SHOW CREATE TABLE, the rows and alembic_version are identical.
"""
import importlib.util
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

BACKEND_DIR = Path(__file__).resolve().parent.parent
URL = os.getenv("WPMS_TEST_MIGRATION_MYSQL_URL")
pytestmark = pytest.mark.skipif(not URL, reason="set WPMS_TEST_MIGRATION_MYSQL_URL to a dedicated *_test database")
V5 = "0005_paper_grn_reference"
HEAD = "0006_production_lot_foundation"


def _load_0006():
    path = BACKEND_DIR / "migrations" / "versions" / "0006_production_lot_foundation.py"
    spec = importlib.util.spec_from_file_location("migration_0006_mysql", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


M6 = _load_0006()


def _alembic(*args):
    url = make_url(URL)
    with tempfile.TemporaryDirectory(prefix="wpms-mysql-migration-") as tmp:
        env = {k: v for k, v in os.environ.items()
               if k not in {"DATABASE_URL", "SECRET_KEY", "WPMS_TEST_MIGRATION_MYSQL_URL"}}
        env.update(HOME=tmp, FLASK_ENV="production", ALEMBIC_EXPECTED_DATABASE=url.database,
                   ALEMBIC_DATABASE_URL=URL)
        return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND_DIR, env=env,
                              capture_output=True, text=True, timeout=300)


@pytest.fixture(scope="module")
def engine():
    url = make_url(URL)
    if url.get_backend_name() != "mysql" or not (url.database or "").endswith("_test"):
        pytest.fail("WPMS_TEST_MIGRATION_MYSQL_URL must be a MySQL URL whose database name ends in '_test'")
    eng = create_engine(url)
    with eng.begin() as c:
        current = c.execute(text("SELECT DATABASE()")).scalar()
        if current != url.database or not current.endswith("_test"):
            pytest.fail(f"connected database {current!r} is not the dedicated *_test database")
        c.exec_driver_sql("SET FOREIGN_KEY_CHECKS = 0")
        for (name,) in c.execute(text("SELECT TABLE_NAME FROM information_schema.TABLES "
                                      "WHERE TABLE_SCHEMA = DATABASE()")).fetchall():
            c.exec_driver_sql(f"DROP TABLE `{name}`")
        c.exec_driver_sql("SET FOREIGN_KEY_CHECKS = 1")
    result = _alembic("upgrade", V5)
    assert result.returncode == 0, result.stderr[-2000:]
    with eng.begin() as c:
        c.exec_driver_sql("INSERT INTO customers (id, code, company_name, billing_address, payment_terms_days, "
                          "credit_limit, is_active) VALUES (1, 'MT-A', 'Migration Test', '1 Rd', 30, 0, 1)")
        c.exec_driver_sql("INSERT INTO users (id, username, email, password_hash, full_name, is_active, "
                          "must_change_password) VALUES (1, 'mt', 'mt@example.test', 'x', 'MT', 1, 0)")
        c.exec_driver_sql("INSERT INTO garment_styles (id, customer_id, style_code, style_code_key, "
                          "standard_unit_weight_kg) VALUES (101, 1, 'MT-STYLE', 'MT-STYLE', 0.6)")
        c.exec_driver_sql("INSERT INTO grns (id, grn_number, customer_id, received_date, status, row_version, "
                          "created_by_id, confirmed_by_id, confirmed_at) VALUES (1, 'GRN-2026-000001', 1, "
                          "'2026-11-20', 'CONFIRMED', 2, 1, 1, '2026-11-20 10:00:00')")
        c.exec_driver_sql("INSERT INTO grn_items (id, grn_id, customer_id, style_id, received_qty) "
                          "VALUES (1, 1, 1, 101, 40)")
    yield eng
    with eng.begin() as c:
        c.exec_driver_sql("SET FOREIGN_KEY_CHECKS = 0")
        for (name,) in c.execute(text("SELECT TABLE_NAME FROM information_schema.TABLES "
                                      "WHERE TABLE_SCHEMA = DATABASE()")).fetchall():
            c.exec_driver_sql(f"DROP TABLE `{name}`")
    eng.dispose()


@pytest.fixture
def interrupted(engine):
    """production_lots as an interrupted 0006 run leaves it; alembic_version at 0005."""
    with engine.begin() as c:
        c.exec_driver_sql("DROP TABLE IF EXISTS production_lots")
        c.exec_driver_sql(f"UPDATE alembic_version SET version_num = '{V5}'")
        with Operations.context(MigrationContext.configure(c)):
            M6._create_table()
    return engine


def _is_mariadb(engine):
    with engine.connect() as c:
        return "mariadb" in c.execute(text("SELECT VERSION()")).scalar().lower()


def _fk_name(c, column):
    return c.execute(text(
        "SELECT CONSTRAINT_NAME FROM information_schema.KEY_COLUMN_USAGE WHERE TABLE_SCHEMA = DATABASE() "
        "AND TABLE_NAME = 'production_lots' AND COLUMN_NAME = :c AND REFERENCED_TABLE_NAME IS NOT NULL"),
        {"c": column}).scalar()


def _store_lot(c):
    c.exec_driver_sql("INSERT INTO production_lots (id, lot_number, grn_item_id, planned_qty, lot_name, status, "
                      "row_version, created_by_id, created_at, updated_at) VALUES (7, 'LOT-OLD-1', 1, 10, 'kept', "
                      "'DRAFT', 1, 1, '2026-12-01 09:00:00', '2026-12-01 09:00:00')")


def _snapshot(engine):
    with engine.connect() as c:
        return (c.exec_driver_sql("SHOW CREATE TABLE production_lots").fetchone()[1],
                c.exec_driver_sql("SELECT * FROM production_lots ORDER BY id").fetchall(),
                c.exec_driver_sql("SELECT version_num FROM alembic_version").fetchall())


# (id, DDL statements — {fk:<column>} expands to that column's FK name — expected reason, mysql_only)
INCOMPATIBLE = [
    ("id-int", ["ALTER TABLE production_lots MODIFY id INT NOT NULL AUTO_INCREMENT"],
     "id is INT, expected signed BIGINT", False),
    ("id-unsigned", ["ALTER TABLE production_lots MODIFY id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT"],
     "id is BIGINT UNSIGNED, expected signed BIGINT", False),
    ("qty-bigint", ["ALTER TABLE production_lots MODIFY planned_qty BIGINT NOT NULL"],
     "planned_qty is BIGINT, expected signed INT", False),
    ("qty-smallint", ["ALTER TABLE production_lots MODIFY planned_qty SMALLINT NOT NULL"],
     "planned_qty is SMALLINT, expected signed INT", False),
    ("row-version-unsigned", ["ALTER TABLE production_lots MODIFY row_version INT UNSIGNED NOT NULL"],
     "row_version is INT UNSIGNED, expected signed INT", False),
    ("created-by-bigint", ["ALTER TABLE production_lots DROP FOREIGN KEY {fk:created_by_id}",
                           "ALTER TABLE production_lots MODIFY created_by_id BIGINT NOT NULL"],
     "created_by_id is BIGINT, expected signed INT", False),
    ("check-missing", ["ALTER TABLE production_lots DROP CONSTRAINT ck_production_lots_row_version"],
     "CHECK constraint ck_production_lots_row_version is missing", False),
    ("check-different", ["ALTER TABLE production_lots DROP CONSTRAINT ck_production_lots_qty",
                         "ALTER TABLE production_lots ADD CONSTRAINT ck_production_lots_qty "
                         "CHECK (planned_qty >= 0 AND planned_qty <= 1000000)"],
     "CHECK constraint ck_production_lots_qty has a different expression", False),
    ("check-cancellation-weakened", ["ALTER TABLE production_lots DROP CONSTRAINT ck_production_lots_cancellation",
                                     "ALTER TABLE production_lots ADD CONSTRAINT ck_production_lots_cancellation "
                                     "CHECK (status = 'DRAFT' OR status = 'CANCELLED')"],
     "CHECK constraint ck_production_lots_cancellation has a different expression", False),
    ("check-extra", ["ALTER TABLE production_lots ADD CONSTRAINT ck_extra CHECK (planned_qty < 50)"],
     "unexpected CHECK constraint ck_extra", False),
    ("check-not-enforced", ["ALTER TABLE production_lots ALTER CHECK ck_production_lots_qty NOT ENFORCED"],
     "CHECK constraint ck_production_lots_qty is NOT ENFORCED", True),
    ("fk-delete-cascade", ["ALTER TABLE production_lots DROP FOREIGN KEY {fk:grn_item_id}",
                           "ALTER TABLE production_lots ADD CONSTRAINT fk_lot_item FOREIGN KEY (grn_item_id) "
                           "REFERENCES grn_items (id) ON DELETE CASCADE"],
     "grn_item_id has ON DELETE CASCADE", False),
    ("fk-delete-set-null", ["ALTER TABLE production_lots DROP FOREIGN KEY {fk:updated_by_id}",
                            "ALTER TABLE production_lots ADD CONSTRAINT fk_lot_upd FOREIGN KEY (updated_by_id) "
                            "REFERENCES users (id) ON DELETE SET NULL"],
     "updated_by_id has ON DELETE SET NULL", False),
    ("fk-update-cascade", ["ALTER TABLE production_lots DROP FOREIGN KEY {fk:created_by_id}",
                           "ALTER TABLE production_lots ADD CONSTRAINT fk_lot_crt FOREIGN KEY (created_by_id) "
                           "REFERENCES users (id) ON DELETE RESTRICT ON UPDATE CASCADE"],
     "created_by_id has ON UPDATE CASCADE", False),
    ("fk-wrong-column", ["ALTER TABLE production_lots DROP FOREIGN KEY {fk:grn_item_id}",
                         "ALTER TABLE production_lots ADD CONSTRAINT fk_lot_item FOREIGN KEY (grn_item_id) "
                         "REFERENCES grn_items (grn_id) ON DELETE RESTRICT"],
     "grn_item_id references grn_items(grn_id), expected grn_items(id)", False),
    ("fk-missing", ["ALTER TABLE production_lots DROP FOREIGN KEY {fk:cancelled_by_id}"],
     "foreign key cancelled_by_id -> users.id is missing", False),
    ("unique-columns", ["ALTER TABLE production_lots DROP INDEX uq_production_lots_lot_number, "
                        "ADD UNIQUE KEY uq_production_lots_lot_number (lot_number, grn_item_id)"],
     "uq_production_lots_lot_number is UNIQUE on (lot_number, grn_item_id)", False),
    ("unique-prefix", ["ALTER TABLE production_lots DROP INDEX uq_production_lots_lot_number, "
                       "ADD UNIQUE KEY uq_production_lots_lot_number (lot_number(8))"],
     "(prefix/partial/expression)", False),
    ("unique-not-unique", ["ALTER TABLE production_lots DROP INDEX uq_production_lots_lot_number, "
                           "ADD KEY uq_production_lots_lot_number (lot_number)"],
     "uq_production_lots_lot_number is NOT UNIQUE on (lot_number)", False),
    ("index-columns", ["CREATE INDEX ix_production_lots_status_created ON production_lots (created_at, status)"],
     "index ix_production_lots_status_created is on (created_at, status)", False),
    ("index-unique", ["CREATE UNIQUE INDEX ix_production_lots_updated_by_id ON production_lots (updated_by_id)"],
     "index ix_production_lots_updated_by_id is UNIQUE", False),
    ("index-extra", ["CREATE INDEX ix_extra ON production_lots (lot_name)"],
     "unexpected index ix_extra on (lot_name)", False),
    ("enum-extra-value", ["ALTER TABLE production_lots MODIFY status ENUM('DRAFT','CANCELLED','RELEASED') NOT NULL"],
     "status is enum['DRAFT', 'CANCELLED', 'RELEASED'], expected ENUM['DRAFT', 'CANCELLED']", False),
    ("enum-order", ["ALTER TABLE production_lots MODIFY status ENUM('CANCELLED','DRAFT') NOT NULL"],
     "status is enum['CANCELLED', 'DRAFT']", False),
    ("enum-as-varchar", ["ALTER TABLE production_lots MODIFY status VARCHAR(9) NOT NULL"],
     "status is varchar, expected ENUM['DRAFT', 'CANCELLED']", False),
    ("pk-composite", ["ALTER TABLE production_lots DROP PRIMARY KEY, ADD PRIMARY KEY (id, lot_number)"],
     "primary key is (id, lot_number), expected (id)", False),
    ("not-auto-increment", ["ALTER TABLE production_lots MODIFY id BIGINT NOT NULL"],
     "id is not auto-increment", False),
    ("nullability", ["ALTER TABLE production_lots MODIFY lot_name VARCHAR(150) NOT NULL"],
     "lot_name does not allow NULL", False),
    ("default-missing", ["ALTER TABLE production_lots MODIFY created_at DATETIME NOT NULL"],
     "created_at default is no default, expected CURRENT_TIMESTAMP", False),
    ("on-update", ["ALTER TABLE production_lots MODIFY created_at DATETIME NOT NULL "
                   "DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP"],
     "created_at has ON UPDATE behaviour", False),
    ("datetime-precision", ["ALTER TABLE production_lots MODIFY updated_at DATETIME(6) NOT NULL "
                            "DEFAULT CURRENT_TIMESTAMP(6)"],
     "updated_at is datetime(6), expected DATETIME", False),
    ("timestamp-type", ["ALTER TABLE production_lots MODIFY updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP"],
     "updated_at is timestamp", False),
    ("varchar-length", ["ALTER TABLE production_lots MODIFY lot_number VARCHAR(40) NOT NULL"],
     "lot_number is varchar(40), expected varchar(20)", False),
    ("column-collation", ["ALTER TABLE production_lots MODIFY lot_name VARCHAR(150) "
                          "CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NULL"],
     "lot_name has collation utf8mb4_bin", False),
    ("extra-column", ["ALTER TABLE production_lots ADD COLUMN legacy_code VARCHAR(10) NULL"],
     "unexpected columns: legacy_code", False),
    ("engine-myisam-blocked", ["ALTER TABLE production_lots DROP FOREIGN KEY {fk:grn_item_id}",
                               "ALTER TABLE production_lots DROP FOREIGN KEY {fk:created_by_id}",
                               "ALTER TABLE production_lots DROP FOREIGN KEY {fk:updated_by_id}",
                               "ALTER TABLE production_lots DROP FOREIGN KEY {fk:cancelled_by_id}",
                               "ALTER TABLE production_lots ENGINE = MyISAM"],
     "storage engine is MyISAM, expected InnoDB", False),
]


@pytest.mark.parametrize("case", INCOMPATIBLE, ids=[c[0] for c in INCOMPATIBLE])
def test_0006_rejects_incompatible_existing_table(interrupted, case):
    _, statements, reason, mysql_only = case
    engine = interrupted
    if mysql_only and _is_mariadb(engine):
        pytest.skip("MariaDB has no NOT ENFORCED CHECK constraints")
    with engine.begin() as c:
        for sql in statements:
            if "{fk:" in sql:
                column = sql.split("{fk:")[1].split("}")[0]
                sql = sql.replace("{fk:" + column + "}", f"`{_fk_name(c, column)}`")
            c.exec_driver_sql(sql)
        _store_lot(c)
    before = _snapshot(engine)
    result = _alembic("upgrade", "head")
    assert result.returncode != 0
    assert "nothing was changed" in result.stderr and "does not match the expected schema" in result.stderr
    assert reason in result.stderr, result.stderr[-2000:]
    assert _snapshot(engine) == before


def test_0006_resumes_interrupted_run_and_keeps_lots(interrupted):
    engine = interrupted
    with engine.begin() as c:
        c.exec_driver_sql("CREATE INDEX ix_production_lots_item_status ON production_lots (grn_item_id, status)")
        _store_lot(c)
    result = _alembic("upgrade", "head")
    assert result.returncode == 0, result.stderr[-2000:]
    with engine.connect() as c:
        assert c.exec_driver_sql("SELECT version_num FROM alembic_version").scalar() == HEAD
        assert c.exec_driver_sql("SELECT lot_number, planned_qty FROM production_lots").fetchall() == [("LOT-OLD-1", 10)]
        names = {r[0] for r in c.exec_driver_sql(
            "SELECT DISTINCT INDEX_NAME FROM information_schema.STATISTICS WHERE TABLE_SCHEMA = DATABASE() "
            "AND TABLE_NAME = 'production_lots'").fetchall()}
    assert {n for n, _ in M6.INDEXES} <= names


def test_0006_accepts_equivalent_spelling(interrupted):
    """Mirrored comparisons and explicit ON UPDATE RESTRICT are equivalent and accepted."""
    engine = interrupted
    with engine.begin() as c:
        c.exec_driver_sql("ALTER TABLE production_lots DROP CONSTRAINT ck_production_lots_qty")
        c.exec_driver_sql("ALTER TABLE production_lots ADD CONSTRAINT ck_production_lots_qty "
                          "CHECK ((1 <= planned_qty) AND (1000000 >= planned_qty))")
        c.exec_driver_sql(f"ALTER TABLE production_lots DROP FOREIGN KEY `{_fk_name(c, 'updated_by_id')}`")
        c.exec_driver_sql("ALTER TABLE production_lots ADD CONSTRAINT fk_lot_upd FOREIGN KEY (updated_by_id) "
                          "REFERENCES users (id) ON DELETE NO ACTION ON UPDATE RESTRICT")
    result = _alembic("upgrade", "head")
    assert result.returncode == 0, result.stderr[-2000:]


def test_0006_fresh_upgrade_verifies_and_enforces(engine):
    with engine.begin() as c:
        c.exec_driver_sql("DROP TABLE IF EXISTS production_lots")
        c.exec_driver_sql(f"UPDATE alembic_version SET version_num = '{V5}'")
    result = _alembic("upgrade", "head")
    assert result.returncode == 0, result.stderr[-2000:]
    bad = [
        "(1, 'LOT-A', 1, 0, 'DRAFT', 1, 1, NULL, NULL, NULL)",              # qty < 1
        "(2, 'LOT-B', 1, 1000001, 'DRAFT', 1, 1, NULL, NULL, NULL)",        # qty > max
        "(3, 'LOT-C', 1, 5, 'DRAFT', 0, 1, NULL, NULL, NULL)",              # row_version < 1
        "(4, 'LOT-D', 1, 5, 'CANCELLED', 1, 1, NULL, NULL, NULL)",          # cancel metadata missing
        "(5, 'LOT-E', 1, 5, 'CANCELLED', 1, 1, 1, '2026-12-01', '   ')",    # blank reason
        "(6, 'LOT-F', 1, 5, 'DRAFT', 1, 1, 1, '2026-12-01', 'reason')",     # draft with metadata
        "(7, 'LOT-G', 999, 5, 'DRAFT', 1, 1, NULL, NULL, NULL)",            # FK grn_items
        "(8, 'LOT-H', 1, 5, 'RELEASED', 1, 1, NULL, NULL, NULL)",           # not an ENUM value
    ]
    cols = "(id, lot_number, grn_item_id, planned_qty, status, row_version, created_by_id, " \
           "cancelled_by_id, cancelled_at, cancel_reason)"
    with engine.connect() as c:
        c.exec_driver_sql("SET SESSION sql_mode = 'STRICT_ALL_TABLES'")
        for values in bad:
            with pytest.raises(Exception):
                c.exec_driver_sql(f"INSERT INTO production_lots {cols} VALUES {values}")
            c.rollback()
        c.exec_driver_sql(f"INSERT INTO production_lots {cols} VALUES (9, 'LOT-OK', 1, 5, 'DRAFT', 1, 1, NULL, NULL, NULL)")
        with pytest.raises(Exception):
            c.exec_driver_sql(f"INSERT INTO production_lots {cols} VALUES (10, 'LOT-OK', 1, 5, 'DRAFT', 1, 1, NULL, NULL, NULL)")
        c.rollback()
    assert _alembic("downgrade", V5).returncode == 0


def test_0006_rejects_wrong_referenced_key_type_before_any_change(engine):
    with engine.begin() as c:
        c.exec_driver_sql("DROP TABLE IF EXISTS production_lots")
        c.exec_driver_sql(f"UPDATE alembic_version SET version_num = '{V5}'")
        c.exec_driver_sql("ALTER TABLE grn_items MODIFY id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT")
    try:
        result = _alembic("upgrade", "head")
        assert result.returncode != 0 and "nothing was changed" in result.stderr
        assert "grn_items.id has type ('bigint', True, False), expected ('bigint', False, False)" in result.stderr
        with engine.connect() as c:
            assert c.exec_driver_sql("SHOW TABLES LIKE 'production_lots'").fetchall() == []
            assert c.exec_driver_sql("SELECT version_num FROM alembic_version").scalar() == V5
    finally:
        with engine.begin() as c:
            c.exec_driver_sql("ALTER TABLE grn_items MODIFY id BIGINT NOT NULL AUTO_INCREMENT")
