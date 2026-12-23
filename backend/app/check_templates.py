"""List the saved templates that the current rules would reject.

    python -m app.check_templates

Run it with the application's image or virtualenv before moving a database to
this version. It needs only DATABASE_URL (or ENV_FILE), reads in a read-only
transaction and works on the old schema. It prints template and user ids and the
kind of problem: no names, addresses or template text.

Exit status: 0 nothing found, 1 something found, 2 it could not look.
"""
import contextlib
import sys
from collections.abc import Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection
from sqlalchemy.pool import NullPool

from app.db_url import DatabaseSettings, SettingsError, sync_url
from app.services.template_render import (
    MAX_BODY_LENGTH,
    MAX_SUBJECT_LENGTH,
    TemplateError,
    render_body,
    render_subject,
    validate_template,
)

# Stand-ins for a contact, so that a template is also tried as sending would.
_SAMPLE = {
    name: "Sample Value"
    for name in ("company", "company_name", "recruiter_name", "first_name", "email", "your_name")
}


@contextlib.contextmanager
def read_only_connection(database_url: str) -> Iterator[Connection]:
    """A connection whose one transaction cannot write."""
    engine = create_engine(sync_url(database_url), poolclass=NullPool)
    try:
        with engine.connect() as connection, connection.begin():
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            yield connection
    finally:
        engine.dispose()


def _problem(source: str, max_length: int, render) -> str | None:
    try:
        validate_template(source, max_length=max_length)
        render(source, dict(_SAMPLE))
    except TemplateError as error:
        return error.reason
    return None


def find_problems(connection: Connection) -> tuple[int, list[str]]:
    """How many templates there are, and a line for each rejected field."""
    rows = connection.execute(
        text("SELECT id, user_id, subject, body_html FROM templates ORDER BY id")
    ).all()
    lines = []
    for template_id, user_id, subject, body in rows:
        for field, source, limit, render in (
            ("subject", subject, MAX_SUBJECT_LENGTH, render_subject),
            ("body", body, MAX_BODY_LENGTH, render_body),
        ):
            reason = _problem(source or "", limit, render)
            if reason:
                lines.append(f"template {template_id}  user {user_id}  {field}: {reason}")
    return len(rows), lines


def main() -> int:
    try:
        database_url = DatabaseSettings().database_url
        if not database_url:
            print("DATABASE_URL (or NEON_DB_URL) is not set", file=sys.stderr)
            return 2
        with read_only_connection(database_url) as connection:
            total, lines = find_problems(connection)
    except SettingsError as error:
        print(error, file=sys.stderr)
        return 2
    except Exception as exc:
        # The message can name the database host, so only its kind is printed.
        print(f"Could not read the templates: {type(exc).__name__}", file=sys.stderr)
        return 2
    for line in lines:
        print(line)
    print(f"{total} templates checked, {len(lines)} problems.")
    return 1 if lines else 0


if __name__ == "__main__":
    sys.exit(main())
