from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.report import RouteSalesRead

router = APIRouter(prefix="/reports", tags=["Reports"])


@router.get("/routes", response_model=list[RouteSalesRead])
def route_sales(limit: int = Query(10, ge=1, le=100), db: Session = Depends(get_db)):
    """Best-selling routes first. Totals only, no passenger details."""
    return (
        db.execute(
            text("SELECT * FROM route_sales ORDER BY ticket_value DESC, source, destination LIMIT :limit"),
            {"limit": limit},
        )
        .mappings()
        .all()
    )
