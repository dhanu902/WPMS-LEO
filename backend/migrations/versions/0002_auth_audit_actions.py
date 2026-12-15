"""Add authentication event types to audit_logs.action

Adds LOGIN_SUCCESS, LOGIN_FAILED and LOGOUT to the audit action enum.
Non-destructive: existing rows and values are untouched.

Revision ID: 0002_auth_audit_actions
Revises: 0001_phase1_master_data
Create Date: 2026-11-18 15:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002_auth_audit_actions"
down_revision: Union[str, None] = "0001_phase1_master_data"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD_VALUES = ("INSERT", "UPDATE", "DELETE", "STATUS_TRANSITION", "PERIOD_CLOSE")
NEW_VALUES = OLD_VALUES + ("LOGIN_SUCCESS", "LOGIN_FAILED", "LOGOUT")


def upgrade() -> None:
    with op.batch_alter_table("audit_logs") as batch:
        batch.alter_column(
            "action",
            existing_type=sa.Enum(*OLD_VALUES, name="auditactionenum"),
            type_=sa.Enum(*NEW_VALUES, name="auditactionenum"),
            existing_nullable=False,
        )


def downgrade() -> None:
    # Refuse rather than delete audit history.
    bind = op.get_bind()
    in_use = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM audit_logs "
            "WHERE action IN ('LOGIN_SUCCESS', 'LOGIN_FAILED', 'LOGOUT')"
        )
    ).scalar()
    if in_use:
        raise RuntimeError(
            f"Cannot downgrade: {in_use} audit record(s) use authentication event types. "
            "Audit history is never deleted automatically."
        )
    with op.batch_alter_table("audit_logs") as batch:
        batch.alter_column(
            "action",
            existing_type=sa.Enum(*NEW_VALUES, name="auditactionenum"),
            type_=sa.Enum(*OLD_VALUES, name="auditactionenum"),
            existing_nullable=False,
        )
