# app/config.py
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
    tracking_ignore_window_seconds: int = 10
    sql_echo: bool = False  # Logs every statement, including its values.

settings = Settings()
