from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy.exc import IntegrityError


def book(client, order):
    return client.post("/bookings/book-ticket", json=order)


def seat(client, flight, number):
    seats = client.get(f"/schedules/{flight['schedule_id']}/seats").json()
    return next(s for s in seats if s["seat_number"] == number)


def test_booking_saves_its_ticket(client, flight, order, sql):
    response = book(client, order(seat_number="12c"))
    assert response.status_code == 201
    booking = response.json()
    assert booking["seat_number"] == "12C"
    assert booking["status"] == "Confirmed"
    assert seat(client, flight, "12C")["available"] is False

    saved = sql(
        """
        SELECT b.total_price, t.price FROM booking b
        JOIN ticket t USING (booking_id) WHERE b.reference = :reference
        """,
        reference=booking["reference"],
    )
    assert len(saved) == 1
    assert saved[0]["total_price"] == saved[0]["price"]


def test_same_seat_cannot_be_sold_twice(client, order):
    assert book(client, order(1, seat_number="14A")).status_code == 201
    second = book(client, order(2, seat_number="14A"))
    assert second.status_code == 409
    assert "taken" in second.json()["detail"]


def test_twenty_people_want_one_seat_and_one_gets_it(client, flight, order, sql):
    with ThreadPoolExecutor(20) as pool:
        codes = list(pool.map(lambda n: book(client, order(n, seat_number="15F")).status_code, range(20)))
    assert sorted(codes) == [201] + [409] * 19
    live = sql(
        "SELECT count(*) AS n FROM ticket WHERE schedule_id = :id AND cancelled_at IS NULL", id=flight["schedule_id"]
    )
    assert live[0]["n"] == 1


def test_cabin_never_oversells(client, order):
    with ThreadPoolExecutor(20) as pool:
        replies = list(pool.map(lambda n: book(client, order(n, seat_class="First")), range(20)))
    sold = [r.json()["seat_number"] for r in replies if r.status_code == 201]
    assert len(sold) == len(set(sold)) == 12  # rows 1 and 2
    assert {r.status_code for r in replies} == {201, 409}


def test_one_new_passenger_booking_twice_at_once(client, order):
    orders = [order(1, seat_number=number) for number in ("16A", "16B", "16C", "16D")]
    with ThreadPoolExecutor(4) as pool:
        assert [r.status_code for r in pool.map(lambda o: book(client, o), orders)] == [201] * 4


def test_database_itself_refuses_a_second_live_ticket(client, order, sql):
    reference = book(client, order(seat_number="17A")).json()["reference"]
    with pytest.raises(IntegrityError, match="uq_ticket_live_seat"):
        sql(
            """
            INSERT INTO ticket (booking_id, schedule_id, seat_id, fare_id, sequence_number, layover_minutes, price, issue_date)
            SELECT booking_id, schedule_id, seat_id, fare_id, 2, 0, price, issue_date
            FROM ticket WHERE booking_id = (SELECT booking_id FROM booking WHERE reference = :reference)
            """,
            reference=reference,
        )


def test_cancelling_frees_the_seat(client, flight, order):
    reference = book(client, order(1, seat_number="18B")).json()["reference"]
    cancelled = client.put(f"/bookings/{reference}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "Cancelled"
    assert seat(client, flight, "18B")["available"] is True
    assert client.put(f"/bookings/{reference}/cancel").status_code == 409
    assert book(client, order(2, seat_number="18B")).status_code == 201


def test_seat_must_be_in_the_chosen_cabin(client, order):
    assert book(client, order(seat_number="1A")).status_code == 404
    assert book(client, order(seat_number="99A")).status_code == 404


def test_cannot_book_or_cancel_after_departure(client, flight, order, sql):
    reference = book(client, order(1)).json()["reference"]
    move = "UPDATE schedule SET departure_time = departure_time {0}, arrival_time = arrival_time {0} WHERE schedule_id = :id"
    sql(move.format("- interval '30 days'"), id=flight["schedule_id"])
    try:
        assert client.put(f"/bookings/{reference}/cancel").status_code == 409
        assert book(client, order(2)).status_code == 404
    finally:
        sql(move.format("+ interval '30 days'"), id=flight["schedule_id"])


def test_failed_booking_leaves_nothing_behind(client, order, sql):
    book(client, order(1, seat_number="19A"))
    before = sql("SELECT count(*) AS n FROM booking")
    refused = order(2, seat_number="19A")
    assert book(client, refused).status_code == 409
    assert sql("SELECT count(*) AS n FROM booking") == before
    assert sql("SELECT 1 FROM passenger WHERE email = :email", email=refused["email"]) == []


def test_email_cannot_be_reused_with_another_passport(client, order):
    first = order(1)
    assert book(client, first).status_code == 201
    assert book(client, {**first, "passport_no": "OTHER999"}).status_code == 409


@pytest.mark.parametrize(
    "change",
    [
        {"email": "not-an-email"},
        {"passport_no": "!!"},
        {"seat_class": "Rooftop"},
        {"passenger_name": " "},
        {"seat_number": "A12"},
    ],
)
def test_bad_details_are_refused(client, order, change):
    assert book(client, order(**change)).status_code == 422
