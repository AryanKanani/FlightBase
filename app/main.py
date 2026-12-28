from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.airports import router as airports_router
from app.api.bookings import router as bookings_router
from app.api.fares import router as fares_router
from app.api.flights import router as flights_router
from app.api.passengers import router as passengers_router
from app.api.reports import router as reports_router
from app.api.schedules import router as schedules_router
from app.core.config import settings
from app.db.session import get_db
from app.services.demo import set_up


@asynccontextmanager
async def lifespan(_: FastAPI):
    if settings.auto_setup:
        await run_in_threadpool(set_up)
    yield


app = FastAPI(
    title="FlightBase API",
    description="Flight search, seat maps, booking and cancellation on PostgreSQL. Sample data only.",
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(airports_router)
app.include_router(flights_router)
app.include_router(schedules_router)
app.include_router(fares_router)
app.include_router(bookings_router)
app.include_router(reports_router)
app.include_router(passengers_router)


@app.get("/", include_in_schema=False)
def demo_page() -> FileResponse:
    return FileResponse(Path(__file__).parent / "static" / "index.html")


@app.get("/health", tags=["Health"])
def health_check(db: Session = Depends(get_db)) -> dict[str, str]:
    db.execute(text("SELECT 1"))
    return {"status": "ok"}
