"""Flight times are stored as local Indian time, so "now" must be too, wherever the server runs."""

from datetime import datetime
from zoneinfo import ZoneInfo


def local_now() -> datetime:
    return datetime.now(ZoneInfo("Asia/Kolkata")).replace(tzinfo=None)
