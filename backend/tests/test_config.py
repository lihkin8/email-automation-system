"""Settings: what is required, where it is read from and how failures look."""
import base64
import os

import pytest

from app.config import Settings, SettingsError, load_settings
from app.db_url import DatabaseSettings

_VALID = {
    "DATABASE_URL": "postgresql://app@localhost/app",
    "BASE_URL": "http://localhost:8000",
    "GOOGLE_CLIENT_ID": "client",
    "GOOGLE_CLIENT_SECRET": "client-secret",
    "JWT_SECRET": "jwt",
    "FERNET_KEY": base64.urlsafe_b64encode(bytes(32)).decode(),
    "R2_ACCOUNT_ID": "account",
    "R2_ACCESS_KEY_ID": "access",
    "R2_SECRET_ACCESS_KEY": "secret",
    "R2_BUCKET_NAME": "bucket",
}


@pytest.fixture
def environment(monkeypatch):
    """Only what the test sets: nothing from the developer's shell."""
    names = {name.upper() for name in Settings.model_fields} | set(_VALID) | {"NEON_DB_URL"}
    names |= {"S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY", "S3_BUCKET_NAME"}
    for name in list(os.environ):
        if name.upper() in names:
            monkeypatch.delenv(name)

    def set_(without=(), **values):
        for name, value in {**_VALID, **values}.items():
            if name not in without:
                monkeypatch.setenv(name, value)

    return set_


def _load(**kwargs):
    return load_settings(_env_file=None, **kwargs)


def _problems(**kwargs) -> str:
    with pytest.raises(SettingsError) as error:
        _load(**kwargs)
    return str(error.value)


def test_a_complete_environment_loads(environment):
    environment()

    settings = _load()

    assert settings.database_url == _VALID["DATABASE_URL"]
    assert settings.s3_endpoint == "https://account.r2.cloudflarestorage.com"
    assert settings.s3_region == "auto"
    assert settings.s3_access_key_id == "access"


def test_the_frontend_is_on_the_apps_own_origin_unless_told_otherwise(environment):
    environment()
    assert _load().frontend_url == _VALID["BASE_URL"]

    environment(FRONTEND_URL="https://app.example.com")
    assert _load().frontend_url == "https://app.example.com"


def test_every_missing_setting_is_named_at_once(environment):
    environment(without=_VALID)

    message = _problems()

    for name in _VALID:
        assert name in message
    assert "NEON_DB_URL" in message


def test_invalid_settings_are_named_without_printing_any_value(environment):
    environment(
        without=("GOOGLE_CLIENT_ID",),
        DATABASE_URL="mysql://u:hunter2@localhost/app",
        BASE_URL="hunter2.example.com",
        FERNET_KEY="hunter2-not-a-key",
        SEND_DELAY_SECONDS="hunter2",
        JOB_BACKEND="hunter2",
        GOOGLE_CLIENT_SECRET="hunter2",
    )

    message = _problems()

    for name in (
        "DATABASE_URL",
        "BASE_URL",
        "FERNET_KEY",
        "SEND_DELAY_SECONDS",
        "JOB_BACKEND",
        "GOOGLE_CLIENT_ID",
    ):
        assert name in message
    assert "hunter2" not in message


def test_local_storage_needs_no_cloud_settings(environment):
    r2 = [name for name in _VALID if name.startswith("R2_")]
    environment(without=r2, STORAGE_BACKEND="local")

    assert _load().storage_backend == "local"


def test_another_s3_service_is_named_by_its_endpoint(environment):
    environment(
        without=("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID"),
        S3_ENDPOINT_URL="https://s3.example.com",
        S3_REGION="eu-west-1",
        S3_ACCESS_KEY_ID="other",
    )

    settings = _load()

    assert (settings.s3_endpoint, settings.s3_region, settings.s3_access_key_id) == (
        "https://s3.example.com",
        "eu-west-1",
        "other",
    )


@pytest.mark.parametrize(
    "environ, dotenv, expected",
    [
        ({}, {"NEON_DB_URL": "old-file"}, "old-file"),
        ({}, {"NEON_DB_URL": "old-file", "DATABASE_URL": "new-file"}, "new-file"),
        ({"NEON_DB_URL": "old-env"}, {"DATABASE_URL": "new-file"}, "old-env"),
        ({"DATABASE_URL": "new-env"}, {"NEON_DB_URL": "old-file"}, "new-env"),
        ({"NEON_DB_URL": "old-env", "DATABASE_URL": "new-env"}, {}, "new-env"),
        ({"DATABASE_URL": ""}, {"NEON_DB_URL": "old-file"}, "old-file"),
    ],
)
def test_the_environment_beats_env_files_under_either_database_name(
    environment, monkeypatch, tmp_path, environ, dotenv, expected
):
    """Otherwise a URL in a .env file could override the one a command was given."""
    environment(without=_VALID)
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    env_file = tmp_path / ".env"
    env_file.write_text("".join(f"{name}={value}\n" for name, value in dotenv.items()))

    assert DatabaseSettings(_env_file=env_file).database_url == expected


def test_settings_ignores_unknown_dotenv_keys(environment, tmp_path):
    environment(without=_VALID)
    env_file = tmp_path / ".env"
    lines = [f"{name}={value}" for name, value in _VALID.items()]
    lines += ["GMAIL_CREDENTIALS_PATH=unused", "TRACKING_PIXEL_BASE_URL=unused"]
    env_file.write_text("\n".join(lines) + "\n")

    settings = load_settings(_env_file=env_file)

    assert settings.base_url == _VALID["BASE_URL"]
