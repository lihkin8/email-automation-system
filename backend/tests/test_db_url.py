import pytest

from app.db_url import async_url, sync_url


def _render(url):
    return url.render_as_string(hide_password=False)


def test_async_url_remote_host_uses_ssl_and_ignores_port_and_query():
    url = async_url("postgresql://u:p@db.example.com:6543/app?sslmode=require&channel_binding=require")

    assert _render(url) == (
        "postgresql+asyncpg://u:p@db.example.com/app?prepared_statement_cache_size=0&ssl=require"
    )


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "[::1]"])
def test_async_url_local_host_has_no_ssl_and_keeps_port(host):
    url = async_url(f"postgresql+asyncpg://u:p@{host}:55432/app")

    assert url.port == 55432
    assert url.query["ssl"] == "disable"


def test_async_url_keeps_percent_encoded_password():
    url = async_url("postgresql://u:p%40ss%2Fword@db.example.com/app")

    assert url.password == "p@ss/word"


def test_sync_url_translates_asyncpg_options():
    url = sync_url(
        "postgresql+asyncpg://u:p@db.example.com:5432/app?ssl=require&prepared_statement_cache_size=0"
    )

    assert _render(url) == "postgresql+psycopg2://u:p@db.example.com:5432/app?sslmode=require"


def test_sync_url_keeps_libpq_options():
    url = sync_url("postgresql://u:p@db.example.com/app?sslmode=require&channel_binding=require")

    assert dict(url.query) == {"sslmode": "require", "channel_binding": "require"}
