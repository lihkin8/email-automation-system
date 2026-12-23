"""Settings must tolerate keys left behind in older .env files."""
from app.config import Settings

_REQUIRED = [
    "NEON_DB_URL",
    "BASE_URL",
    "R2_ACCOUNT_ID",
    "R2_ACCESS_KEY_ID",
    "R2_SECRET_ACCESS_KEY",
    "R2_BUCKET_NAME",
    "GOOGLE_CLIENT_ID",
    "GOOGLE_CLIENT_SECRET",
    "JWT_SECRET",
    "FERNET_KEY",
]


def test_settings_ignores_unknown_dotenv_keys(tmp_path, monkeypatch):
    for name in _REQUIRED:
        monkeypatch.delenv(name, raising=False)
    env_file = tmp_path / ".env"
    lines = [f"{name}=from-file" for name in _REQUIRED]
    lines += ["GMAIL_CREDENTIALS_PATH=unused", "TRACKING_PIXEL_BASE_URL=unused"]
    env_file.write_text("\n".join(lines) + "\n")

    settings = Settings(_env_file=env_file)

    assert settings.base_url == "from-file"
