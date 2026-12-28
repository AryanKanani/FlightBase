from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel


class ScheduleRead(BaseModel):
    schedule_id: int
    flight_number: str
    source: str
    source_city: str
    destination: str
    destination_city: str
    aircraft_model: str
    departure_time: datetime
    arrival_time: datetime
    status: str


class SeatRead(BaseModel):
    seat_number: str
    seat_class: str
    price: Decimal
    available: bool
