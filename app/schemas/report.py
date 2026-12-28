from decimal import Decimal

from pydantic import BaseModel


class RouteSalesRead(BaseModel):
    source: str
    destination: str
    tickets_sold: int
    tickets_cancelled: int
    ticket_value: Decimal
