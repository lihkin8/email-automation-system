"""Test only: run the app with Gmail replaced by a local stand-in.

    python launch_app.py                  serve, as `python -m app.serve` does
    python launch_app.py seed GOOGLE_ID   create a user, print its id and session

The app has no setting for Gmail's address and no test login. This file, which
is not part of the image, patches the one and calls the app's own code for the
other.
"""
import asyncio
import json
import os
import secrets
import sys
from urllib.parse import urlsplit


def serve() -> None:
    from app.serve import main
    from app.services import email_service

    gmail = os.environ["E2E_GMAIL_URL"]
    if urlsplit(gmail).hostname != "127.0.0.1":
        raise SystemExit("E2E_GMAIL_URL must be on 127.0.0.1")
    email_service.TOKEN_URL = f"{gmail}/token"
    email_service.SEND_URL = f"{gmail}/send"
    main()


async def seed(google_id: str) -> None:
    from app.database import get_session
    from app.repositories import UserRepository
    from app.services.auth_service import create_jwt, encrypt_token

    async for session in get_session():
        user = await UserRepository(session).upsert(
            google_id=google_id,
            email=f"{google_id}@example.com",
            name="Sam Sender",
            avatar_url=None,
            encrypted_refresh_token=encrypt_token(secrets.token_urlsafe(24)),
        )
        print(json.dumps({"id": user.id, "session": create_jwt(user.id)}))


if __name__ == "__main__":
    if sys.argv[1:2] == ["seed"]:
        asyncio.run(seed(sys.argv[2]))
    else:
        serve()
