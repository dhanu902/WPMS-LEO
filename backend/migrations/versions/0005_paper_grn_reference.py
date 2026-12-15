"""Physical (paper) GRN book reference on grns (Step 9.2.1)

Adds grns.paper_grn_number VARCHAR(50) NULL with UNIQUE constraint
uq_grns_paper_grn_number (global: paper numbering never restarts).

* Existing GRNs are kept as they are: the column stays NULL for them.
  Nothing is fabricated and the system grn_number is NOT copied in.
* The application requires a paper number for new GRNs and before a draft
  can be confirmed; confirmed legacy GRNs without one stay readable.

Safety (same conventions as 0004 — MySQL/MariaDB DDL is not transactional):
  * Checks run before any change and refuse with "nothing was changed".
  * Each step is idempotent: if a run stops half way, alembic_version stays
    at 0004 and running the upgrade again finishes the remaining step.
  * Downgrade refuses while any paper number is recorded (it would be lost).

Revision ID: 0005_paper_grn_reference
Revises: 0004_garment_styles_grn
Create Date: 2026-12-03 13:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import context, op

revision: str = "0005_paper_grn_reference"
down_revision: Union[str, None] = "0004_garment_styles_grn"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMN = "paper_grn_number"
UNIQUE = "uq_grns_paper_grn_number"


def _inspector():
    return sa.inspect(op.get_bind())  # fresh each call


def _has_column() -> bool:
    return COLUMN in {c["name"] for c in _inspector().get_columns("grns")}


def _has_unique() -> bool:
    insp = _inspector()
    names = {u["name"] for u in insp.get_unique_constraints("grns")}
    names |= {i["name"] for i in insp.get_indexes("grns") if i.get("unique")}
    return UNIQUE in names


def upgrade() -> None:
    if context.is_offline_mode():
        op.add_column("grns", sa.Column(COLUMN, sa.String(length=50), nullable=True))
        with op.batch_alter_table("grns") as batch:
            batch.create_unique_constraint(UNIQUE, [COLUMN])
        return

    bind = op.get_bind()
    if not _inspector().has_table("grns"):
        raise RuntimeError("Cannot upgrade to 0005: table 'grns' is missing (apply 0004 first). Nothing was changed.")

    column_exists = _has_column()
    if column_exists and not _has_unique():
        # Left over from an interrupted run: values (if any were typed in
        # since) must be unique before the constraint can be added.
        dupes = bind.execute(sa.text(
            f"SELECT UPPER({COLUMN}) AS k, COUNT(*) FROM grns WHERE {COLUMN} IS NOT NULL "
            f"GROUP BY UPPER({COLUMN}) HAVING COUNT(*) > 1"
        )).fetchall()
        if dupes:
            listed = ", ".join(f"'{k}' x{n}" for k, n in dupes)
            raise RuntimeError(
                f"Cannot finish 0005: duplicate paper GRN numbers exist ({listed}). "
                "Correct them, then run the upgrade again. Nothing was changed."
            )

    if not column_exists:
        op.add_column("grns", sa.Column(COLUMN, sa.String(length=50), nullable=True))
    if not _has_unique():
        with op.batch_alter_table("grns") as batch:
            batch.create_unique_constraint(UNIQUE, [COLUMN])


def downgrade() -> None:
    bind = op.get_bind()
    recorded = bind.execute(sa.text(f"SELECT COUNT(*) FROM grns WHERE {COLUMN} IS NOT NULL")).scalar() or 0
    if recorded:
        raise RuntimeError(
            f"Cannot downgrade: {recorded} GRN(s) have a paper GRN number that would be lost. "
            "Nothing was changed."
        )
    with op.batch_alter_table("grns") as batch:
        if _has_unique():
            batch.drop_constraint(UNIQUE, type_="unique")
        if _has_column():
            batch.drop_column(COLUMN)
