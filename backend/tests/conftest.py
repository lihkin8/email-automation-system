"""Set required env vars before any app module is imported.

All Settings fields are required at instantiation time, so we set
dummy values here for fields that aren't exercised in tests.
"""
import base64
import os

# Assigned, not defaulted: a developer's shell must never lead tests to a real
# database. DATABASE_URL beats NEON_DB_URL, including one in a .env file.
os.environ["DATABASE_URL"] = "postgresql+asyncpg://test@localhost/test"
# A file named in a developer's shell would fill in settings the tests leave out.
os.environ.pop("ENV_FILE", None)
os.environ.setdefault("BASE_URL", "http://localhost")
os.environ.setdefault("R2_ACCOUNT_ID", "test")
os.environ.setdefault("R2_ACCESS_KEY_ID", "test")
os.environ.setdefault("R2_SECRET_ACCESS_KEY", "test")
os.environ.setdefault("R2_BUCKET_NAME", "test")
os.environ.setdefault("GOOGLE_CLIENT_ID", "test")
os.environ.setdefault("GOOGLE_CLIENT_SECRET", "test")
os.environ.setdefault("JWT_SECRET", "test-jwt-secret")
os.environ.setdefault("FERNET_KEY", base64.urlsafe_b64encode(bytes(32)).decode())
os.environ.setdefault("FRONTEND_URL", "http://localhost:3000")
