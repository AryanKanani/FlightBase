from pydantic import BaseModel, ConfigDict, Field

from app.schemas.booking import AirportCode


class AirportCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    city: str = Field(min_length=2, max_length=100)
    country: str = Field(min_length=2, max_length=100)
    iata_code: AirportCode


class AirportRead(BaseModel):
    airport_id: int
    name: str
    city: str
    country: str
    iata_code: str

    model_config = ConfigDict(from_attributes=True)
