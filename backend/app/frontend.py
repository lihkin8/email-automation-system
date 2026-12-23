"""Serve the built React app from the API's origin, when there is a build.

Only requests that no route matched come here, so the API behaves the same with
and without it.
"""
import stat
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

# Where the container puts the build if STATIC_DIR does not say.
DEFAULT_DIRECTORY = Path(__file__).resolve().parents[1] / "static"

# First path segments that belong to the API. A wrong path there is an error,
# not one of the frontend's pages.
_API_SEGMENTS = frozenset({"api", "auth", "track", "internal", "health"})

# Styles are inline in email previews, and some components add <style> tags.
# Avatars and template images are remote. canvas-confetti runs a blob worker.
_CONTENT_SECURITY_POLICY = "; ".join(
    [
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: https:",
        "font-src 'self' data:",
        "connect-src 'self'",
        "worker-src 'self' blob:",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ]
)


class Frontend:
    def __init__(self, directory: Path, not_found, *, https: bool):
        self.files = StaticFiles(directory=directory)
        self.not_found = not_found
        self.page_headers = {
            # Always checked, so a new deploy's asset names are picked up.
            "Cache-Control": "no-cache",
            "Content-Security-Policy": _CONTENT_SECURITY_POLICY,
            "X-Frame-Options": "DENY",
            "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
        }
        if https:
            self.page_headers["Strict-Transport-Security"] = "max-age=31536000"

    async def __call__(self, scope, receive, send):
        response = self._response(scope)
        if response is None:
            return await self.not_found(scope, receive, send)
        await response(scope, receive, send)

    def _response(self, scope):
        if scope["type"] != "http" or scope["method"] not in ("GET", "HEAD"):
            return None
        path = scope["path"].strip("/")
        segments = path.split("/")
        if segments[0] in _API_SEGMENTS:
            return None

        found = self._find(path)
        if found is None:
            # A missing file must not get the page: a browser would run or cache
            # it as that file. Anything else is one of the app's own routes.
            if segments[0] == "assets" or "." in segments[-1]:
                return None
            found = self._find("index.html")
            if found is None:
                return None
        full_path, stat_result = found

        response = self.files.file_response(full_path, stat_result, scope)
        if full_path.endswith(".html"):
            response.headers.update(self.page_headers)
        elif segments[0] == "assets":
            # Vite puts a hash of the content in these names.
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            response.headers["Cache-Control"] = "public, max-age=3600"
        return response

    def _find(self, path: str):
        try:
            # Refuses anything that resolves to a place outside the directory.
            full_path, stat_result = self.files.lookup_path(path)
        except (OSError, ValueError):  # Such as a NUL byte or a very long name.
            return None
        if stat_result is None or not stat.S_ISREG(stat_result.st_mode):
            return None
        return full_path, stat_result


def install_frontend(app: FastAPI, directory: Path, *, https: bool) -> bool:
    """Serve ``directory`` if it holds a build. Returns whether it does."""
    if not (directory / "index.html").is_file():
        return False
    app.router.default = Frontend(directory, app.router.default, https=https)
    return True
