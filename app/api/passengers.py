from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session, joinedload

from app.core.security import require_admin
from app.db.session import get_db
from app.models import Booking, Passenger
from app.schemas.booking import BookingRead
from app.schemas.passenger import PassengerRead

# Names, emails and passport numbers: every endpoint here needs the admin key.
router = APIRouter(prefix="/passengers", tags=["Passengers"], dependencies=[Depends(require_admin)])


@router.get("/", response_model=list[PassengerRead])
def list_passengers(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> list[Passenger]:
    return db.query(Passenger).order_by(Passenger.passenger_id).limit(limit).offset(offset).all()


@router.get("/{passenger_id}", response_model=PassengerRead)
def get_passenger(passenger_id: int, db: Session = Depends(get_db)) -> Passenger:
    passenger = db.query(Passenger).filter(Passenger.passenger_id == passenger_id).first()
    if not passenger:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Passenger not found.",
        )

    return passenger


@router.get("/{passenger_id}/bookings", response_model=list[BookingRead])
def list_passenger_bookings(
    passenger_id: int,
    db: Session = Depends(get_db),
) -> list[BookingRead]:
    passenger = db.query(Passenger).filter(Passenger.passenger_id == passenger_id).first()
    if not passenger:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Passenger not found.",
        )

    bookings = (
        db.query(Booking)
        .options(joinedload(Booking.passenger))
        .filter(Booking.passenger_id == passenger_id)
        .order_by(Booking.booking_id)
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
