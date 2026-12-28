"""stop double bookings, remove payments, add references, views and booking functions"""

import sqlalchemy as sa

from alembic import op

revision = "0002_safe_bookings"
down_revision = "0001_create_initial_tables"
branch_labels = None
depends_on = None


# Price, seats and seats left for every departure and cabin. Flight search reads this.
# The counts are subqueries, not a GROUP BY, so a search only counts the flights it asks for.
FLIGHT_AVAILABILITY = """
CREATE VIEW flight_availability AS
SELECT s.schedule_id,
       s.flight_id,
       sc.class_id,
       sc.class_name,
       f.price,
       (SELECT count(*) FROM seat
        WHERE seat.aircraft_id = s.aircraft_id AND seat.class_id = sc.class_id) AS total_seats,
       (SELECT count(*) FROM seat
        WHERE seat.aircraft_id = s.aircraft_id AND seat.class_id = sc.class_id
          AND NOT EXISTS (
              SELECT 1 FROM ticket t
              WHERE t.schedule_id = s.schedule_id AND t.seat_id = seat.seat_id AND t.cancelled_at IS NULL
          )) AS available_seats
FROM schedule s
JOIN fare f ON f.flight_id = s.flight_id
JOIN seat_class sc ON sc.class_id = f.class_id
"""

# Tickets sold, cancellations and ticket value for every route.
ROUTE_SALES = """
CREATE VIEW route_sales AS
SELECT o.iata_code AS source,
       d.iata_code AS destination,
       count(*) FILTER (WHERE t.cancelled_at IS NULL) AS tickets_sold,
       count(*) FILTER (WHERE t.cancelled_at IS NOT NULL) AS tickets_cancelled,
       coalesce(sum(t.price) FILTER (WHERE t.cancelled_at IS NULL), 0) AS ticket_value
FROM ticket t
JOIN schedule s ON s.schedule_id = t.schedule_id
JOIN flight f ON f.flight_id = s.flight_id
JOIN airport o ON o.airport_id = f.origin_airport_id
JOIN airport d ON d.airport_id = f.destination_airport_id
GROUP BY o.iata_code, d.iata_code
"""

# Booking and ticket are written together or not at all.
# Locking the departure row makes people booking the same flight take turns.
BOOK_TICKET = """
CREATE FUNCTION book_ticket(
    p_schedule_id integer,
    p_class_name text,
    p_seat_number text,
    p_passenger_id integer,
    p_reference text,
    p_now timestamp
) RETURNS integer LANGUAGE plpgsql AS $$
DECLARE
    v_schedule schedule%ROWTYPE;
    v_fare fare%ROWTYPE;
    v_seat_id integer;
    v_booking_id integer;
BEGIN
    SELECT * INTO v_schedule FROM schedule WHERE schedule_id = p_schedule_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'schedule_not_found';
    END IF;
    IF v_schedule.departure_time <= p_now OR v_schedule.status <> 'Scheduled' THEN
        RAISE EXCEPTION 'flight_closed';
    END IF;

    SELECT f.* INTO v_fare
    FROM fare f JOIN seat_class c ON c.class_id = f.class_id
    WHERE f.flight_id = v_schedule.flight_id AND c.class_name = p_class_name;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'fare_not_found';
    END IF;

    IF p_seat_number IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM seat
        WHERE aircraft_id = v_schedule.aircraft_id
          AND class_id = v_fare.class_id
          AND seat_number = p_seat_number
    ) THEN
        RAISE EXCEPTION 'seat_not_found';
    END IF;

    SELECT seat.seat_id INTO v_seat_id
    FROM seat
    WHERE seat.aircraft_id = v_schedule.aircraft_id
      AND seat.class_id = v_fare.class_id
      AND (p_seat_number IS NULL OR seat.seat_number = p_seat_number)
      AND NOT EXISTS (
          SELECT 1 FROM ticket t
          WHERE t.schedule_id = p_schedule_id
            AND t.seat_id = seat.seat_id
            AND t.cancelled_at IS NULL
      )
    ORDER BY seat.seat_id
    LIMIT 1;
    IF v_seat_id IS NULL THEN
        IF p_seat_number IS NULL THEN
            RAISE EXCEPTION 'cabin_full';
        END IF;
        RAISE EXCEPTION 'seat_taken';
    END IF;

    INSERT INTO booking (reference, passenger_id, booking_date, status, total_price)
    VALUES (p_reference, p_passenger_id, p_now::date, 'Confirmed', v_fare.price)
    RETURNING booking_id INTO v_booking_id;

    INSERT INTO ticket (booking_id, schedule_id, seat_id, fare_id, sequence_number,
                        layover_minutes, price, issue_date)
    VALUES (v_booking_id, p_schedule_id, v_seat_id, v_fare.fare_id, 1, 0, v_fare.price, p_now::date);

    RETURN v_booking_id;
END;
$$
"""

# Cancelling keeps the ticket for the record but frees its seat.
CANCEL_BOOKING = """
CREATE FUNCTION cancel_booking(p_reference text, p_now timestamp)
RETURNS integer LANGUAGE plpgsql AS $$
DECLARE
    v_booking booking%ROWTYPE;
BEGIN
    SELECT * INTO v_booking FROM booking WHERE reference = p_reference FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'booking_not_found';
    END IF;
    IF v_booking.status = 'Cancelled' THEN
        RAISE EXCEPTION 'already_cancelled';
    END IF;
    IF EXISTS (
        SELECT 1 FROM ticket t JOIN schedule s ON s.schedule_id = t.schedule_id
        WHERE t.booking_id = v_booking.booking_id AND s.departure_time <= p_now
    ) THEN
        RAISE EXCEPTION 'flight_closed';
    END IF;

    UPDATE booking SET status = 'Cancelled' WHERE booking_id = v_booking.booking_id;
    UPDATE ticket SET cancelled_at = p_now WHERE booking_id = v_booking.booking_id;
    RETURN v_booking.booking_id;
END;
$$
"""


def upgrade() -> None:
    # There is no payment gateway, so there is nothing true to store here.
    op.drop_table("payment")

    op.add_column("booking", sa.Column("reference", sa.String(length=6), nullable=True))
    op.execute("UPDATE booking SET reference = upper(lpad(to_hex(booking_id), 6, '0'))")
    op.alter_column("booking", "reference", nullable=False)
    op.create_unique_constraint("uq_booking_reference", "booking", ["reference"])

    op.add_column("ticket", sa.Column("cancelled_at", sa.DateTime(), nullable=True))
    op.execute(
        "UPDATE ticket SET cancelled_at = now() FROM booking "
        "WHERE booking.booking_id = ticket.booking_id AND booking.status = 'Cancelled'"
    )

    # This fails if a seat was already sold twice. That needs a person to decide who keeps it.
    op.create_index(
        "uq_ticket_live_seat",
        "ticket",
        ["schedule_id", "seat_id"],
        unique=True,
        postgresql_where=sa.text("cancelled_at IS NULL"),
    )
    op.create_index("ix_ticket_booking_id", "ticket", ["booking_id"])
    op.create_index("ix_booking_passenger_id", "booking", ["passenger_id"])
    op.create_index("ix_schedule_departure_time", "schedule", ["departure_time"])
    op.create_unique_constraint("uq_schedule_flight_departure", "schedule", ["flight_id", "departure_time"])
    op.create_check_constraint("ck_flight_two_airports", "flight", "origin_airport_id <> destination_airport_id")
    op.create_check_constraint("ck_schedule_arrives_after_departure", "schedule", "arrival_time > departure_time")

    for statement in (FLIGHT_AVAILABILITY, ROUTE_SALES, BOOK_TICKET, CANCEL_BOOKING):
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP FUNCTION cancel_booking(text, timestamp)")
    op.execute("DROP FUNCTION book_ticket(integer, text, text, integer, text, timestamp)")
    op.execute("DROP VIEW route_sales")
    op.execute("DROP VIEW flight_availability")
    op.drop_constraint("ck_schedule_arrives_after_departure", "schedule")
    op.drop_constraint("ck_flight_two_airports", "flight")
    op.drop_constraint("uq_schedule_flight_departure", "schedule")
    op.drop_index("ix_schedule_departure_time", "schedule")
    op.drop_index("ix_booking_passenger_id", "booking")
    op.drop_index("ix_ticket_booking_id", "ticket")
    op.drop_index("uq_ticket_live_seat", "ticket")
    op.drop_column("ticket", "cancelled_at")
    op.create_table(
        "payment",
        sa.Column("payment_id", sa.Integer(), primary_key=True),
        sa.Column("booking_id", sa.Integer(), sa.ForeignKey("booking.booking_id"), nullable=False),
        sa.Column("amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("method", sa.String(length=30), nullable=False),
        sa.Column("payment_date", sa.Date(), nullable=False),
    )
    op.drop_constraint("uq_booking_reference", "booking")
    op.drop_column("booking", "reference")
