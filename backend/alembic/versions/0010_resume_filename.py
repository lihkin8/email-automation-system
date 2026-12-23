"""keep the resume's original filename apart from its storage key

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-22

Null for resumes uploaded earlier, whose key ends with the filename.
"""
import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("resume_filename", sa.String(length=255), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "resume_filename")
