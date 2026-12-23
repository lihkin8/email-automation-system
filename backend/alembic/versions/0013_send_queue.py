"""queue emails in the database and add automatic follow-ups

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-22

Emails still PENDING were left by sends that ran inside a web request and died.
Nobody knows whether Gmail took them, so they are marked FAILED and, having no
body_html or dedupe_key, are never sent.
"""
import sqlalchemy as sa

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

_EMAIL_COLUMNS = (
    sa.Column("body_html", sa.Text(), nullable=True),
    sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
    sa.Column("last_error", sa.Text(), nullable=True),
    sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("dedupe_key", sa.String(length=64), nullable=True),
)


def upgrade() -> None:
    for column in _EMAIL_COLUMNS:
        op.add_column("emails", column.copy())
    op.execute(
        "UPDATE emails SET status = 'FAILED', last_error ="
        " 'Delivery unknown: sending was interrupted before this email was recorded.'"
        " WHERE status = 'PENDING'"
    )
    op.create_unique_constraint("uq_emails_dedupe_key", "emails", ["dedupe_key"])
    op.create_index(
        "idx_emails_queue",
        "emails",
        ["user_id", "id"],
        postgresql_where=sa.text("status IN ('PENDING', 'SENDING')"),
    )
    # Off for every existing campaign, so nothing emails old contacts by itself.
    op.add_column(
        "campaigns",
        sa.Column("auto_follow_up", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("campaigns", sa.Column("pause_reason", sa.String(length=255), nullable=True))


def downgrade() -> None:
    op.drop_column("campaigns", "pause_reason")
    op.drop_column("campaigns", "auto_follow_up")
    op.drop_index("idx_emails_queue", table_name="emails")
    op.drop_constraint("uq_emails_dedupe_key", "emails", type_="unique")
    for column in reversed(_EMAIL_COLUMNS):
        op.drop_column("emails", column.name)
