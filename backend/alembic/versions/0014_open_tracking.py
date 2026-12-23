"""record the tracker's events, mark automatic opens and keep the first open

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-22

Every open already stored passed the old filter, which dropped automatic ones,
so existing rows are not automatic and give each opened email its first open.
"""
import sqlalchemy as sa

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("emails", sa.Column("first_opened_at", sa.DateTime(timezone=True)))
    op.add_column("email_tracking", sa.Column("event_id", sa.String(length=36), nullable=True))
    op.add_column(
        "email_tracking",
        sa.Column("likely_automatic", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_unique_constraint("uq_email_tracking_event_id", "email_tracking", ["event_id"])
    op.execute(
        "UPDATE emails SET first_opened_at = opens.first_opened_at FROM"
        " (SELECT email_id, min(opened_at) AS first_opened_at FROM email_tracking"
        " GROUP BY email_id) AS opens"
        " WHERE emails.id = opens.email_id AND emails.is_opened"
    )


def downgrade() -> None:
    # The older code never stored automatic opens and would count them.
    op.execute("DELETE FROM email_tracking WHERE likely_automatic")
    op.drop_constraint("uq_email_tracking_event_id", "email_tracking", type_="unique")
    op.drop_column("email_tracking", "likely_automatic")
    op.drop_column("email_tracking", "event_id")
    op.drop_column("emails", "first_opened_at")
