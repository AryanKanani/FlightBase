from datetime import datetime, time, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session, joinedload

from app.core.clock import local_now
from app.core.security import require_admin
from app.db.session import get_db
from app.models import Airport, Booking, Flight, Schedule, Ticket
from app.schemas.booking import BookingDetailRead, BookingRead, TicketBookingCreate
from app.services import bookings as service

router = APIRouter(prefix="/bookings", tags=["Bookings"])


@router.get("/", response_model=list[BookingRead], dependencies=[Depends(require_admin)])
def list_bookings(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> list[BookingRead]:
    bookings = (
        db.query(Booking)
        .options(joinedload(Booking.passenger))
        .order_by(Booking.booking_id.desc())
        .limit(limit)
        .offset(offset)
        .all()
    )
    return [
        BookingRead(
            booking_id=booking.booking_id,
            reference=booking.reference,
            passenger_id=booking.passenger_id,
            passenger_name=booking.passenger.name,
            booking_date=booking.booking_date,
            status=booking.status,
            total_price=booking.total_price,
        )
        for booking in bookings
    ]


@router.get(
    "/flight-number/{flight_number}",
    response_model=list[BookingDetailRead],
    dependencies=[Depends(require_admin)],
)
def list_bookings_for_flight_number(
    flight_number: str,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> list[BookingDetailRead]:
    flight = db.query(Flight).filter(Flight.flight_number == flight_number.strip().upper()).first()
    if not flight:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Flight not found.")

    bookings = (
        db.query(Booking)
        .options(*service.detail_options())
        .filter(Booking.tickets.any(Ticket.schedule.has(Schedule.flight_id == flight.flight_id)))
        .order_by(Booking.booking_id.desc())
        .limit(limit)
        .offset(offset)
        .all()
    )
    return [service.to_detail(booking) for booking in bookings]


@router.post("/book-ticket", response_model=BookingDetailRead, status_code=status.HTTP_201_CREATED)
def book_ticket(payload: TicketBookingCreate, db: Session = Depends(get_db)) -> BookingDetailRead:
    """Book one seat. The booking and its ticket are saved together or not at all."""
    day_start = datetime.combine(payload.travel_date, time.min)
    schedules = db.query(Schedule.schedule_id).filter(
        Schedule.flight.has(Flight.origin_airport.has(Airport.iata_code == payload.source)),
        Schedule.flight.has(Flight.destination_airport.has(Airport.iata_code == payload.destination)),
        Schedule.departure_time >= max(day_start, local_now()),
        Schedule.departure_time < day_start + timedelta(days=1),
        Schedule.status == "Scheduled",
    )
    if payload.schedule_id is not None:
        schedules = schedules.filter(Schedule.schedule_id == payload.schedule_id)
    schedule_id = schedules.order_by(Schedule.departure_time).limit(1).scalar()
    if schedule_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No upcoming flight found for this route and date.",
        )
    return service.to_detail(service.book_ticket(db, payload, schedule_id))


@router.get("/{reference}", response_model=BookingDetailRead)
def get_booking(reference: str, db: Session = Depends(get_db)) -> BookingDetailRead:
    """Look up a booking by the reference on the boarding pass."""
    booking = (
        db.query(Booking)
        .options(*service.detail_options())
        .filter(Booking.reference == reference.strip().upper())
        .first()
    )
    if not booking:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found.")
    return service.to_detail(booking)


@router.put("/{reference}/cancel", response_model=BookingDetailRead)
def cancel_booking(reference: str, db: Session = Depends(get_db)) -> BookingDetailRead:
    """Cancel a booking and put the seat back on sale."""
    return service.to_detail(service.cancel_booking(db, reference))
