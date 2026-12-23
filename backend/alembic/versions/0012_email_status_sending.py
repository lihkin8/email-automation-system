"""add the SENDING email status

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-22

A revision of its own, because PostgreSQL cannot use a new enum value in the
transaction that adds it.
"""
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE emailstatus ADD VALUE IF NOT EXISTS 'SENDING' AFTER 'PENDING'")


def downgrade() -> None:
    # PostgreSQL cannot drop an enum value, so the type is rebuilt. A send that
    # was in progress may or may not have been delivered.
    op.execute("UPDATE emails SET status = 'FAILED' WHERE status = 'SENDING'")
    op.execute("ALTER TYPE emailstatus RENAME TO emailstatus_old")
    op.execute("CREATE TYPE emailstatus AS ENUM ('PENDING', 'SENT', 'FAILED')")
    op.execute(
        "ALTER TABLE emails ALTER COLUMN status TYPE emailstatus"
        " USING status::text::emailstatus"
    )
    op.execute("DROP TYPE emailstatus_old")
