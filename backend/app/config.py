# app/config.py
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    # Unknown keys are ignored so that a .env (or host) that still defines
    # removed settings does not stop the app from starting.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    neon_db_url: str
    base_url: str
    r2_account_id: str
    r2_access_key_id: str
    r2_secret_access_key: str
    r2_bucket_name: str
    google_client_id: str
    google_client_secret: str
    jwt_secret: str
    fernet_key: str
    # Signs the OAuth state cookie. Empty means jwt_secret is used.
    session_secret: str = ""
    frontend_url: str = "http://localhost:3000"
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

    @model_validator(mode="after")
    def _a_batch_outlasts_the_delay(self):
        if self.send_time_budget_seconds <= self.send_delay_seconds:
            raise ValueError("SEND_TIME_BUDGET_SECONDS must be longer than SEND_DELAY_SECONDS")
        return self

    @model_validator(mode="after")
    def _cloud_tasks_is_configured(self):
        if self.job_backend == "cloud_tasks":
            missing = [
                name.upper()
                for name in ("cloud_tasks_queue", "internal_job_token")
                if not getattr(self, name)
            ]
            if missing:
                raise ValueError(f"JOB_BACKEND=cloud_tasks also needs {', '.join(missing)}")
        return self

settings = Settings()
