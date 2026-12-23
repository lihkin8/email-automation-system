# tests/test_storage.py
import base64
import os
import re
from unittest.mock import patch, MagicMock
from app.services.storage import upload_resume, delete_resume, get_presigned_url


def _make_client():
    """Return a mock boto3 S3 client."""
    return MagicMock()


# Every required setting, so these tests do not depend on a developer's .env file.
_FULL_ENV = {
    "DATABASE_URL": "postgresql://test@localhost/test",
    "BASE_URL": "http://localhost",
    "R2_ACCOUNT_ID": "abc123",
    "R2_ACCESS_KEY_ID": "key123",
    "R2_SECRET_ACCESS_KEY": "secret123",
    "R2_BUCKET_NAME": "email-automation-resumes",
    "GOOGLE_CLIENT_ID": "test",
    "GOOGLE_CLIENT_SECRET": "test",
    "JWT_SECRET": "test-jwt-secret",
    "FERNET_KEY": base64.urlsafe_b64encode(bytes(32)).decode(),
}


def test_settings_has_r2_fields():
    """The Settings class can be instantiated with R2 config from environment variables."""
    with patch.dict(os.environ, _FULL_ENV, clear=True):
        from app.config import Settings
        s = Settings(_env_file=None)
        assert s.r2_account_id == "abc123"
        assert s.s3_access_key_id == "key123"
        assert s.s3_secret_access_key == "secret123"
        assert s.s3_bucket_name == "email-automation-resumes"


def test_s3_client_is_configured():
    """storage.py exports a boto3 S3 client pointed at R2."""
    with patch.dict(os.environ, _FULL_ENV, clear=True):
        import importlib
        import app.config as config_module
        importlib.reload(config_module)

        import app.services.storage as storage_module
        importlib.reload(storage_module)

        client = storage_module.s3_client
        # boto3 S3 client stores endpoint in its meta
        endpoint = client.meta.endpoint_url
        assert endpoint == "https://abc123.r2.cloudflarestorage.com"


def test_upload_resume_calls_put_object():
    mock_client = _make_client()
    with patch("app.services.storage.s3_client", mock_client), \
         patch("app.services.storage.settings") as mock_settings:
        mock_settings.s3_bucket_name = "test-bucket"
        key = upload_resume(42, b"pdf bytes", "pdf")

    assert re.fullmatch(r"resumes/42/[0-9a-f]{32}\.pdf", key)
    mock_client.put_object.assert_called_once_with(
        Bucket="test-bucket", Key=key, Body=b"pdf bytes"
    )


def test_delete_resume_calls_delete_object():
    mock_client = _make_client()
    with patch("app.services.storage.s3_client", mock_client), \
         patch("app.services.storage.settings") as mock_settings:
        mock_settings.s3_bucket_name = "test-bucket"
        result = delete_resume("resumes/42/cv.pdf")

    assert result is None
    mock_client.delete_object.assert_called_once_with(
        Bucket="test-bucket", Key="resumes/42/cv.pdf"
    )


def test_get_presigned_url_calls_generate_presigned_url():
    mock_client = _make_client()
    mock_client.generate_presigned_url.return_value = "https://r2.example.com/presigned"
    with patch("app.services.storage.s3_client", mock_client), \
         patch("app.services.storage.settings") as mock_settings:
        mock_settings.s3_bucket_name = "test-bucket"
        url = get_presigned_url("resumes/42/cv.pdf")

    assert url == "https://r2.example.com/presigned"
    mock_client.generate_presigned_url.assert_called_once_with(
        "get_object",
        Params={"Bucket": "test-bucket", "Key": "resumes/42/cv.pdf"},
        ExpiresIn=3600,
    )


def test_get_presigned_url_respects_custom_expires_in():
    mock_client = _make_client()
    mock_client.generate_presigned_url.return_value = "https://r2.example.com/presigned"
    with patch("app.services.storage.s3_client", mock_client), \
         patch("app.services.storage.settings") as mock_settings:
        mock_settings.s3_bucket_name = "test-bucket"
        get_presigned_url("resumes/42/cv.pdf", expires_in=7200)
    mock_client.generate_presigned_url.assert_called_once_with(
        "get_object",
        Params={"Bucket": "test-bucket", "Key": "resumes/42/cv.pdf"},
        ExpiresIn=7200,
    )
