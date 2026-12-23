"""How the container starts the server."""
import pytest
import uvicorn

from app import serve


@pytest.fixture
def started(monkeypatch):
    calls = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **options: calls.append((app, options)))
    return calls


def test_it_listens_on_the_port_the_host_gives(started, monkeypatch):
    monkeypatch.setenv("PORT", "9123")

    serve.main()

    app, options = started[0]
    assert app == "app.main:app"
    assert (options["host"], options["port"]) == ("0.0.0.0", 9123)


def test_without_a_port_it_listens_on_8080(started, monkeypatch):
    monkeypatch.delenv("PORT", raising=False)

    serve.main()

    assert started[0][1]["port"] == 8080


def test_one_process_that_trusts_no_forwarding_headers(started, monkeypatch):
    """The send queue belongs to one process. A client can write any
    X-Forwarded-For; only TRUSTED_PROXY decides whether to read it."""
    monkeypatch.setenv("WEB_CONCURRENCY", "4")
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "*")

    serve.main()

    options = started[0][1]
    assert options["workers"] == 1
    assert options["proxy_headers"] is False
