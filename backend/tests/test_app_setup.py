"""The engine's settings and the application's lifespan."""
import asyncio

from fastapi.testclient import TestClient

from app.config import Settings
from app.database import engine
from app.main import app


def test_sql_is_not_logged_unless_asked():
    assert Settings.model_fields["sql_echo"].default is False


def test_the_pool_checks_connections_and_stays_small():
    assert engine.pool._pre_ping is True
    assert engine.pool.size() <= 5


def test_the_scheduler_runs_for_the_life_of_the_app(monkeypatch):
    monkeypatch.setenv("ENABLE_FOLLOWUP_SCHEDULER", "1")
    tasks = []
    real_create_task = asyncio.create_task

    def create_task(coroutine):
        tasks.append(real_create_task(coroutine))
        return tasks[-1]

    monkeypatch.setattr("app.main.asyncio.create_task", create_task)

    with TestClient(app):
        assert len(tasks) == 1 and not tasks[0].done()

    assert tasks[0].cancelled()
    assert app.router.on_startup == []
