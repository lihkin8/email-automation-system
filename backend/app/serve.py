"""Start the server the way the container does: ``python -m app.serve``."""
import os

import uvicorn


def main() -> None:
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=int(os.environ.get("PORT") or 8080),
        # One process: the inline send queue lives in its memory.
        workers=1,
        # Uvicorn must not rewrite the client's address from headers the client
        # can write. TRUSTED_PROXY (app/routers/tracking.py) reads the one entry
        # the proxy added.
        proxy_headers=False,
        server_header=False,
    )


if __name__ == "__main__":
    main()
