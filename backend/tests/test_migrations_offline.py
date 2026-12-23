"""`alembic upgrade head --sql` must work without a database."""
import os
import subprocess
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]


def test_offline_upgrade_emits_sql_for_the_whole_history():
    env = {**os.environ, "NEON_DB_URL": "postgresql+asyncpg://u:p@localhost:1/offline_test"}
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head", "--sql"],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert result.returncode == 0, result.stderr
    for table in ("users", "recruiters", "emails", "email_tracking", "campaigns"):
        assert f"CREATE TABLE {table} (" in result.stdout
