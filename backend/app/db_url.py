"""The configured database URL, and the driver-specific URLs made from it.

The application and Alembic both read it here, so that migrations need no
setting but this one.
"""
import os

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url

LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_SCHEMES = frozenset({"postgres", "postgresql", "postgresql+asyncpg", "postgresql+psycopg2"})
_SSL_MODES = frozenset({"disable", "allow", "prefer", "require", "verify-ca", "verify-full"})


class SettingsError(RuntimeError):
    """The configuration cannot be used."""


def settings_file() -> str:
    """The file to read settings from. Variables in the environment win over it.

    ENV_FILE names it, such as a secret mounted by the host, and then it must be
    there. Otherwise it is .env in the working folder, if any. Errors never
    repeat what is in the file.
    """
    named = os.environ.get("ENV_FILE")
    if not named:
        return ".env"
    try:
        with open(named, encoding="utf-8") as file:
            file.read()
    except OSError as error:
        raise SettingsError(f"ENV_FILE is {named}, which cannot be read: {error.strerror}") from None
    except UnicodeDecodeError:
        raise SettingsError(f"ENV_FILE is {named}, which is not a UTF-8 text file") from None
    return named


class DatabaseSettings(BaseSettings):
    # Unknown keys are ignored so that a .env (or host) that still defines
    # removed settings does not stop the app from starting. A variable that is
    # set but empty counts as unset.
    model_config = SettingsConfigDict(
        extra="ignore", env_ignore_empty=True, hide_input_in_errors=True
    )

    def __init__(self, **values):
        if "_env_file" not in values:
            values["_env_file"] = settings_file()
        super().__init__(**values)

    # NEON_DB_URL is the older name. The environment beats a .env file under
    # either name; where both names are in one place, DATABASE_URL wins.
    database_url: str = Field("", validation_alias=AliasChoices("database_url", "neon_db_url"))


def parse_url(raw_url: str) -> tuple[URL, str]:
    """The URL and its SSL mode. Remote hosts use SSL unless the URL says not.

    Errors never repeat the URL, which holds a password.
    """
    try:
        url = make_url(raw_url)
    except Exception:
        raise ValueError("not a database URL") from None
    if url.drivername not in _SCHEMES:
        raise ValueError("must start with postgresql://")
    if not url.host or not url.database:
        raise ValueError("needs a host and a database name")
    # asyncpg spells it "ssl", libpq spells it "sslmode".
    mode = url.query.get("sslmode") or url.query.get("ssl")
    mode = mode or ("disable" if url.host in LOCAL_HOSTS else "require")
    if mode not in _SSL_MODES:
        raise ValueError("has an unknown SSL mode")
    return url, mode


def async_url(raw_url: str) -> URL:
    """URL for the application's asyncpg engine.

    Other query parameters are dropped: asyncpg does not know libpq's.
    """
    url, ssl_mode = parse_url(raw_url)
    return URL.create(
        "postgresql+asyncpg",
        username=url.username,
        password=url.password,
        host=url.host,
        port=url.port,
        database=url.database,
        query={"ssl": ssl_mode, "prepared_statement_cache_size": "0"},
    )


def sync_url(raw_url: str) -> URL:
    """URL for Alembic, which needs the synchronous psycopg2 driver."""
    url, ssl_mode = parse_url(raw_url)
    query = dict(url.query)
    query.pop("prepared_statement_cache_size", None)
    query.pop("ssl", None)
    query["sslmode"] = ssl_mode
    return url.set(drivername="postgresql+psycopg2", query=query)
