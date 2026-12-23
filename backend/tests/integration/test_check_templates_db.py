"""The pre-migration report of templates the rules would reject."""
import os
import subprocess
import sys

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

import seed
from app.check_templates import read_only_connection
from app.models import Template
from conftest import BACKEND_DIR

PRIVATE = "Zebedee"


def _run(database_url: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "app.check_templates"],
        cwd=BACKEND_DIR,
        env={**os.environ, "DATABASE_URL": database_url},
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.mark.asyncio
async def test_lists_rejected_templates_by_id_and_reason_only(session, user, database_url):
    good = await seed.template(session, user.id)
    loop = await seed.template(
        session, user.id, name=PRIVATE,
        body_html=f"{{% for x in y %}}{PRIVATE}{{% endfor %}}",
    )
    broken = await seed.template(session, user.id, name=PRIVATE, subject=f"{{{{ {PRIVATE} ")
    filtered = await seed.template(
        session, user.id, body_html=f"{{{{ company|{PRIVATE} }}}}"
    )
    unrenderable = await seed.template(session, user.id, body_html="{{ company|int + 1 }}")
    failing = await seed.template(session, user.id, body_html="{{ 'x' in 5 }}")

    result = _run(database_url)

    assert result.returncode == 1, result.stderr
    lines = result.stdout.splitlines()
    assert f"template {loop.id}  user {user.id}  body: unsupported construct (For)" in lines
    assert f"template {broken.id}  user {user.id}  subject: syntax error on line 1" in lines
    assert f"template {filtered.id}  user {user.id}  body: unsupported filter" in lines
    assert f"template {unrenderable.id}  user {user.id}  body: unsupported construct (Add)" in lines
    assert f"template {failing.id}  user {user.id}  body: fails to render" in lines
    assert not [line for line in lines if line.startswith(f"template {good.id} ")]
    assert lines[-1] == "6 templates checked, 5 problems."
    for private in (PRIVATE, "Intro", user.email, user.name):
        assert private not in result.stdout + result.stderr


@pytest.mark.asyncio
async def test_says_so_when_there_is_nothing_to_fix(session, user, database_url):
    await seed.template(session, user.id)

    result = _run(database_url)

    assert (result.returncode, result.stdout) == (0, "1 templates checked, 0 problems.\n")


@pytest.mark.asyncio
async def test_its_connection_cannot_write(session, user, database_url):
    await seed.template(session, user.id)

    with read_only_connection(database_url) as connection:
        with pytest.raises(DBAPIError, match="read-only transaction"):
            connection.execute(text("DELETE FROM templates"))

    assert await session.scalar(select(func.count(Template.id))) == 1


def test_an_unreachable_database_is_reported_without_its_address():
    result = _run("postgresql://someone@localhost:1/nothing_test")

    assert result.returncode == 2
    assert result.stderr == "Could not read the templates: OperationalError\n"
