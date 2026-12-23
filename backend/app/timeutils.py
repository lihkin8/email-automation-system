"""The one way to read the clock: aware UTC, whatever the server's time zone."""
import datetime


def utcnow() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)
