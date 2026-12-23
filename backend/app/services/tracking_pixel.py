"""The open-tracking image added to each email as it is sent."""
from app.config import settings


def add_tracking_pixel(body_html: str, user_id: int, tracking_id: str) -> str:
    base = (settings.tracking_base_url or settings.base_url).rstrip("/")
    url = f"{base}/track/{user_id}/{tracking_id}.gif"
    # Not display:none: some mail clients do not fetch hidden images. The image
    # is one transparent pixel, so it is invisible anyway; the style only stops
    # an email's own CSS from stretching it or giving it space.
    style = "width:1px;height:1px;border:0;margin:0;padding:0"
    return f'{body_html}\n<img src="{url}" width="1" height="1" alt="" style="{style}" />'
