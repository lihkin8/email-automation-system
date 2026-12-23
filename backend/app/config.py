"""Every setting, read from the environment or a .env file in the working folder.

A setting that only one mode needs is required only in that mode. Importing this
module with a missing or invalid setting stops with one message that names them
all and repeats no value.
"""
from typing import Literal
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from pydantic import AliasChoices, Field, ValidationError, model_validator

from app.db_url import DatabaseSettings, parse_url

_NOT_SET = "is not set"


class SettingsError(RuntimeError):
    """The configuration cannot be used."""


def _either(name: str, older: str):
    return Field("", validation_alias=AliasChoices(name, older))


class Settings(DatabaseSettings):
    # Where this app is reached, such as https://app.example.com
    base_url: str = ""
    # Where the frontend is, if it is not served from base_url.
    frontend_url: str = ""
    # More origins that may call the API, comma-separated.
    cors_extra_origins: str = ""
    # The built frontend. Served if it exists, otherwise the app is API-only.
    static_dir: str = ""

    google_client_id: str = ""
    google_client_secret: str = ""
    jwt_secret: str = ""
    fernet_key: str = ""
    # Signs the OAuth state cookie. Empty means jwt_secret is used.
    session_secret: str = ""

    # Resumes go to any S3-compatible service, or to a folder for development.
    storage_backend: Literal["s3", "local"] = "s3"
    local_storage_dir: str = "local-storage"
    # For Cloudflare R2 the account is enough; other services need the endpoint.
    r2_account_id: str = ""
    s3_endpoint_url: str = ""
    s3_region: str = "auto"
    s3_access_key_id: str = _either("s3_access_key_id", "r2_access_key_id")
    s3_secret_access_key: str = _either("s3_secret_access_key", "r2_secret_access_key")
    s3_bucket_name: str = _either("s3_bucket_name", "r2_bucket_name")

    # Opens this soon after sending are kept but not counted.
    tracking_ignore_window_seconds: int = 10
    # Where new emails' pixels point, such as the tracker Worker. base_url if empty.
    tracking_base_url: str = ""
    # Shared secret for /internal/opens. Empty turns that route off.
    tracking_forward_token: str = ""
    # Set only if every request comes through one reverse proxy, which appends
    # the client's address to X-Forwarded-For.
    trusted_proxy: bool = False
    sql_echo: bool = False  # Logs every statement, including its values.

    # Sending. "inline" sends from this process, "cloud_tasks" from requests that
    # Google Cloud Tasks makes, and "none" sends nothing.
    job_backend: Literal["inline", "cloud_tasks", "none"] = "inline"
    send_delay_seconds: float = Field(2.0, ge=0, le=60)
    send_time_budget_seconds: float = Field(240, gt=0)
    sweep_interval_seconds: float = Field(3600, gt=0)  # inline only
    # Shared secret for /internal/jobs/*. Empty turns those routes off.
    internal_job_token: str = ""
    cloud_tasks_queue: str = ""  # projects/P/locations/L/queues/Q
    job_target_url: str = ""  # Where tasks call back; base_url if empty.

    @property
    def s3_endpoint(self) -> str:
        return self.s3_endpoint_url or f"https://{self.r2_account_id}.r2.cloudflarestorage.com"

    @model_validator(mode="after")
    def _complete(self):
        problems = self._problems()
        if problems:
            raise ValueError("; ".join(problems))
        self.frontend_url = self.frontend_url or self.base_url
        return self

    def _problems(self) -> list[str]:
        """Each setting that is missing or cannot work, by its variable name."""
        problems = []
        if not self.database_url:
            problems.append(f"DATABASE_URL (or NEON_DB_URL) {_NOT_SET}")
        else:
            try:
                parse_url(self.database_url)
            except ValueError as error:
                problems.append(f"DATABASE_URL {error}")

        required = ["base_url", "google_client_id", "google_client_secret"]
        required += ["jwt_secret", "fernet_key"]
        if self.job_backend == "cloud_tasks":
            required += ["cloud_tasks_queue", "internal_job_token"]
        problems += [f"{name.upper()} {_NOT_SET}" for name in required if not getattr(self, name)]

        if self.storage_backend == "s3":
            for name, older in (
                ("s3_access_key_id", "R2_ACCESS_KEY_ID"),
                ("s3_secret_access_key", "R2_SECRET_ACCESS_KEY"),
                ("s3_bucket_name", "R2_BUCKET_NAME"),
            ):
                if not getattr(self, name):
                    problems.append(f"{older} (or {name.upper()}) {_NOT_SET}")
            if not (self.r2_account_id or self.s3_endpoint_url):
                problems.append(f"R2_ACCOUNT_ID (or S3_ENDPOINT_URL) {_NOT_SET}")

        for name in ("base_url", "frontend_url", "tracking_base_url", "job_target_url",
                     "s3_endpoint_url"):
            value = getattr(self, name)
            if value and not _is_web_url(value):
                problems.append(f"{name.upper()} must be an http:// or https:// URL")
        if self.fernet_key:
            try:
                Fernet(self.fernet_key.encode())
            except ValueError:
                problems.append("FERNET_KEY is not a Fernet key (32 bytes, URL-safe base64)")
        if self.send_time_budget_seconds <= self.send_delay_seconds:
            problems.append("SEND_TIME_BUDGET_SECONDS must be longer than SEND_DELAY_SECONDS")
        return problems


def _is_web_url(value: str) -> bool:
    try:
        parts = urlsplit(value)
        port = parts.port  # Raises if it is not a number.
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and bool(parts.hostname) and port != 0


def load_settings(**values) -> Settings:
    """``Settings``, or a SettingsError that lists everything wrong with them."""
    try:
        return Settings(**values)
    except ValidationError as error:
        raise SettingsError(_describe(error, values)) from None


def _describe(error: ValidationError, values: dict) -> str:
    # Pydantic stops before the checks between settings if one cannot be read
    # at all, so those are read again with that one at its default.
    unreadable = {str(e["loc"][0]): e["msg"] for e in error.errors() if e["loc"]}
    problems = [f"{name.upper()}: {message}" for name, message in unreadable.items()]
    if unreadable:
        defaults = {
            name: Settings.model_fields[name].default
            for name in unreadable
            if name in Settings.model_fields
        }
        try:
            Settings(**{**values, **defaults})
        except ValidationError as again:
            error = again
        else:
            error = None
    if error is not None:
        for item in error.errors():
            if not item["loc"]:
                problems += item["msg"].removeprefix("Value error, ").split("; ")
    return "Invalid configuration:\n" + "\n".join(f"  - {problem}" for problem in problems)


settings = load_settings()
