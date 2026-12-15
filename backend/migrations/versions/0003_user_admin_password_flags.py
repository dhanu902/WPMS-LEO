"""User management: temporary-password flag and password audit events

* users.must_change_password (BOOLEAN NOT NULL DEFAULT false) — existing
  accounts, including the current administrator, get false and are unaffected.
* audit_logs.action gains PASSWORD_RESET and PASSWORD_CHANGED.

Additive and non-destructive. Downgrade refuses (rather than deletes) if any
account still has a temporary password or the new audit types are in use.

Revision ID: 0003_user_admin_password_flags
Revises: 0002_auth_audit_actions
Create Date: 2026-11-18 16:30:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003_user_admin_password_flags"
down_revision: Union[str, None] = "0002_auth_audit_actions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

PREVIOUS_ACTIONS = (
    "INSERT", "UPDATE", "DELETE", "STATUS_TRANSITION", "PERIOD_CLOSE",
    "LOGIN_SUCCESS", "LOGIN_FAILED", "LOGOUT",
)
NEW_ACTIONS = PREVIOUS_ACTIONS + ("PASSWORD_RESET", "PASSWORD_CHANGED")


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("must_change_password", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    with op.batch_alter_table("audit_logs") as batch:
        batch.alter_column(
            "action",
            existing_type=sa.Enum(*PREVIOUS_ACTIONS, name="auditactionenum"),
            type_=sa.Enum(*NEW_ACTIONS, name="auditactionenum"),
            existing_nullable=False,
        )


def downgrade() -> None:
    bind = op.get_bind()
    flagged = bind.execute(
        sa.text("SELECT COUNT(*) FROM users WHERE must_change_password = :flag"), {"flag": True}
    ).scalar()
    if flagged:
        raise RuntimeError(
            f"Cannot downgrade: {flagged} account(s) still have a temporary password. "
            "They would be able to keep it without changing it."
        )
    in_use = bind.execute(
        sa.text("SELECT COUNT(*) FROM audit_logs WHERE action IN ('PASSWORD_RESET', 'PASSWORD_CHANGED')")
    ).scalar()
    if in_use:
        raise RuntimeError(
            f"Cannot downgrade: {in_use} audit record(s) use password event types. "
            "Audit history is never deleted automatically."
        )
    with op.batch_alter_table("audit_logs") as batch:
        batch.alter_column(
            "action",
            existing_type=sa.Enum(*NEW_ACTIONS, name="auditactionenum"),
            type_=sa.Enum(*PREVIOUS_ACTIONS, name="auditactionenum"),
            existing_nullable=False,
        )
    with op.batch_alter_table("users") as batch:
        batch.drop_column("must_change_password")
