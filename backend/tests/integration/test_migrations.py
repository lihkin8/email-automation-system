"""The migration history, run against a real database."""
import datetime

_APP_TABLES = {
    "users",
    "recruiters",
    "emails",
    "email_tracking",
    "contact_lists",
    "templates",
    "campaigns",
}


def _tables(sql):
    return {row[0] for row in sql("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")}


def _enum_types(sql):
    return {row[0] for row in sql("SELECT typname FROM pg_type WHERE typtype = 'e'")}


def test_upgrade_builds_an_empty_database(empty_database, alembic, sql):
    alembic("upgrade", "head")

    assert _tables(sql) == _APP_TABLES | {"alembic_version"}
    assert "(head)" in alembic("current")


def test_downgrade_to_base_and_upgrade_again(empty_database, alembic, sql):
    alembic("upgrade", "head")
    alembic("downgrade", "base")

    assert _tables(sql) == {"alembic_version"}
    assert _enum_types(sql) == set()

    alembic("upgrade", "head")
    assert _tables(sql) == _APP_TABLES | {"alembic_version"}


def test_models_match_the_migrated_schema(empty_database, alembic):
    alembic("upgrade", "head")

    # Fails with the list of differences if autogenerate would change anything.
    assert "No new upgrade operations detected" in alembic("check")


def test_upgrade_adopts_tables_created_before_alembic(empty_database, alembic, sql):
    sql(
        "CREATE TYPE emailtype AS ENUM ('MAIN', 'FOLLOW_UP')",
        "CREATE TYPE emailstatus AS ENUM ('PENDING', 'SENT', 'FAILED')",
        "CREATE TABLE recruiters (id SERIAL PRIMARY KEY, name VARCHAR(255) NOT NULL,"
        " email VARCHAR(255) NOT NULL UNIQUE, company VARCHAR(255) NOT NULL,"
        " created_at TIMESTAMP)",
        "CREATE TABLE emails (id SERIAL PRIMARY KEY,"
        " recruiter_id INTEGER NOT NULL REFERENCES recruiters (id),"
        " email_type emailtype NOT NULL, subject VARCHAR(255) NOT NULL,"
        " status emailstatus NOT NULL, tracking_id VARCHAR(255) UNIQUE,"
        " created_at TIMESTAMP, is_opened BOOLEAN)",
        "CREATE TABLE email_tracking (id SERIAL PRIMARY KEY,"
        " email_id INTEGER NOT NULL REFERENCES emails (id), opened_at TIMESTAMP,"
        " user_agent VARCHAR(512), ip_address VARCHAR(45))",
        "INSERT INTO recruiters (name, email, company) VALUES ('A', 'a@example.com', 'Acme')",
    )

    alembic("upgrade", "head")

    assert sql("SELECT email, user_id FROM recruiters") == [("a@example.com", None)]


def _legacy_rows(sql):
    """A campaign with one sent email and one left PENDING by a send that died."""
    sql(
        "INSERT INTO users (google_id, email, name) VALUES ('g', 'o@example.com', 'O')",
        "INSERT INTO contact_lists (user_id, name, source) VALUES (1, 'L', 'TEXT_FILE')",
        "INSERT INTO recruiters (user_id, contact_list_id, name, email, company)"
        " VALUES (1, 1, 'A', 'a@example.com', 'Acme')",
        "INSERT INTO templates (user_id, name, type, subject, body_html)"
        " VALUES (1, 'T', 'MAIN', 's', 'b')",
        "INSERT INTO campaigns (user_id, name, template_id, contact_list_id, status)"
        " VALUES (1, 'C', 1, 1, 'RUNNING')",
        "INSERT INTO emails (user_id, campaign_id, recruiter_id, email_type, subject, status,"
        " tracking_id) VALUES (1, 1, 1, 'MAIN', 's', 'PENDING', 'a'),"
        " (1, 1, 1, 'MAIN', 's', 'SENT', 'b')",
    )


def test_queue_migration_neutralises_emails_left_pending(empty_database, alembic, sql):
    alembic("upgrade", "0011")
    _legacy_rows(sql)

    alembic("upgrade", "head")

    rows = sql("SELECT tracking_id, status::text, last_error FROM emails ORDER BY tracking_id")
    assert rows[0][:2] == ("a", "FAILED")
    assert "unknown" in rows[0][2].lower()
    assert rows[1] == ("b", "SENT", None)
    assert sql("SELECT auto_follow_up FROM campaigns") == [(False,)]
    assert sql("SELECT attempts, dedupe_key, body_html FROM emails") == [(0, None, None)] * 2


def test_queue_migrations_can_be_undone_with_emails_mid_send(empty_database, alembic, sql):
    alembic("upgrade", "head")
    _legacy_rows(sql)
    sql("UPDATE emails SET status = 'SENDING' WHERE tracking_id = 'a'")

    alembic("downgrade", "0011")

    assert sql("SELECT status::text FROM emails WHERE tracking_id = 'a'") == [("FAILED",)]
    labels = sql("SELECT unnest(enum_range(NULL::emailstatus))::text")
    assert [row[0] for row in labels] == ["PENDING", "SENT", "FAILED"]

    alembic("upgrade", "head")
    assert "No new upgrade operations detected" in alembic("check")


def test_open_tracking_migration_backfills_the_first_open(empty_database, alembic, sql):
    alembic("upgrade", "0013")
    _legacy_rows(sql)
    sql(
        "UPDATE emails SET is_opened = true WHERE tracking_id = 'b'",
        "INSERT INTO email_tracking (user_id, email_id, opened_at) VALUES"
        " (1, 2, '2026-01-02 10:00+00'), (1, 2, '2026-01-01 09:00+00')",
    )

    alembic("upgrade", "head")

    rows = sql("SELECT tracking_id, first_opened_at FROM emails ORDER BY tracking_id")
    assert rows[0] == ("a", None)
    assert rows[1][1] == datetime.datetime(2026, 1, 1, 9, tzinfo=datetime.UTC)
    assert sql("SELECT DISTINCT likely_automatic, event_id FROM email_tracking") == [(False, None)]


def test_open_tracking_downgrade_drops_automatic_opens(empty_database, alembic, sql):
    alembic("upgrade", "head")
    _legacy_rows(sql)
    sql(
        "INSERT INTO email_tracking (user_id, email_id, likely_automatic)"
        " VALUES (1, 2, true), (1, 2, false)"
    )

    alembic("downgrade", "0013")

    # The older code never stored automatic opens and would count them.
    assert sql("SELECT count(*) FROM email_tracking") == [(1,)]
    alembic("upgrade", "head")
    assert "No new upgrade operations detected" in alembic("check")
