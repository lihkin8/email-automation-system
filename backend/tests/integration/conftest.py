"""Fixtures for tests that run against a real PostgreSQL database.

Set TEST_DATABASE_URL to a local database whose name contains "test"; it is
wiped. Without it the tests are skipped, or fail if REQUIRE_INTEGRATION=1.
NEON_DB_URL is never used.
"""
import os
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from fastapi import Depends
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app import database
from app.database import get_session
from app.db_url import async_url, sync_url
from app.main import app
from app.models import Base, User
from app.services import auth_service
from tests.db_guard import unsafe_reason

BACKEND_DIR = Path(__file__).resolve().parents[2]
INTEGRATION_DIR = Path(__file__).resolve().parent


def pytest_collection_modifyitems(items):
    for item in items:
        if INTEGRATION_DIR in item.path.parents:
            item.add_marker(pytest.mark.integration)


@pytest.fixture(scope="session")
def database_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        message = "TEST_DATABASE_URL is not set (see docker-compose.yml)"
        if os.environ.get("REQUIRE_INTEGRATION") == "1":
            pytest.fail(message, pytrace=False)
        pytest.skip(message)
    reason = unsafe_reason(url)
    if reason:
        pytest.fail(f"Refusing to run integration tests: {reason}", pytrace=False)
    return url


def _run_alembic(url: str, *args: str) -> str:
    # The environment variable takes priority over any .env file.
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND_DIR,
        env={**os.environ, "NEON_DB_URL": url},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def _execute(url: str, *statements: str) -> list:
    engine = create_engine(sync_url(url), poolclass=NullPool)
    rows: list = []
    with engine.begin() as connection:
        for statement in statements:
            result = connection.execute(text(statement))
            if result.returns_rows:
                rows = result.fetchall()
    engine.dispose()
    return rows


def _reset_schema(url: str) -> None:
    _execute(url, "DROP SCHEMA public CASCADE", "CREATE SCHEMA public")


@pytest.fixture
def alembic(database_url):
    return lambda *args: _run_alembic(database_url, *args)


@pytest.fixture
def sql(database_url):
    return lambda *statements: _execute(database_url, *statements)


@pytest.fixture(scope="session")
def migrated_database(database_url) -> str:
    _reset_schema(database_url)
    _run_alembic(database_url, "upgrade", "head")
    return database_url


@pytest.fixture
def empty_database(database_url):
    """An empty schema for migration tests; migrated again afterwards."""
    _reset_schema(database_url)
    yield database_url
    _reset_schema(database_url)
    _run_alembic(database_url, "upgrade", "head")


@pytest_asyncio.fixture
async def session_factory(migrated_database):
    engine = create_async_engine(async_url(migrated_database), poolclass=NullPool)
    tables = ", ".join(table.name for table in Base.metadata.sorted_tables)
    async with engine.begin() as connection:
        await connection.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest_asyncio.fixture
async def session(session_factory):
    async with session_factory() as db:
        yield db


@pytest_asyncio.fixture
async def user(session) -> User:
    row = User(google_id="google-1", email="sender@example.com", name="Sam Sender")
    session.add(row)
    await session.commit()
    return row


@pytest_asyncio.fixture
async def anonymous_client(session_factory, monkeypatch):
    """The ASGI app on the test database, with real cookie authentication."""

    async def _session():
        async with session_factory() as db:
            yield db

    # Nothing may reach the engine built from NEON_DB_URL.
    monkeypatch.setattr(database, "async_session", session_factory)
    monkeypatch.setattr(auth_service, "async_session", session_factory)
    app.dependency_overrides.clear()
    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[auth_service.get_db] = _session

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def client(anonymous_client, user):
    """The same app, signed in as ``user``."""
    user_id = user.id

    async def _current_user(db=Depends(auth_service.get_db)):
        return await db.get(User, user_id)

    app.dependency_overrides[auth_service.get_current_user] = _current_user
    return anonymous_client
