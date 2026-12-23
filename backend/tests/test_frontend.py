"""Serving the built frontend next to the API."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.frontend import install_frontend

INDEX = "<!doctype html><div id=root></div>"


@pytest.fixture
def build(tmp_path):
    root = tmp_path / "static"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text(INDEX)
    (root / "assets" / "index-abc123.js").write_text("console.log(1)")
    (root / "favicon.ico").write_bytes(b"icon")
    (tmp_path / "secret.txt").write_text("do not serve")
    (root / "linked.txt").symlink_to(tmp_path / "secret.txt")
    return root


def _client(directory, https=False):
    app = FastAPI()

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.post("/api/things")
    async def things():
        return {}

    install_frontend(app, directory, https=https)
    return TestClient(app)


@pytest.mark.parametrize(
    "path", ["/", "/index.html", "/campaigns", "/contacts/import", "/login?next=1", "/settings/"]
)
def test_pages_and_deep_links_get_the_app(build, path):
    response = _client(build).get(path)

    assert response.status_code == 200
    assert response.text == INDEX
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-cache"


def test_hashed_assets_are_cached_for_good(build):
    response = _client(build).get("/assets/index-abc123.js")

    assert response.text == "console.log(1)"
    assert response.headers["cache-control"] == "public, max-age=31536000, immutable"


def test_other_files_are_cached_briefly(build):
    response = _client(build).get("/favicon.ico")

    assert response.content == b"icon"
    assert response.headers["cache-control"] == "public, max-age=3600"


def test_an_unchanged_page_is_not_sent_again(build):
    client = _client(build)
    etag = client.get("/").headers["etag"]

    assert client.get("/", headers={"If-None-Match": etag}).status_code == 304


def test_head_is_answered(build):
    assert _client(build).head("/campaigns").status_code == 200


@pytest.mark.parametrize(
    "path",
    [
        "/assets/index-old999.js",  # Gone after a new deploy.
        "/assets/nothing",
        "/logo.png",
        "/api",
        "/api/nothing",
        "/auth/nothing",
        "/track/nothing",
        "/internal/nothing",
        "/health/nothing",
    ],
)
def test_what_is_missing_is_a_404_and_not_the_app(build, path):
    response = _client(build).get(path)

    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}


@pytest.mark.parametrize(
    "path",
    [
        "/%2e%2e/secret.txt",
        "/assets/%2e%2e/%2e%2e/secret.txt",
        "/..%5csecret.txt",
        "/linked.txt",
        "/x%00.txt",
        "/" + "a" * 5000 + ".js",
    ],
)
def test_nothing_outside_the_build_is_served(build, path):
    response = _client(build).get(path)

    assert response.status_code == 404
    assert "do not serve" not in response.text


def test_an_absolute_path_is_only_an_unknown_page(build):
    assert _client(build).get("/%2fetc/passwd").text == INDEX


def test_a_route_keeps_its_method_error(build):
    client = _client(build)

    assert client.get("/api/things").status_code == 405
    assert client.post("/campaigns").status_code == 404
    assert client.get("/health").json() == {"status": "ok"}


def test_pages_carry_security_headers(build):
    headers = _client(build, https=True).get("/campaigns").headers

    policy = headers["content-security-policy"]
    assert "default-src 'self'" in policy
    assert "script-src 'self';" in policy
    assert "frame-ancestors 'none'" in policy
    assert headers["x-frame-options"] == "DENY"
    assert headers["strict-transport-security"] == "max-age=31536000"


def test_plain_http_is_not_pinned_to_https(build):
    assert "strict-transport-security" not in _client(build).get("/").headers


def test_without_a_build_the_app_is_api_only(tmp_path):
    client = _client(tmp_path / "missing")

    assert client.get("/campaigns").status_code == 404
    assert client.get("/health").status_code == 200
