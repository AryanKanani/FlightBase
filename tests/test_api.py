from datetime import timedelta

import pytest

from app.core.clock import local_now
from app.services.demo import fill


def test_search_counts_seats_correctly(client, flight, order):
    query = {key: flight[key] for key in ("source", "destination", "travel_date")}

    def seats_left():
        found = client.get("/flights/search", params=query).json()
        return next(f["available_seats"] for f in found if f["schedule_id"] == flight["schedule_id"])

    before = seats_left()
    reference = client.post("/bookings/book-ticket", json=order()).json()["reference"]
    assert seats_left() == before - 1
    client.put(f"/bookings/{reference}/cancel")
    assert seats_left() == before


def test_search_hides_flights_that_have_left(client):
    yesterday = (local_now() - timedelta(days=1)).date().isoformat()
    params = {"source": "DEL", "destination": "BOM", "travel_date": yesterday}
    assert client.get("/flights/search", params=params).json() == []


def test_search_accepts_lower_case_codes(client, flight):
    params = {
        "source": flight["source"].lower(),
        "destination": flight["destination"].lower(),
        "travel_date": flight["travel_date"],
    }
    assert len(client.get("/flights/search", params=params).json()) == 2


def test_booking_lookup_does_not_leak_personal_details(client, order):
    details = order()
    reference = client.post("/bookings/book-ticket", json=details).json()["reference"]
    reply = client.get(f"/bookings/{reference.lower()}")
    assert reply.status_code == 200
    for private in ("email", "phone", "passport_no"):
        assert details[private] not in reply.text


@pytest.mark.parametrize(
    "path", ["/passengers/", "/passengers/1", "/passengers/1/bookings", "/bookings/", "/bookings/flight-number/SJ100"]
)
def test_passenger_data_needs_the_admin_key(client, path):
    assert client.get(path).status_code == 403
    assert client.get(path, headers={"X-Admin-Key": "wrong"}).status_code == 403
    assert client.get(path, headers={"X-Admin-Key": "test-key"}).status_code == 200


def test_only_admin_can_add_airports(client):
    airport = {"name": "Surat Airport", "city": "Surat", "country": "India", "iata_code": "stv"}
    assert client.post("/airports/", json=airport).status_code == 403
    admin = {"X-Admin-Key": "test-key"}
    assert client.post("/airports/", json=airport, headers=admin).json()["iata_code"] == "STV"
    assert client.post("/airports/", json=airport, headers=admin).status_code == 409


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/health",
        "/docs",
        "/airports/",
        "/flights/",
        "/flights/1",
        "/fares/",
        "/fares/1",
        "/schedules/",
        "/schedules/flight-number/sj100",
        "/reports/routes",
    ],
)
def test_public_pages_work(client, path):
    assert client.get(path).status_code == 200


@pytest.mark.parametrize(
    "path", ["/flights/999999", "/fares/999999", "/schedules/999999", "/schedules/999999/seats", "/bookings/ZZZZZZ"]
)
def test_missing_things_are_404(client, path):
    assert client.get(path).status_code == 404


def test_refill_adds_nothing_twice_and_forgets_old_visitors(client, flight, order, sql):
    details = order(7)
    client.post("/bookings/book-ticket", json=details)
    count = "SELECT count(*) AS n FROM schedule"
    before = sql(count)[0]["n"]
    fill()
    assert sql(count)[0]["n"] == before

    sql(
        "UPDATE schedule SET departure_time = departure_time - interval '30 days', "
        "arrival_time = arrival_time - interval '30 days' WHERE schedule_id = :id",
        id=flight["schedule_id"],
    )
    fill()  # drops the old departure and puts a fresh one back
    assert sql(count)[0]["n"] == before
    assert sql("SELECT 1 FROM schedule WHERE schedule_id = :id", id=flight["schedule_id"]) == []
    assert sql("SELECT 1 FROM passenger WHERE email = :email", email=details["email"]) == []


def test_sample_flights_are_partly_full(client, sql):
    flights = sql("SELECT 1 - sum(available_seats) / sum(total_seats) AS fullness FROM flight_availability GROUP BY schedule_id")
    normal = [row for row in flights if 0 < row["fullness"] < 0.95]
    assert len(normal) > 0.95 * len(flights)  # other tests empty a few flights
    assert len({round(row["fullness"], 1) for row in normal}) > 4
