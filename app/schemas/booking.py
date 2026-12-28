from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints

SeatClassName = Literal["Economy", "Business", "First"]
AirportCode = Annotated[str, StringConstraints(strip_whitespace=True, to_upper=True, pattern=r"^[A-Za-z]{3}$")]


class TicketBookingCreate(BaseModel):
    passenger_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
    email: EmailStr = Field(max_length=120)
    phone: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[+0-9][0-9 ()-]{5,24}$")]
    passport_no: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9]{6,12}$")]
    source: AirportCode
    destination: AirportCode
    travel_date: date
    seat_class: SeatClassName = "Economy"
    schedule_id: int | None = Field(None, description="Pick one departure. Leave out for the first one that day.")
    seat_number: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^\d{1,2}[A-Fa-f]$")] | None = Field(
        None, description="Pick one seat, like 12A. Leave out to be given one."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "passenger_name": "Asha Rao",
                "email": "asha.rao@example.com",
                "phone": "+91 90000 00000",
                "passport_no": "Z1234567",
                "source": "DEL",
                "destination": "BOM",
                "travel_date": "2027-01-05",
                "seat_class": "Economy",
            }
        }
    )


class BookingRead(BaseModel):
    booking_id: int
    reference: str
    passenger_id: int
    passenger_name: str
    booking_date: date
    status: str
    total_price: Decimal


class BookingDetailRead(BaseModel):
    reference: str
    status: str
    booking_date: date
    passenger_name: str
    passport_ending: str
    flight_number: str
    source: str
    destination: str
    travel_date: date
    departure_time: str
    arrival_time: str
    seat_number: str
    seat_class: str
    ticket_price: Decimal
