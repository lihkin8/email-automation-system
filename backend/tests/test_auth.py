"""Session tokens, the session cookie and cross-site request protection."""
import base64
import datetime
import hashlib
import hmac
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.config import Settings, settings
from app.main import app
from app.services.auth_service import create_jwt, decode_jwt
from app.web_security import session_cookie_options, session_secret

FRONTEND = "http://localhost:3000"  # FRONTEND_URL in conftest.
FAR_FUTURE = 4_102_444_800


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _jose_token(claims: dict, secret: str, algorithm: str = "HS256") -> str:
    """A token laid out exactly as python-jose, which signed the earlier ones, did it."""
    header = {"alg": algorithm, "typ": "JWT"}
    signing_input = ".".join(
        _b64(json.dumps(part, separators=(",", ":")).encode()) for part in (header, claims)
    )
    digest = {"HS256": hashlib.sha256, "HS512": hashlib.sha512}[algorithm]
    return f"{signing_input}.{_b64(hmac.new(secret.encode(), signing_input.encode(), digest).digest())}"


def test_tokens_issued_before_the_switch_still_work():
    token = _jose_token({"sub": "42", "exp": FAR_FUTURE}, settings.jwt_secret)

    assert decode_jwt(token)["sub"] == "42"


def test_new_tokens_expire_in_a_week():
    claims = decode_jwt(create_jwt(7))

    week = datetime.datetime.now(datetime.UTC) + datetime.timedelta(days=7)
    assert claims["sub"] == "7"
    assert abs(claims["exp"] - week.timestamp()) < 60


@pytest.mark.parametrize(
    "token",
    [
        "junk",
        _jose_token({"sub": "1", "exp": 1}, "test-jwt-secret"),
        _jose_token({"sub": "1", "exp": FAR_FUTURE}, "another-secret"),
        _jose_token({"sub": "1", "exp": FAR_FUTURE}, "test-jwt-secret", "HS512"),
        _jose_token({"sub": "1"}, "test-jwt-secret"),
        _jose_token({"exp": FAR_FUTURE}, "test-jwt-secret"),
        _b64(b'{"alg":"none"}') + "." + _b64(b'{"sub":"1","exp":4102444800}') + ".",
    ],
)
def test_bad_tokens_are_refused(token):
    with pytest.raises(HTTPException) as error:
        decode_jwt(token)
    assert error.value.status_code == 401


def test_session_secret_falls_back_to_the_jwt_secret(monkeypatch):
    assert Settings.model_fields["session_secret"].default == ""
    monkeypatch.setattr(settings, "session_secret", "")
    assert session_secret() == settings.jwt_secret
    monkeypatch.setattr(settings, "session_secret", "separate")
    assert session_secret() == "separate"


@pytest.mark.parametrize(
    "frontend, base, same_site, secure",
    [
        # Today's production: two different sites.
        ("https://app.example.net", "https://api.example.org", "none", True),
        ("https://app.example.com", "https://app.example.com", "lax", True),
        ("https://app.example.com/", "https://app.example.com:443", "lax", True),
        ("http://localhost:5173", "http://localhost:8000", "lax", False),
        ("http://127.0.0.1:5173", "http://127.0.0.1:8000", "lax", False),
        ("http://127.0.0.1:5173", "http://localhost:8000", "none", True),
        ("http://app.example.com", "https://app.example.com", "none", True),
    ],
)
def test_cookie_policy_follows_the_urls(monkeypatch, frontend, base, same_site, secure):
    monkeypatch.setattr(settings, "frontend_url", frontend)
    monkeypatch.setattr(settings, "base_url", base)

    options = session_cookie_options()

    assert (options["samesite"], options["secure"]) == (same_site, secure)
    assert options["httponly"] is True and options["path"] == "/"


def _attributes(header: str) -> set[str]:
    """The cookie's attributes, without its value and lifetime."""
    parts = (part.strip().lower() for part in header.split(";")[1:])
    return {part for part in parts if not part.startswith(("max-age", "expires"))}


@pytest.mark.parametrize("base", ["http://localhost:8000", "https://api.example.org"])
def test_logout_clears_the_cookie_the_way_login_set_it(monkeypatch, base):
    monkeypatch.setattr(settings, "base_url", base)
    client = TestClient(app, follow_redirects=False)
    google = AsyncMock(return_value={"userinfo": {"sub": "g", "email": "a@example.com"}})
    with patch("app.routers.auth.oauth.google.authorize_access_token", google), patch(
        "app.routers.auth.UserRepository"
    ) as repository:
        repository.return_value.upsert = AsyncMock(return_value=MagicMock(id=1))
        login = client.get("/auth/callback").headers["set-cookie"]
    logout = client.post("/auth/logout").headers["set-cookie"]

    assert login.startswith("session_token=ey")
    assert logout.startswith('session_token=""')
    assert "max-age=0" in logout.lower()
    assert _attributes(login) == _attributes(logout)


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
@pytest.mark.parametrize(
    "headers, blocked",
    [
        ({}, False),
        ({"Origin": FRONTEND}, False),
        ({"Origin": "http://localhost"}, False),  # BASE_URL's own origin.
        ({"Origin": FRONTEND, "Sec-Fetch-Site": "cross-site"}, False),
        ({"Origin": "https://evil.example.com"}, True),
        ({"Origin": "null"}, True),
        ({"Origin": FRONTEND + ".evil.example.com"}, True),
        ({"Sec-Fetch-Site": "cross-site"}, True),
        ({"Sec-Fetch-Site": "same-origin"}, False),
        ({"Sec-Fetch-Site": "same-site"}, False),
        ({"Sec-Fetch-Site": "none"}, False),
    ],
)
def test_writes_from_other_sites_are_blocked(method, headers, blocked):
    response = getattr(TestClient(app), method)("/auth/logout", headers=headers)

    assert (response.status_code == 403) is blocked


def test_reads_are_not_blocked_and_responses_are_hardened():
    response = TestClient(app).get("/health", headers={"Origin": "https://evil.example.com"})

    assert response.status_code == 200
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert "strict-transport-security" not in response.headers
