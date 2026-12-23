import pytest

from app.db_url import async_url, sync_url


def _render(url):
    return url.render_as_string(hide_password=False)


def test_async_url_remote_host_uses_ssl_and_keeps_port_and_no_other_query():
    url = async_url("postgresql://u:p@db.example.com:6543/app?sslmode=require&channel_binding=require")

    assert _render(url) == (
        "postgresql+asyncpg://u:p@db.example.com:6543/app"
        "?prepared_statement_cache_size=0&ssl=require"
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


@pytest.mark.parametrize("query", ["sslmode=disable", "ssl=disable"])
def test_an_explicit_ssl_mode_wins_over_the_default_for_the_host(query):
    """Such as the database service of a Compose network."""
    raw = f"postgresql://u@db:5432/app?{query}"

    assert async_url(raw).query["ssl"] == "disable"
    assert sync_url(raw).query["sslmode"] == "disable"


@pytest.mark.parametrize(
    "raw",
    [
        "not a url hunter2",
        "mysql://u:hunter2@localhost/app",
        "postgresql://u:hunter2@/app",
        "postgresql://u:hunter2@localhost",
        "postgresql://u:hunter2@localhost:port/app",
        "postgresql://u:hunter2@localhost/app?sslmode=sometimes",
    ],
)
def test_an_unusable_url_is_refused_without_repeating_it(raw):
    with pytest.raises(ValueError) as error:
        async_url(raw)

    assert "hunter2" not in str(error.value)
