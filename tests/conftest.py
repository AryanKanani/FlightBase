import os

import pytest

# Tests wipe their database, so they only run on one whose name ends in _test.
url = os.environ.get("TEST_DATABASE_URL", "")
if not url.split("?")[0].endswith("_test"):
    pytest.exit("Set TEST_DATABASE_URL to a PostgreSQL database whose name ends in _test.", returncode=2)
os.environ["DATABASE_URL"] = url
os.environ["ADMIN_KEY"] = "test-key"
os.environ["AUTO_SETUP"] = "0"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.db.session import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.services.demo import fill, migrate  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def database():
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
    migrate()
    fill()


@pytest.fixture(scope="session")
def client(database):
    return TestClient(app)


@pytest.fixture
def sql():
    """Run one statement and get the rows back."""

    def run(statement, **values):
        with engine.begin() as connection:
            result = connection.execute(text(statement), values)
            return result.mappings().all() if result.returns_rows else None

    return run


@pytest.fixture
def flight(client, sql):
    """A departure in two days with every seat free, on a plane with at least 25 rows."""
    row = sql(
        """
        SELECT s.schedule_id, s.departure_time::date AS travel_date, o.iata_code AS source, d.iata_code AS destination
        FROM schedule s JOIN flight f USING (flight_id) JOIN aircraft ac USING (aircraft_id)
        JOIN airport o ON o.airport_id = f.origin_airport_id
        JOIN airport d ON d.airport_id = f.destination_airport_id
        WHERE s.departure_time::date = (SELECT min(departure_time)::date + 2 FROM schedule)
          AND ac.total_seats >= 150
        ORDER BY random() LIMIT 1
        """
    )[0]
    sql("UPDATE ticket SET cancelled_at = now() WHERE schedule_id = :id", id=row["schedule_id"])
    return {**row, "travel_date": row["travel_date"].isoformat()}


@pytest.fixture
def order(flight):
    """Build a booking request. Each number is a different passenger."""

    def build(number=1, **changes):
        key = f"{flight['schedule_id']:06d}{number:03d}"
        return {
            "passenger_name": f"Passenger {number}",
            "email": f"p{key}@example.com",
            "phone": "+91 90000 00000",
            "passport_no": f"T{key}"[:12],
            "source": flight["source"],
            "destination": flight["destination"],
            "travel_date": flight["travel_date"],
            "schedule_id": flight["schedule_id"],
            "seat_class": "Economy",
            **changes,
        }

    return build
