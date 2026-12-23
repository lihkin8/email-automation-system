"""store timestamps as TIMESTAMPTZ

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-22

Existing rows hold naive America/Los_Angeles wall-clock time, so the conversion
says so and every row keeps its instant. In the hour repeated when clocks fall
back the old value is ambiguous and PostgreSQL picks standard time.
"""
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

_COLUMNS = {
    "users": ("created_at",),
    "contact_lists": ("created_at",),
    "recruiters": ("created_at",),
    "templates": ("created_at",),
    "campaigns": ("created_at",),
    "emails": ("created_at", "sent_at"),
    "email_tracking": ("opened_at",),
}


def _convert(column_type: str) -> None:
    for table, columns in _COLUMNS.items():
        changes = ", ".join(
            f"ALTER COLUMN {column} TYPE {column_type}"
            f" USING {column} AT TIME ZONE 'America/Los_Angeles'"
            for column in columns
        )
        op.execute(f"ALTER TABLE {table} {changes}")


def upgrade() -> None:
    _convert("TIMESTAMP WITH TIME ZONE")


def downgrade() -> None:
    _convert("TIMESTAMP WITHOUT TIME ZONE")
