# FlightBase

A flight booking backend built with FastAPI and PostgreSQL. Search flights, pick a seat, book it, cancel it. The same seat is never sold twice, even when many people ask for it at the same moment.

**[Try the live demo](https://flightbase-nine.vercel.app)** or read the [API documentation](https://flightbase-nine.vercel.app/docs).

![Finding a flight, picking a seat, getting a boarding pass and cancelling](docs/demo.webp)

[Watch the full video](docs/demo.mp4)

> **Demo terms:** a payment gateway is not included. Booking is free, no money is taken and no real ticket is issued. All airlines, flights and prices are made up.

## What it does

- **Flight search** by route and date, with live prices and seats left
- **Seat maps** for every departure
- **Booking** that saves the booking and its ticket together, or saves nothing
- **Cancelling** that puts the seat back on sale
- **Route report** with tickets sold and their value
- **Sample data** for 10 Indian airports and 180 daily flights, refilled every day

## Run it

With Docker:

```bash
docker compose up
```

Or with your own PostgreSQL and Python 3.13:

```bash
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env           # then set DATABASE_URL
uvicorn app.main:app --reload
```

Open http://localhost:8000 for the demo page and http://localhost:8000/docs for the API documentation. With `AUTO_SETUP=1` the tables and sample flights are created on the first start.

| Setting | What it is for |
| --- | --- |
| `DATABASE_URL` | PostgreSQL address. `POSTGRES_URL` works too. |
| `AUTO_SETUP` | `1` creates tables and sample flights at start, and adds new flights every day |
| `ADMIN_KEY` | Unlocks the admin endpoints. While it is empty they stay closed. |

To set up by hand instead, run `alembic upgrade head` and then `python seed.py`.

## API

| Method | Path | What it does |
| --- | --- | --- |
| GET | `/flights/search` | Flights for a route, date and cabin, with price and seats left |
| GET | `/schedules/{id}/seats` | Seat map of one departure |
| POST | `/bookings/book-ticket` | Book a chosen seat, or be given one |
| GET | `/bookings/{reference}` | Look up a booking |
| PUT | `/bookings/{reference}/cancel` | Cancel and free the seat |
| GET | `/reports/routes` | Best-selling routes |
| GET | `/airports/`, `/flights/`, `/schedules/`, `/fares/` | Browse the data |
| GET | `/passengers/`, `/bookings/` | Admin only |
| POST | `/airports/` | Admin only |

```bash
curl -X POST localhost:8000/bookings/book-ticket -H "Content-Type: application/json" -d '{
  "passenger_name": "Asha Rao", "email": "asha.rao@example.com", "phone": "+91 90000 00000",
  "passport_no": "Z1234567", "source": "DEL", "destination": "BOM", "travel_date": "2027-01-05",
  "seat_class": "Economy"
}'
```

Use a date within the next 10 days. Admin endpoints need an `X-Admin-Key` header.

## How a seat is sold only once

```mermaid
sequenceDiagram
    participant A as Buyer A
    participant B as Buyer B
    participant DB as PostgreSQL
    A->>DB: book_ticket(flight 11, seat 14C)
    DB->>DB: lock the row for flight 11
    B->>DB: book_ticket(flight 11, seat 14C)
    Note over B,DB: B waits for the lock
    DB-->>A: booked, lock released
    DB->>DB: seat 14C now has a live ticket
    DB-->>B: seat_taken (HTTP 409)
```

There are two layers:

1. **A row lock.** The `book_ticket` function locks the departure first, so people booking the same flight take turns. Other flights are not held up.
2. **A unique index.** `uq_ticket_live_seat` allows one live ticket per seat per departure. Even code that skips the function cannot sell a seat twice. Cancelled tickets are left out of the index, so their seats can be sold again.

## Database

```mermaid
erDiagram
    AIRLINE ||--o{ AIRCRAFT : owns
    AIRLINE ||--o{ FLIGHT : operates
    AIRPORT ||--o{ FLIGHT : "origin and destination"
    AIRCRAFT ||--o{ SEAT : has
    SEAT_CLASS ||--o{ SEAT : groups
    SEAT_CLASS ||--o{ FARE : prices
    FLIGHT ||--o{ FARE : has
    FLIGHT ||--o{ SCHEDULE : "departs as"
    AIRCRAFT ||--o{ SCHEDULE : flies
    SCHEDULE ||--o{ SCHEDULE_CREW : staffed
    CREW ||--o{ SCHEDULE_CREW : works
    PASSENGER ||--o{ BOOKING : makes
    BOOKING ||--o{ TICKET : contains
    SCHEDULE ||--o{ TICKET : for
    SEAT ||--o{ TICKET : reserves
    FARE ||--o{ TICKET : "charged at"
```

| In the database | Job |
| --- | --- |
| `flight_availability` (view) | Price, seats and seats left for each departure and cabin |
| `route_sales` (view) | Tickets sold, cancelled and their value for each route |
| `book_ticket` (function) | Checks the flight and seat, then saves the booking and ticket |
| `cancel_booking` (function) | Cancels and frees the seat |

They are created in [`0002_safe_bookings.py`](alembic/versions/0002_safe_bookings.py).

## Project layout

```text
app/
  api/        endpoints
  services/   booking logic, sample data, first-start setup
  models/     database tables
  schemas/    request and response shapes, with validation
  static/     demo page
alembic/      database migrations
tests/        44 tests that run against a real PostgreSQL
```

## Tests

```bash
export TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/flightbase_test
pytest
```

Create the `flightbase_test` database first. The tests wipe the database they use, so they refuse any name that does not end in `_test`. They include 20 people booking one seat at once, 20 people booking the last 12 first-class seats, and cancelling after departure.

## Deploy to Vercel

1. Import this repository in Vercel. FastAPI is detected without extra settings.
2. Add a Neon Postgres database from the Storage tab. It sets `DATABASE_URL`. Pick Singapore, or change `regions` in `vercel.json` to match, so the app runs next to its data.
3. Add `AUTO_SETUP` with the value `1`, then deploy again.

## Limits

- There is no payment gateway. A real one would hold the seat for a few minutes, take the payment, then confirm.
- One booking holds one ticket. There are no group or connecting bookings.
- There are no user accounts. Anyone who has a booking reference can see or cancel that booking, but contact details are never shown.
- Aircraft movements are simplified: a plane can be scheduled on two flights at once.
- Details typed into the demo are deleted within days of the flight.
