"""The migration history, run against a real database."""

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
