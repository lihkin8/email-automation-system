"""Integration tests wipe their database, so only a local test database is allowed."""
import os

from sqlalchemy.engine import make_url

from app.db_url import LOCAL_HOSTS


def unsafe_reason(raw_url: str) -> str | None:
    """Why ``raw_url`` must not be used for tests, or None if it is safe."""
    try:
        url = make_url(raw_url)
    except Exception:  # The parser's message would echo the URL and its password.
        return "TEST_DATABASE_URL is not a valid database URL"
    if url.host not in LOCAL_HOSTS:
        return "the host must be localhost, 127.0.0.1 or ::1"
    if "test" not in (url.database or ""):
        return "the database name must contain 'test'"
    if url.query:
        return "query parameters are not allowed because they can override the host"
    if os.environ.get("PGHOSTADDR"):
        return "PGHOSTADDR is set and would override the host"
    return None
