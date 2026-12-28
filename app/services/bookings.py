from secrets import choice

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.core.clock import local_now
from app.models import Booking, Fare, Flight, Passenger, Schedule, Ticket
from app.schemas.booking import BookingDetailRead, TicketBookingCreate

# No 0/O or 1/I, so a reference can be read out loud.
REFERENCE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

# Names raised by the book_ticket and cancel_booking functions in the database.
DATABASE_ERRORS = {
    "schedule_not_found": (status.HTTP_404_NOT_FOUND, "Flight not found."),
    "fare_not_found": (status.HTTP_404_NOT_FOUND, "This flight has no fare for that cabin."),
    "seat_not_found": (status.HTTP_404_NOT_FOUND, "That seat does not exist in this cabin."),
    "booking_not_found": (status.HTTP_404_NOT_FOUND, "Booking not found."),
    "flight_closed": (status.HTTP_409_CONFLICT, "This flight has already left or is closed."),
    "seat_taken": (status.HTTP_409_CONFLICT, "That seat has just been taken. Pick another one."),
    "cabin_full": (status.HTTP_409_CONFLICT, "No seats left in this cabin."),
    "already_cancelled": (status.HTTP_409_CONFLICT, "This booking is already cancelled."),
}


def new_reference() -> str:
    return "".join(choice(REFERENCE_ALPHABET) for _ in range(6))


def _raise_known_error(error: DBAPIError) -> None:
    diag = getattr(error.orig, "diag", None)
    name = diag.message_primary if diag else None
    if name in DATABASE_ERRORS:
        code, detail = DATABASE_ERRORS[name]
        raise HTTPException(status_code=code, detail=detail) from error
    if isinstance(error, IntegrityError) and diag and diag.constraint_name == "uq_ticket_live_seat":
        code, detail = DATABASE_ERRORS["seat_taken"]
        raise HTTPException(status_code=code, detail=detail) from error
    raise error


def find_or_create_passenger(db: Session, payload: TicketBookingCreate) -> int:
    """Return the passenger's id, adding them if they are new.

    ON CONFLICT means two first bookings by the same person at the same moment cannot collide.
    """
    details = {
        "name": payload.passenger_name,
        "email": payload.email.lower(),
        "phone": payload.phone,
        "passport_no": payload.passport_no.upper(),
    }
    new_id = db.execute(
        text(
            "INSERT INTO passenger (name, email, phone, passport_no) "
            "VALUES (:name, :email, :phone, :passport_no) ON CONFLICT DO NOTHING RETURNING passenger_id"
        ),
        details,
    ).scalar()
    if new_id is not None:
        return new_id

    passenger = (
        db.query(Passenger)
        .filter(Passenger.email == details["email"], Passenger.passport_no == details["passport_no"])
        .first()
    )
    if passenger is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That email or passport number is already used by another passenger.",
        )
    return passenger.passenger_id


def book_ticket(db: Session, payload: TicketBookingCreate, schedule_id: int, retries: int = 2) -> Booking:
    try:
        passenger_id = find_or_create_passenger(db, payload)
        booking_id = db.execute(
            text(
                "SELECT book_ticket(:schedule_id, :seat_class, CAST(:seat_number AS text), "
                ":passenger_id, :reference, CAST(:now AS timestamp))"
            ),
            {
                "schedule_id": schedule_id,
                "seat_class": payload.seat_class,
                "seat_number": payload.seat_number.upper() if payload.seat_number else None,
                "passenger_id": passenger_id,
                "reference": new_reference(),
                "now": local_now(),
            },
        ).scalar_one()
        db.commit()
    except DBAPIError as error:
        db.rollback()
        if retries and "uq_booking_reference" in str(error.orig):  # one in a billion, but free to handle
            return book_ticket(db, payload, schedule_id, retries - 1)
        _raise_known_error(error)
    except HTTPException:
        db.rollback()
        raise
    return db.query(Booking).options(*detail_options()).filter(Booking.booking_id == booking_id).one()


def cancel_booking(db: Session, reference: str) -> Booking:
    try:
        booking_id = db.execute(
            text("SELECT cancel_booking(:reference, CAST(:now AS timestamp))"),
            {"reference": reference.strip().upper(), "now": local_now()},
        ).scalar_one()
        db.commit()
    except DBAPIError as error:
        db.rollback()
        _raise_known_error(error)
    return db.query(Booking).options(*detail_options()).filter(Booking.booking_id == booking_id).one()


def detail_options():
    schedule = joinedload(Booking.tickets).joinedload(Ticket.schedule).joinedload(Schedule.flight)
    return (
        joinedload(Booking.passenger),
        joinedload(Booking.tickets).joinedload(Ticket.seat),
        joinedload(Booking.tickets).joinedload(Ticket.fare).joinedload(Fare.seat_class),
        schedule.joinedload(Flight.origin_airport),
        schedule.joinedload(Flight.destination_airport),
    )


def to_detail(booking: Booking) -> BookingDetailRead:
    ticket = booking.tickets[0]
    schedule = ticket.schedule
    flight = schedule.flight

    return BookingDetailRead(
        reference=booking.reference,
        status=booking.status,
        booking_date=booking.booking_date,
        passenger_name=booking.passenger.name,
        passport_ending=booking.passenger.passport_no[-3:],
        flight_number=flight.flight_number,
        source=flight.origin_airport.iata_code,
        destination=flight.destination_airport.iata_code,
        travel_date=schedule.departure_time.date(),
        departure_time=schedule.departure_time.strftime("%H:%M"),
        arrival_time=schedule.arrival_time.strftime("%H:%M"),
        seat_number=ticket.seat.seat_number,
        seat_class=ticket.fare.seat_class.class_name,
        ticket_price=ticket.price,
    )
