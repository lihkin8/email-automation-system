"""The image added to each outgoing email."""
import pytest

from app.config import settings
from app.services.tracking_pixel import add_tracking_pixel


@pytest.mark.parametrize(
    "tracking_base, expected",
    [
        ("", "https://app.example.com"),
        ("https://track.example.com", "https://track.example.com"),
        ("https://track.example.com/", "https://track.example.com"),
    ],
)
def test_the_pixel_points_at_the_tracker_or_the_app(monkeypatch, tracking_base, expected):
    monkeypatch.setattr(settings, "base_url", "https://app.example.com/")
    monkeypatch.setattr(settings, "tracking_base_url", tracking_base)

    body = add_tracking_pixel("<p>Hi</p>", 7, "abc")

    assert body.startswith("<p>Hi</p>\n<img ")
    assert f'src="{expected}/track/7/abc.gif"' in body


def test_the_pixel_is_loaded_by_clients_that_skip_hidden_images():
    body = add_tracking_pixel("", 7, "abc")

    assert 'width="1" height="1" alt=""' in body
    assert "display:none" not in body
    assert "visibility" not in body
