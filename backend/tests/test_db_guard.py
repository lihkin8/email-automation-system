import pytest

from tests.db_guard import unsafe_reason


@pytest.fixture(autouse=True)
def _no_hostaddr(monkeypatch):
    monkeypatch.delenv("PGHOSTADDR", raising=False)


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+asyncpg://u:p@localhost:5432/app_test",
        "postgresql://u:p@127.0.0.1/test_app",
    ],
)
def test_local_test_databases_are_allowed(url):
    assert unsafe_reason(url) is None


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://u:p@db.example.com/app_test",
        "postgresql://u:p@localhost.example.com/app_test",
        "postgresql://u:p@localhost/app",
        "postgresql://u:p@localhost/app_test?host=db.example.com",
        "postgresql:///app_test",
        "not a url",
    ],
)
def test_anything_else_is_refused(url):
    assert unsafe_reason(url) is not None


def test_hostaddr_override_is_refused(monkeypatch):
    monkeypatch.setenv("PGHOSTADDR", "192.0.2.1")

    assert unsafe_reason("postgresql://u:p@localhost/app_test") is not None
