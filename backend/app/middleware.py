"""Plain ASGI middleware."""
from fastapi import HTTPException
from fastapi.responses import JSONResponse

from app.services.uploads import MAX_CONTACT_FILE_BYTES, MAX_RESUME_BYTES, too_large

# Room for the multipart boundaries and part headers around the file.
_MULTIPART_OVERHEAD = 64 * 1024

UPLOAD_LIMITS = {
    "/api/users/resume": MAX_RESUME_BYTES,
    "/api/contacts/upload": MAX_CONTACT_FILE_BYTES,
}


class UploadLimitMiddleware:
    """Stop reading an upload request once it is too big for its route.

    The multipart parser spools the whole body before a route runs, so the
    limit has to be applied to the body as it arrives.
    """

    def __init__(self, app, limits: dict[str, int] = UPLOAD_LIMITS):
        self.app = app
        self.limits = limits

    async def __call__(self, scope, receive, send):
        limit = self.limits.get(scope["path"]) if scope["type"] == "http" else None
        if limit is None:
            return await self.app(scope, receive, send)

        allowed = limit + _MULTIPART_OVERHEAD
        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > allowed:
            error = too_large(limit)
            response = JSONResponse({"detail": error.detail}, status_code=error.status_code)
            return await response(scope, receive, send)

        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > allowed:
                # FastAPI lets HTTPException through its body parsing.
                raise HTTPException(status_code=413, detail=too_large(limit).detail)
            return message

        await self.app(scope, limited_receive, send)
