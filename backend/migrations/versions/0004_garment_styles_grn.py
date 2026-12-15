"""Garment style master and Goods Received Notes (Step 9.2)

garment_styles (extended, existing rows preserved):
  * style_code_key  — normalised style number (case- and whitespace-
    insensitive), UNIQUE per customer, filled in from the existing numbers.
  * style_name (nullable), is_active (NOT NULL, default true).
  * style_description / garment_type become optional.
  * UNIQUE(id, customer_id) — target of the GRN item composite key.

New tables: document_sequences, grns, grn_items.

Safety (MySQL/MariaDB DDL is not transactional — every ALTER/CREATE
commits on its own):
  * All checks run BEFORE the first schema change and refuse with a clear
    message (nothing changed) when existing styles would collide — by the
    normalisation rule AND by the database collation the new key uses —
    or when leftover GRN tables from an earlier attempt contain data.
  * Every step is idempotent: if a run stops half way (connection lost,
    server error), alembic_version stays at 0003 and simply running the
    upgrade again skips what is already done and finishes the rest.
  * Column collations are preserved when columns are modified on MySQL.

Offline (--sql) scripts cannot read data or inspect the schema: they are
linear (not resumable) and compute style_code_key in SQL, which matches
the Python rule for ordinary text but not for a few special characters
(ASCII 0x1C-0x1F treated as spaces, Unicode case expansions such as
"ß" -> "SS"). Prefer the online upgrade.

Downgrade refuses (rather than deletes) when GRNs exist or when the
extended style data would be lost.

Revision ID: 0004_garment_styles_grn
Revises: 0003_user_admin_password_flags
Create Date: 2026-11-18 20:00:00.000000

"""
import re
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import context, op

revision: str = "0004_garment_styles_grn"
down_revision: Union[str, None] = "0003_user_admin_password_flags"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

BigId = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
GRN_STATUS = sa.Enum("DRAFT", "CONFIRMED", "CANCELLED", name="grnstatusenum")


def _normalize(code: str) -> str:
    """Frozen copy of app.models.customer.normalize_style_code at 0004.

    Migrations must not import application code (it may change later).
    """
    return " ".join(str(code).split()).upper()


def _timestamps():
    return [
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
    ]


# ---------------------------------------------------------------------------
# Schema inspection helpers (online mode only)
# ---------------------------------------------------------------------------

_SAFE_NAME = re.compile(r"^[A-Za-z0-9_]+$")
NEW_TABLES = ("document_sequences", "grns", "grn_items")


def _inspector():
    return sa.inspect(op.get_bind())  # fresh each call: the schema changes as we go


def _has_table(name):
    return _inspector().has_table(name)


def _columns(table):
    return {c["name"]: c for c in _inspector().get_columns(table)}


def _has_unique(table, name):
    insp = _inspector()
    names = {u["name"] for u in insp.get_unique_constraints(table)}
    names |= {i["name"] for i in insp.get_indexes(table) if i.get("unique")}
    return name in names


def _has_index(table, name):
    return name in {i["name"] for i in _inspector().get_indexes(table)}


def _mysql_collation(bind, table, column):
    """Collation of an existing MySQL column (None elsewhere)."""
    if bind.dialect.name != "mysql":
        return None
    value = bind.execute(sa.text(
        "SELECT COLLATION_NAME FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = :t AND COLUMN_NAME = :c"
    ), {"t": table, "c": column}).scalar()
    if value is not None and not _SAFE_NAME.match(value):
        raise RuntimeError(f"Unexpected collation name for {table}.{column}")
    return value


def _string(length, collation=None):
    return sa.String(length=length, collation=collation) if collation else sa.String(length=length)


# ---------------------------------------------------------------------------
# Pre-flight checks: run before ANY schema change
# ---------------------------------------------------------------------------

def _preflight(bind, rows, key_collation):
    problems = []

    # 1. Collisions under the normalisation rule.
    seen = {}
    for style_id, customer_id, code in rows:
        key = _normalize(code)
        if len(key) > 120:
            problems.append(f"style id {style_id}: normalised number longer than 120 characters")
        if (customer_id, key) in seen:
            other_id, other_code = seen[(customer_id, key)]
            problems.append(
                f"customer {customer_id}: styles {other_id} ('{other_code}') and {style_id} ('{code}') "
                f"would become duplicates ('{key}')"
            )
        else:
            seen[(customer_id, key)] = (style_id, code)

    # 2. Collisions under the database collation the unique key will use
    #    (e.g. accent-insensitive collations treat 'É' and 'E' as equal).
    if bind.dialect.name == "mysql" and not problems and seen:
        items = list(seen.items())
        for start in range(0, len(items), 500):
            chunk = items[start:start + 500]
            selects = " UNION ALL ".join(
                f"SELECT :c{i} AS customer_id, CONVERT(:k{i} USING utf8mb4) COLLATE {key_collation} AS k"
                for i in range(len(chunk))
            )
            params = {}
            for i, ((customer_id, key), _sid) in enumerate(chunk):
                params[f"c{i}"], params[f"k{i}"] = customer_id, key
            dupes = bind.execute(sa.text(
                f"SELECT customer_id, MIN(k), COUNT(*) FROM ({selects}) t "
                "GROUP BY customer_id, k HAVING COUNT(*) > 1"
            ), params).fetchall()
            for customer_id, key, n in dupes:
                problems.append(
                    f"customer {customer_id}: {n} styles are equal to '{key}' under the database "
                    f"collation {key_collation}"
                )

    # 3. Leftovers of an earlier, interrupted attempt must be empty.
    for table in NEW_TABLES:
        if _has_table(table):
            count = bind.execute(sa.text(f"SELECT COUNT(*) FROM {table}")).scalar()
            if count:
                problems.append(f"table '{table}' already exists and contains {count} row(s)")

    if problems:
        raise RuntimeError(
            "Cannot upgrade to 0004 — nothing was changed:\n  - " + "\n  - ".join(problems)
            + "\nResolve these first (e.g. rename one of the colliding style numbers), then run the upgrade again."
        )


# ---------------------------------------------------------------------------

def upgrade() -> None:
    if context.is_offline_mode():
        _upgrade_offline()
        return

    bind = op.get_bind()
    code_collation = _mysql_collation(bind, "garment_styles", "style_code")
    key_collation = code_collation or (
        bind.execute(sa.text(
            "SELECT TABLE_COLLATION FROM information_schema.TABLES "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'garment_styles'"
        )).scalar() if bind.dialect.name == "mysql" else None
    )
    if key_collation is not None and not _SAFE_NAME.match(key_collation):
        raise RuntimeError("Unexpected collation name for garment_styles")

    rows = bind.execute(sa.text("SELECT id, customer_id, style_code FROM garment_styles")).fetchall()
    _preflight(bind, rows, key_collation)

    # -- garment_styles: new columns (skipped if a previous run added them) ---
    cols = _columns("garment_styles")
    if "style_code_key" not in cols:
        # Same collation as style_code, so the new key compares like the old one.
        op.add_column("garment_styles",
                      sa.Column("style_code_key", _string(120, code_collation), nullable=True))
    if "style_name" not in cols:
        op.add_column("garment_styles", sa.Column("style_name", sa.String(length=150), nullable=True))
    if "is_active" not in cols:
        op.add_column("garment_styles",
                      sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()))

    # -- fill the key (idempotent: recomputed for every row) ------------------
    for style_id, _customer_id, code in rows:
        bind.execute(
            sa.text("UPDATE garment_styles SET style_code_key = :key WHERE id = :id"),
            {"key": _normalize(code), "id": style_id},
        )
    missing = bind.execute(sa.text("SELECT COUNT(*) FROM garment_styles WHERE style_code_key IS NULL")).scalar()
    if missing:
        raise RuntimeError(
            f"Cannot finish 0004: {missing} style(s) were added while the migration was running. "
            "Stop the application and run the upgrade again (it resumes safely)."
        )

    # -- nullability (only when different; collations preserved) -------------
    cols = _columns("garment_styles")
    with op.batch_alter_table("garment_styles") as batch:
        if cols["style_code_key"]["nullable"]:
            batch.alter_column("style_code_key", existing_type=_string(120, _mysql_collation(
                bind, "garment_styles", "style_code_key")), nullable=False)
        if not cols["style_description"]["nullable"]:
            batch.alter_column("style_description", existing_type=_string(200, _mysql_collation(
                bind, "garment_styles", "style_description")), nullable=True)
        if not cols["garment_type"]["nullable"]:
            batch.alter_column("garment_type", existing_type=_string(50, _mysql_collation(
                bind, "garment_styles", "garment_type")), nullable=True)

    with op.batch_alter_table("garment_styles") as batch:
        if not _has_unique("garment_styles", "uq_garment_styles_customer_code_key"):
            batch.create_unique_constraint(
                "uq_garment_styles_customer_code_key", ["customer_id", "style_code_key"]
            )
        if not _has_unique("garment_styles", "uq_garment_styles_id_customer"):
            batch.create_unique_constraint("uq_garment_styles_id_customer", ["id", "customer_id"])

    # -- new tables ----------------------------------------------------------
    if not _has_table("document_sequences"):
        _create_document_sequences()
    if not _has_table("grns"):
        _create_grns()
    for name, columns in GRN_INDEXES:
        if not _has_index("grns", name):
            op.create_index(name, "grns", columns)
    if not _has_table("grn_items"):
        _create_grn_items()
    for name, columns in GRN_ITEM_INDEXES:
        if not _has_index("grn_items", name):
            op.create_index(name, "grn_items", columns)


def _upgrade_offline() -> None:
    """--sql script: linear, no data checks (see module docstring)."""
    op.add_column("garment_styles", sa.Column("style_code_key", sa.String(length=120), nullable=True))
    op.add_column("garment_styles", sa.Column("style_name", sa.String(length=150), nullable=True))
    op.add_column("garment_styles",
                  sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.execute(
        "UPDATE garment_styles SET style_code_key = "
        "UPPER(TRIM(REGEXP_REPLACE(style_code, '[[:space:]]+', ' ')))"
    )
    with op.batch_alter_table("garment_styles") as batch:
        batch.alter_column("style_code_key", existing_type=sa.String(length=120), nullable=False)
        batch.alter_column("style_description", existing_type=sa.String(length=200), nullable=True)
        batch.alter_column("garment_type", existing_type=sa.String(length=50), nullable=True)
        batch.create_unique_constraint("uq_garment_styles_customer_code_key", ["customer_id", "style_code_key"])
        batch.create_unique_constraint("uq_garment_styles_id_customer", ["id", "customer_id"])
    _create_document_sequences()
    _create_grns()
    for name, columns in GRN_INDEXES:
        op.create_index(name, "grns", columns)
    _create_grn_items()
    for name, columns in GRN_ITEM_INDEXES:
        op.create_index(name, "grn_items", columns)


GRN_INDEXES = (
    ("ix_grns_customer_id", ["customer_id"]),
    ("ix_grns_status", ["status"]),
    ("ix_grns_customer_received", ["customer_id", "received_date"]),
    ("ix_grns_status_received", ["status", "received_date"]),
)
GRN_ITEM_INDEXES = (
    ("ix_grn_items_grn_customer", ["grn_id", "customer_id"]),
    ("ix_grn_items_style_customer", ["style_id", "customer_id"]),
)


def _create_document_sequences():
    op.create_table(
        "document_sequences",
        sa.Column("sequence_name", sa.String(length=30), nullable=False),
        sa.Column("period", sa.String(length=10), nullable=False),
        sa.Column("next_value", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("sequence_name", "period"),
    )


def _create_grns():
    op.create_table(
        "grns",
        sa.Column("id", BigId, autoincrement=True, nullable=False),
        sa.Column("grn_number", sa.String(length=20), nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=False),
        sa.Column("received_date", sa.Date(), nullable=False),
        sa.Column("customer_reference", sa.String(length=60), nullable=True),
        sa.Column("vehicle_number", sa.String(length=30), nullable=True),
        sa.Column("remarks", sa.String(length=500), nullable=True),
        sa.Column("status", GRN_STATUS, nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("created_by_id", sa.Integer(), nullable=False),
        sa.Column("confirmed_by_id", sa.Integer(), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(), nullable=True),
        sa.Column("cancelled_by_id", sa.Integer(), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(), nullable=True),
        sa.Column("cancel_reason", sa.String(length=255), nullable=True),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("grn_number"),
        sa.UniqueConstraint("id", "customer_id", name="uq_grns_id_customer"),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["confirmed_by_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["cancelled_by_id"], ["users.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "status <> 'CONFIRMED' OR (confirmed_at IS NOT NULL AND confirmed_by_id IS NOT NULL)",
            name="ck_grns_confirmed_fields",
        ),
        sa.CheckConstraint(
            "status <> 'CANCELLED' OR (cancelled_at IS NOT NULL AND cancelled_by_id IS NOT NULL)",
            name="ck_grns_cancelled_fields",
        ),
        sa.CheckConstraint("row_version >= 1", name="ck_grns_row_version"),
    )


def _create_grn_items():
    op.create_table(
        "grn_items",
        sa.Column("id", BigId, autoincrement=True, nullable=False),
        sa.Column("grn_id", BigId, nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=False),
        sa.Column("style_id", sa.Integer(), nullable=False),
        sa.Column("received_qty", sa.Integer(), nullable=False),
        sa.Column("remarks", sa.String(length=255), nullable=True),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["grn_id", "customer_id"], ["grns.id", "grns.customer_id"],
            name="fk_grn_items_grn_customer", ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["style_id", "customer_id"], ["garment_styles.id", "garment_styles.customer_id"],
            name="fk_grn_items_style_customer", ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("grn_id", "style_id", name="uq_grn_items_grn_style"),
        sa.CheckConstraint("received_qty > 0 AND received_qty <= 1000000", name="ck_grn_items_qty"),
    )


def downgrade() -> None:
    bind = op.get_bind()

    def count(sql):
        return bind.execute(sa.text(sql)).scalar() or 0

    grns = count("SELECT COUNT(*) FROM grns")
    if grns:
        raise RuntimeError(
            f"Cannot downgrade: {grns} goods received note(s) exist. "
            "GRN records are never deleted automatically."
        )
    problems = []
    if count("SELECT COUNT(*) FROM garment_styles WHERE style_description IS NULL OR garment_type IS NULL"):
        problems.append("some styles have no description or garment type (required before 0004)")
    if count("SELECT COUNT(*) FROM garment_styles WHERE style_name IS NOT NULL"):
        problems.append("some styles have a style name that would be lost")
    if count("SELECT COUNT(*) FROM garment_styles WHERE is_active = 0"):
        problems.append("some styles are deactivated and would silently become active")
    if problems:
        raise RuntimeError("Cannot downgrade: " + "; ".join(problems) + ". Nothing was changed.")

    # Indexes go with their tables (MySQL refuses to drop FK-backing indexes first).
    op.drop_table("grn_items")
    op.drop_table("grns")
    GRN_STATUS.drop(bind, checkfirst=True)
    op.drop_table("document_sequences")

    with op.batch_alter_table("garment_styles") as batch:
        batch.drop_constraint("uq_garment_styles_id_customer", type_="unique")
        batch.drop_constraint("uq_garment_styles_customer_code_key", type_="unique")
        batch.alter_column("garment_type", existing_type=sa.String(length=50), nullable=False)
        batch.alter_column("style_description", existing_type=sa.String(length=200), nullable=False)
        batch.drop_column("is_active")
        batch.drop_column("style_name")
        batch.drop_column("style_code_key")
