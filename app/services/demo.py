"""Lets the public demo look after itself: tables on first start, new flights every day."""

import logging
from datetime import date
from pathlib import Path
from threading import Lock

from alembic.config import Config
from sqlalchemy import text

from alembic import command
from app.core.clock import local_now
from app.core.config import settings
from app.db.session import SessionLocal, engine

logger = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[2]
SETUP_LOCK = 727001  # any number, as long as every copy of the app uses the same one

_filled_on: date | None = None
_filling = Lock()


def migrate() -> None:
    config = Config(ROOT / "alembic.ini")
    config.set_main_option("script_location", str(ROOT / "alembic"))
    with engine.begin() as connection:
        connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": SETUP_LOCK})
        config.attributes["connection"] = connection
        command.upgrade(config, "head")


def fill() -> None:
    from app.services.seed_data import seed_database

    global _filled_on
    with SessionLocal() as db:
        # Several copies of the app may start together. Only one adds flights at a time.
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": SETUP_LOCK})
        seed_database(db)
    _filled_on = local_now().date()


def set_up() -> None:
    migrate()
    fill()


def keep_demo_fresh() -> None:
    """Add the next day's flights the first time someone searches on a new day."""
    if not settings.auto_setup or _filled_on == local_now().date():
        return
    if _filling.acquire(blocking=False):
        try:
            fill()
        except Exception:
            logger.exception("Could not add new sample flights")
        finally:
            _filling.release()
