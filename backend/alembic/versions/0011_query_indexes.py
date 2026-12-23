"""index the columns the main queries filter and join on

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-22
"""
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

_INDEXES = (
    ("idx_emails_user_created", "emails", ["user_id", "created_at"]),
    ("idx_emails_recruiter", "emails", ["recruiter_id"]),
    ("idx_email_tracking_email", "email_tracking", ["email_id"]),
    ("idx_recruiters_user_list", "recruiters", ["user_id", "contact_list_id"]),
    ("idx_campaigns_user", "campaigns", ["user_id"]),
    ("idx_templates_user", "templates", ["user_id"]),
    ("idx_contact_lists_user", "contact_lists", ["user_id"]),
)


def upgrade() -> None:
    for name, table, columns in _INDEXES:
        op.create_index(name, table, columns)


def downgrade() -> None:
    for name, table, _ in reversed(_INDEXES):
        op.drop_index(name, table_name=table)
