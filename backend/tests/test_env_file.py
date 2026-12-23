"""ENV_FILE: every secret in one mounted file."""
import os
import secrets
import subprocess
import sys
from pathlib import Path

import pytest

from app.config import load_settings
from app.db_url import DatabaseSettings, SettingsError

BACKEND_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture
def mounted(tmp_path, monkeypatch):
    """Write a settings file and name it in ENV_FILE."""

    def write(text: str) -> Path:
        path = tmp_path / "app.env"
        path.write_text(text, encoding="utf-8")
        monkeypatch.setenv("ENV_FILE", str(path))
        return path

    return write


def test_the_named_file_supplies_what_the_environment_does_not(mounted, monkeypatch):
    secret = secrets.token_hex(16)
    mounted(f"JWT_SECRET={secret}\n")
    monkeypatch.delenv("JWT_SECRET", raising=False)

    assert load_settings().jwt_secret == secret


def test_the_environment_wins_over_the_file(mounted, monkeypatch):
    mounted("BASE_URL=https://from-file.example.org\n")
    monkeypatch.setenv("BASE_URL", "https://from-environment.example.org")

    assert load_settings().base_url == "https://from-environment.example.org"


def test_the_named_file_replaces_the_local_one(mounted, tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("TRACKING_BASE_URL=https://local.example.org\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("TRACKING_BASE_URL", raising=False)
    mounted("\n")

    assert load_settings().tracking_base_url == ""


@pytest.mark.parametrize("read", [load_settings, DatabaseSettings])
def test_a_missing_named_file_is_said_clearly(read, tmp_path, monkeypatch):
    missing = tmp_path / "not-there.env"
    monkeypatch.setenv("ENV_FILE", str(missing))

    with pytest.raises(SettingsError, match="ENV_FILE is .*not-there.env, which cannot be read"):
        read()


def test_a_file_that_is_not_text_is_refused_without_quoting_it(tmp_path, monkeypatch):
    path = tmp_path / "app.env"
    path.write_bytes(b"JWT_SECRET=\xff\xfe-do-not-repeat")
    monkeypatch.setenv("ENV_FILE", str(path))

    with pytest.raises(SettingsError) as caught:
        load_settings()

    assert "not a UTF-8 text file" in str(caught.value)
    assert "do-not-repeat" not in str(caught.value)


def test_a_bad_value_in_the_file_is_not_repeated(mounted, monkeypatch):
    secret = secrets.token_hex(16)
    mounted(f"FERNET_KEY={secret}\n")
    monkeypatch.delenv("FERNET_KEY", raising=False)

    with pytest.raises(SettingsError) as caught:
        load_settings()

    assert "FERNET_KEY" in str(caught.value)
    assert secret not in str(caught.value)


def _alembic(env_file: Path) -> subprocess.CompletedProcess:
    env = {**os.environ, "ENV_FILE": str(env_file)}
    env.pop("DATABASE_URL", None)
    env.pop("NEON_DB_URL", None)
    return subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head", "--sql"],
        cwd=BACKEND_DIR, env=env, capture_output=True, text=True, timeout=60,
    )


def test_migrations_read_the_same_file(tmp_path):
    path = tmp_path / "app.env"
    path.write_text("DATABASE_URL=postgresql://u@localhost:1/from_file_test\n")

    result = _alembic(path)

    assert result.returncode == 0, result.stderr
    assert "CREATE TABLE users (" in result.stdout


def test_migrations_stop_clearly_without_the_named_file(tmp_path):
    result = _alembic(tmp_path / "not-there.env")

    assert result.returncode != 0
    assert "cannot be read" in result.stderr
    assert "Traceback" not in result.stderr
