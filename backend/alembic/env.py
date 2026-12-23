from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from app.db_url import DatabaseSettings, SettingsError, sync_url
from app.models import Base

config = context.config

# Only the database: migrations need none of the application's other settings.
try:
    database_url = DatabaseSettings().database_url
except SettingsError as error:
    raise SystemExit(str(error)) from None
if not database_url:
    raise SystemExit("DATABASE_URL (or NEON_DB_URL) is not set")

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Emit SQL to standard output without connecting to a database."""
    context.configure(
        url=sync_url(database_url),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations over a live connection."""
    connectable = create_engine(sync_url(database_url), poolclass=pool.NullPool)

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_server_default=True,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
