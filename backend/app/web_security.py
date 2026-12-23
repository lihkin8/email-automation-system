"""Cross-origin rules: allowed origins, the session cookie, CSRF and headers."""
import hmac
from urllib.parse import urlsplit

from fastapi import HTTPException
from fastapi.responses import JSONResponse

from app.config import settings
from app.db_url import LOCAL_HOSTS

SESSION_COOKIE = "session_token"
_DEFAULT_PORTS = {"http": 80, "https": 443}
_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def origin_of(url: str) -> str | None:
    """``scheme://host[:port]`` as a browser writes it, or None if there is none."""
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError:
        return None
    host = parts.hostname
    if parts.scheme not in _DEFAULT_PORTS or not host:
        return None
    if ":" in host:
        host = f"[{host}]"
    suffix = "" if port in (None, _DEFAULT_PORTS[parts.scheme]) else f":{port}"
    return f"{parts.scheme}://{host}{suffix}"


def session_cookie_options() -> dict:
    """Attributes for setting and clearing the session cookie.

    SameSite=Lax when the frontend and API share an origin, or are the same
    local host. Otherwise they are different sites and need None and Secure.
    """
    frontend, base = settings.frontend_url, settings.base_url
    frontend_host = urlsplit(frontend).hostname
    same = origin_of(frontend) == origin_of(base) or (
        frontend_host in LOCAL_HOSTS and frontend_host == urlsplit(base).hostname
    )
    return {
        "httponly": True,
        "samesite": "lax" if same else "none",
        "secure": urlsplit(base).scheme == "https" or not same,
        "path": "/",
    }


def require_shared_token(expected: str, given: str | None) -> None:
    """For routes that machines call. Without a configured token they do not exist."""
    if not expected:
        raise HTTPException(status_code=404, detail="Not Found")
    # Bytes, because compare_digest refuses text that is not ASCII.
    if not hmac.compare_digest((given or "").encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Invalid token")


def session_secret() -> str:
    """The key for the OAuth state cookie."""
    return settings.session_secret or settings.jwt_secret


class CSRFMiddleware:
    """Refuse state-changing requests that another site's page sent.

    Browsers send Origin with such requests; Sec-Fetch-Site covers the rest.
    Clients that are not browsers send neither and have no cookie to abuse.
    """

    def __init__(self, app, allowed_origins: list[str]):
        self.app = app
        self.allowed = frozenset(filter(None, map(origin_of, allowed_origins)))

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] in _UNSAFE_METHODS:
            headers = dict(scope["headers"])
            origin = headers.get(b"origin")
            if origin is not None:
                allowed = origin_of(origin.decode("latin-1")) in self.allowed
            else:
                allowed = headers.get(b"sec-fetch-site") in (
                    None, b"same-origin", b"same-site", b"none",
                )
            if not allowed:
                response = JSONResponse({"detail": "Cross-site request refused"}, status_code=403)
                return await response(scope, receive, send)
        await self.app(scope, receive, send)


class SecurityHeadersMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                message["headers"] = [
                    *message.get("headers", []),
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"strict-origin-when-cross-origin"),
                ]
            await send(message)

        await self.app(scope, receive, send_with_headers)
