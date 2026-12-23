"""The open-tracking image added to each email as it is sent."""
from app.config import settings


def add_tracking_pixel(body_html: str, user_id: int, tracking_id: str) -> str:
    url = f"{settings.base_url}/track/{user_id}/{tracking_id}.gif"
    return f'{body_html}\n<img src="{url}" width="1" height="1" alt="" style="display:none" />'
