"""Smoke test: every runtime dependency can be imported."""
import importlib

_PACKAGES = [
    "alembic",
    "asyncpg",
    "authlib.integrations.starlette_client",
    "boto3",
    "dotenv",
    "fastapi",
    "google.auth",
    "google.auth.transport.requests",
    "httpx",
    "jinja2",
    "psycopg2",
    "pydantic",
    "sqlalchemy",
    "uvicorn",
]


def test_imports():
    for name in _PACKAGES:
        importlib.import_module(name)
