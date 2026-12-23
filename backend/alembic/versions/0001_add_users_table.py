"""add users table and the legacy recruiter/email tables

Revision ID: 0001
Revises:
Create Date: 2026-03-28

The recruiters, emails and email_tracking tables predate Alembic: they were
created by ``Base.metadata.create_all``. They are created here in their
original shape, which the later revisions then alter. Databases that already
ran this revision are not affected.
"""
import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects import postgresql

revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    """True if a database bootstrapped before Alembic already has the table."""
    if context.is_offline_mode():
        return False
    return sa.inspect(op.get_bind()).has_table(name)


def _create_legacy_tables() -> None:
    email_type = postgresql.ENUM('MAIN', 'FOLLOW_UP', name='emailtype', create_type=False)
    email_status = postgresql.ENUM('PENDING', 'SENT', 'FAILED', name='emailstatus', create_type=False)
    for enum in (email_type, email_status):
        enum.create(op.get_bind(), checkfirst=not context.is_offline_mode())

    if not _has_table('recruiters'):
        op.create_table(
            'recruiters',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('name', sa.String(length=255), nullable=False),
            sa.Column('email', sa.String(length=255), nullable=False),
            sa.Column('company', sa.String(length=255), nullable=False),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint('id'),
            # Dropped by name in 0002.
            sa.UniqueConstraint('email', name='recruiters_email_key'),
        )

    if not _has_table('emails'):
        op.create_table(
            'emails',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('recruiter_id', sa.Integer(), nullable=False),
            sa.Column('email_type', email_type, nullable=False),
            sa.Column('subject', sa.String(length=255), nullable=False),
            sa.Column('status', email_status, nullable=False),
            sa.Column('tracking_id', sa.String(length=255), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.Column('is_opened', sa.Boolean(), nullable=True),
            sa.ForeignKeyConstraint(['recruiter_id'], ['recruiters.id']),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('tracking_id'),
        )

    if not _has_table('email_tracking'):
        op.create_table(
            'email_tracking',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('email_id', sa.Integer(), nullable=False),
            sa.Column('opened_at', sa.DateTime(), nullable=True),
            sa.Column('user_agent', sa.String(length=512), nullable=True),
            sa.Column('ip_address', sa.String(length=45), nullable=True),
            sa.ForeignKeyConstraint(['email_id'], ['emails.id']),
            sa.PrimaryKeyConstraint('id'),
        )


def upgrade() -> None:
    op.create_table(
        'users',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('google_id', sa.String(length=255), nullable=False),
        sa.Column('email', sa.String(length=255), nullable=False),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('avatar_url', sa.String(length=512), nullable=True),
        sa.Column('gmail_refresh_token', sa.Text(), nullable=True),
        sa.Column('resume_url', sa.String(length=512), nullable=True),
        sa.Column('follow_up_days', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('google_id'),
        sa.UniqueConstraint('email'),
    )
    _create_legacy_tables()


def downgrade() -> None:
    op.drop_table('email_tracking')
    op.drop_table('emails')
    op.drop_table('recruiters')
    op.execute('DROP TYPE emailstatus')
    op.execute('DROP TYPE emailtype')
    op.drop_table('users')
