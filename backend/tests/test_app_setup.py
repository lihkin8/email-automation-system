"""The engine's settings and the application's lifespan."""
from fastapi.testclient import TestClient

from app import dependencies
from app.config import Settings
from app.database import engine
from app.main import app


def test_sql_is_not_logged_unless_asked():
    assert Settings.model_fields["sql_echo"].default is False


def test_the_pool_checks_connections_and_stays_small():
    assert engine.pool._pre_ping is True
    assert engine.pool.size() <= 5


def test_the_job_queue_runs_for_the_life_of_the_app(monkeypatch):
    events = []

    class Jobs:
        async def start(self):
            events.append("start")

        async def stop(self):
            events.append("stop")

    monkeypatch.setattr(dependencies, "build_jobs", lambda *args: Jobs())
    dependencies.get_jobs.cache_clear()

    with TestClient(app):
        assert events == ["start"]

    assert events == ["start", "stop"]
    dependencies.get_jobs.cache_clear()


def test_internal_routes_are_not_in_the_api_schema():
    assert not [path for path in app.openapi()["paths"] if path.startswith("/internal")]
