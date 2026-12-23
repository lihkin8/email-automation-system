"""Turn the configured database URL into driver-specific SQLAlchemy URLs."""
from sqlalchemy.engine import URL, make_url

LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def async_url(raw_url: str) -> URL:
    """URL for the application's asyncpg engine.

    Only the credentials, host and database name are taken from ``raw_url``.
    Remote hosts always use SSL. Local hosts have no SSL and keep their port.
    """
    url = make_url(raw_url)
    local = url.host in LOCAL_HOSTS
    return URL.create(
        "postgresql+asyncpg",
        username=url.username,
        password=url.password,
        host=url.host,
        port=url.port if local else None,
        database=url.database,
        query={
            "ssl": "disable" if local else "require",
            "prepared_statement_cache_size": "0",
        },
    )


def sync_url(raw_url: str) -> URL:
    """URL for Alembic, which needs the synchronous psycopg2 driver."""
    url = make_url(raw_url)
    query = dict(url.query)
    query.pop("prepared_statement_cache_size", None)
    # asyncpg spells it "ssl", psycopg2 spells it "sslmode".
    if "ssl" in query:
        query["sslmode"] = query.pop("ssl")
    return url.set(drivername="postgresql+psycopg2", query=query)
