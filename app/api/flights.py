from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import text
from sqlalchemy.orm import Session, joinedload

from app.core.clock import local_now
from app.db.session import get_db
from app.models import Flight
from app.schemas.booking import AirportCode, SeatClassName
from app.schemas.flight import FlightRead, FlightSearchRead
from app.services.demo import keep_demo_fresh

router = APIRouter(prefix="/flights", tags=["Flights"])

# flight_availability is a view, so seats left is worked out in the same query.
SEARCH = text(
    """
    SELECT s.schedule_id, s.flight_id, f.flight_number, al.name AS airline_name, ac.model AS aircraft_model,
           o.iata_code AS source, d.iata_code AS destination,
           s.departure_time, s.arrival_time, a.class_name AS seat_class, a.price, a.available_seats
    FROM schedule s
    JOIN flight f ON f.flight_id = s.flight_id
    JOIN airline al ON al.airline_id = f.airline_id
    JOIN aircraft ac ON ac.aircraft_id = s.aircraft_id
    JOIN airport o ON o.airport_id = f.origin_airport_id
    JOIN airport d ON d.airport_id = f.destination_airport_id
    JOIN flight_availability a ON a.schedule_id = s.schedule_id
    WHERE o.iata_code = :source AND d.iata_code = :destination
      AND s.departure_time >= :earliest AND s.departure_time < :latest
      AND s.status = 'Scheduled' AND a.class_name = :seat_class
    ORDER BY s.departure_time
    """
)


def _to_read(flight: Flight) -> FlightRead:
    return FlightRead(
        flight_id=flight.flight_id,
        flight_number=flight.flight_number,
        airline_name=flight.airline.name,
        origin_airport_name=flight.origin_airport.name,
        origin_airport_code=flight.origin_airport.iata_code,
        destination_airport_name=flight.destination_airport.name,
        destination_airport_code=flight.destination_airport.iata_code,
    )


def _flights(db: Session):
    return db.query(Flight).options(
        joinedload(Flight.airline),
        joinedload(Flight.origin_airport),
        joinedload(Flight.destination_airport),
    )


@router.get("/", response_model=list[FlightRead])
def list_flights(db: Session = Depends(get_db)) -> list[FlightRead]:
    return [_to_read(flight) for flight in _flights(db).order_by(Flight.flight_id)]


@router.get("/search", response_model=list[FlightSearchRead])
def search_flights(
    source: AirportCode,
    destination: AirportCode,
    travel_date: date,
    seat_class: SeatClassName = "Economy",
    db: Session = Depends(get_db),
) -> list[FlightSearchRead]:
    """Flights that have not left yet, with the price and seats left in one cabin."""
    keep_demo_fresh()
    day_start = datetime.combine(travel_date, time.min)
    rows = db.execute(
        SEARCH,
        {
            "source": source.upper(),
            "destination": destination.upper(),
            "earliest": max(day_start, local_now()),
            "latest": day_start + timedelta(days=1),
            "seat_class": seat_class,
        },
    ).mappings()
    return [
        FlightSearchRead(
            **{key: value for key, value in row.items() if key not in ("departure_time", "arrival_time")},
            travel_date=row["departure_time"].date(),
            departure_time=row["departure_time"].strftime("%H:%M"),
            arrival_time=row["arrival_time"].strftime("%H:%M"),
        )
        for row in rows
    ]


@router.get("/{flight_id}", response_model=FlightRead)
def get_flight(flight_id: int, db: Session = Depends(get_db)) -> FlightRead:
    flight = _flights(db).filter(Flight.flight_id == flight_id).first()
    if not flight:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Flight not found.")
    return _to_read(flight)
