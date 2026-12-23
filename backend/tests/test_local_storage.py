"""The development storage folder: safe paths, and files only for their owner."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.services import storage
from app.services.auth_service import get_current_user

PDF = b"%PDF-1.4 resume"


@pytest.fixture
def folder(tmp_path, monkeypatch):
    root = tmp_path / "files"
    monkeypatch.setattr(settings, "storage_backend", "local")
    monkeypatch.setattr(settings, "local_storage_dir", str(root))
    yield root
    app.dependency_overrides.clear()


def _as_user(**fields):
    user = SimpleNamespace(**{"id": 7, "resume_url": None, "resume_filename": None, **fields})
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


def test_a_file_can_be_saved_read_and_deleted(folder):
    key = storage.upload_resume(7, PDF, "pdf")

    assert (folder / key).read_bytes() == PDF
    assert storage.download_resume(key)[0] == PDF
    storage.delete_resume(key)
    assert not (folder / key).exists()
    storage.delete_resume(key)  # Already gone is not an error.


@pytest.mark.parametrize(
    "key", ["../outside", "resumes/../../outside", "/etc/passwd", "", ".", "resumes/7/\x00"]
)
def test_a_key_cannot_leave_the_folder(folder, key):
    for call in (storage.download_resume, storage.delete_resume):
        with pytest.raises(ValueError):
            call(key)


def test_the_link_points_at_the_apps_own_route(folder):
    url = storage.get_presigned_url("resumes/7/a.pdf", filename="cv.pdf")

    assert url == f"{settings.base_url}/api/users/resume/file"


def test_the_owner_can_download_their_resume(folder):
    key = storage.upload_resume(7, PDF, "pdf")

    response = _as_user(resume_url=key, resume_filename="Mi CV.pdf").get("/api/users/resume/file")

    assert response.content == PDF
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"] == "inline; filename*=UTF-8''Mi%20CV.pdf"
    assert response.headers["cache-control"] == "private, no-store"


def test_nobody_is_served_without_signing_in(folder):
    assert TestClient(app).get("/api/users/resume/file").status_code == 401


@pytest.mark.parametrize(
    "stored_key",
    [None, "resumes/8/{name}", "resumes/7/../8/{name}", "resumes/7/missing.pdf", "../secret"],
)
def test_only_a_file_in_the_users_own_folder_is_served(folder, stored_key):
    name = storage.upload_resume(8, PDF, "pdf").rsplit("/", 1)[-1]
    (folder.parent / "secret").write_bytes(PDF)
    key = stored_key and stored_key.format(name=name)

    assert _as_user(resume_url=key).get("/api/users/resume/file").status_code == 404


def test_the_route_does_not_exist_with_cloud_storage(monkeypatch):
    monkeypatch.setattr(settings, "storage_backend", "s3")

    assert _as_user(resume_url="resumes/7/a.pdf").get("/api/users/resume/file").status_code == 404
    app.dependency_overrides.clear()
