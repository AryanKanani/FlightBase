from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import text
from sqlalchemy.orm import Session, joinedload

from app.db.session import get_db
from app.models import Flight, Schedule
from app.schemas.schedule import ScheduleRead, SeatRead

router = APIRouter(prefix="/schedules", tags=["Schedules"])


def _schedule_to_read(schedule: Schedule) -> ScheduleRead:
    return ScheduleRead(
        schedule_id=schedule.schedule_id,
        flight_number=schedule.flight.flight_number,
        source=schedule.flight.origin_airport.iata_code,
        source_city=schedule.flight.origin_airport.city,
        destination=schedule.flight.destination_airport.iata_code,
        destination_city=schedule.flight.destination_airport.city,
        aircraft_model=schedule.aircraft.model,
        departure_time=schedule.departure_time,
        arrival_time=schedule.arrival_time,
        status=schedule.status,
    )


@router.get("/", response_model=list[ScheduleRead])
def list_schedules(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> list[ScheduleRead]:
    schedules = (
        db.query(Schedule)
        .options(
            joinedload(Schedule.flight).joinedload(Flight.origin_airport),
            joinedload(Schedule.flight).joinedload(Flight.destination_airport),
            joinedload(Schedule.aircraft),
        )
        .order_by(Schedule.departure_time, Schedule.schedule_id)
        .limit(limit)
        .offset(offset)
        .all()
    )

    return [_schedule_to_read(schedule) for schedule in schedules]


@router.get("/flight-number/{flight_number}", response_model=list[ScheduleRead])
def list_schedules_for_flight_number(
    flight_number: str,
    db: Session = Depends(get_db),
) -> list[ScheduleRead]:
    flight = db.query(Flight).filter(Flight.flight_number == flight_number.strip().upper()).first()
    if not flight:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Flight not found.",
        )

    schedules = (
        db.query(Schedule)
        .options(
            joinedload(Schedule.flight).joinedload(Flight.origin_airport),
            joinedload(Schedule.flight).joinedload(Flight.destination_airport),
            joinedload(Schedule.aircraft),
        )
        .filter(Schedule.flight_id == flight.flight_id)
        .order_by(Schedule.departure_time)
        .all()
    )

    return [_schedule_to_read(schedule) for schedule in schedules]


@router.get("/{schedule_id}/seats", response_model=list[SeatRead])
def list_seats(schedule_id: int, db: Session = Depends(get_db)):
    """Every seat on one departure, front to back, and whether it is still for sale."""
    seats = (
        db.execute(
            text(
                """
            SELECT seat.seat_number, sc.class_name AS seat_class, f.price, t.ticket_id IS NULL AS available
            FROM schedule s
            JOIN seat ON seat.aircraft_id = s.aircraft_id
            JOIN seat_class sc ON sc.class_id = seat.class_id
            JOIN fare f ON f.flight_id = s.flight_id AND f.class_id = seat.class_id
            LEFT JOIN ticket t
                   ON t.schedule_id = s.schedule_id AND t.seat_id = seat.seat_id AND t.cancelled_at IS NULL
            WHERE s.schedule_id = :schedule_id
            ORDER BY seat.seat_id
            """
            ),
            {"schedule_id": schedule_id},
        )
        .mappings()
        .all()
    )
    if not seats:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule not found.")
    return seats


@router.get("/{schedule_id}", response_model=ScheduleRead)
def get_schedule(schedule_id: int, db: Session = Depends(get_db)) -> ScheduleRead:
    schedule = (
        db.query(Schedule)
        .options(
            joinedload(Schedule.flight).joinedload(Flight.origin_airport),
            joinedload(Schedule.flight).joinedload(Flight.destination_airport),
            joinedload(Schedule.aircraft),
        )
        .filter(Schedule.schedule_id == schedule_id)
        .first()
    )

    if not schedule:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Schedule not found.",
        )

    return _schedule_to_read(schedule)
