"""Sample airlines, routes, departures and bookings.

Safe to run again and again: it only adds what is missing, so the demo always has flights for the
next few days. Old departures are removed together with the passengers who were on them.
"""

from __future__ import annotations

import random
from datetime import datetime, time, timedelta
from decimal import Decimal
from itertools import permutations
from math import asin, cos, radians, sin, sqrt

from faker import Faker
from sqlalchemy import insert, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.clock import local_now
from app.models import (
    Aircraft,
    Airline,
    Airport,
    Crew,
    Fare,
    Flight,
    Passenger,
    Schedule,
    ScheduleCrew,
    Seat,
    SeatClass,
)
from app.services.bookings import REFERENCE_ALPHABET

DAYS_AHEAD = 10
DAYS_KEPT = 2
SAMPLE_EMAIL_DOMAIN = "sample.flightbase.example"

AIRLINES = [
    ("SkyJet Airways", "SJ", "A320", "Airbus", 180),
    ("Nimbus Air", "NB", "B737", "Boeing", 160),
    ("AeroVista", "AV", "A321", "Airbus", 200),
    ("BlueHarbor Airlines", "BH", "A319", "Airbus", 150),
    ("Orbit Air", "OA", "E175", "Embraer", 76),
]

# Name, city, code, latitude, longitude. The position sets flight time and price.
AIRPORTS = [
    ("Indira Gandhi International Airport", "Delhi", "DEL", 28.56, 77.10),
    ("Chhatrapati Shivaji Maharaj International Airport", "Mumbai", "BOM", 19.09, 72.87),
    ("Kempegowda International Airport", "Bengaluru", "BLR", 13.20, 77.71),
    ("Rajiv Gandhi International Airport", "Hyderabad", "HYD", 17.24, 78.43),
    ("Chennai International Airport", "Chennai", "MAA", 12.99, 80.17),
    ("Netaji Subhas Chandra Bose International Airport", "Kolkata", "CCU", 22.65, 88.45),
    ("Sardar Vallabhbhai Patel International Airport", "Ahmedabad", "AMD", 23.07, 72.63),
    ("Goa International Airport", "Goa", "GOI", 15.38, 73.83),
    ("Pune Airport", "Pune", "PNQ", 18.58, 73.92),
    ("Jaipur International Airport", "Jaipur", "JAI", 26.82, 75.81),
]
POSITIONS = {code: (latitude, longitude) for _, _, code, latitude, longitude in AIRPORTS}

SEAT_CLASSES = [
    ("Economy", "Standard cabin seating", Decimal("1")),
    ("Business", "Business cabin seating", Decimal("2.4")),
    ("First", "Premium first-class seating", Decimal("4")),
]
PRICE_MULTIPLIER = {name: multiplier for name, _, multiplier in SEAT_CLASSES}


def seed_database(db: Session) -> None:
    if db.query(Airline).first() is None:
        _create_reference_data(db)
    _add_missing_routes(db)
    _remove_old_departures(db)
    _add_sample_bookings(db, _add_missing_departures(db))
    db.commit()


def _distance_km(source: str, destination: str) -> float:
    lat1, lon1, lat2, lon2 = map(radians, (*POSITIONS[source], *POSITIONS[destination]))
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371 * asin(sqrt(h))


def _flight_time(source: str, destination: str) -> timedelta:
    minutes = 35 + _distance_km(source, destination) / 750 * 60
    return timedelta(minutes=5 * round(minutes / 5))


def _price(source: str, destination: str, seat_class: str) -> Decimal:
    economy = Decimal(round((2200 + 2.6 * _distance_km(source, destination)) / 50) * 50)
    return economy * PRICE_MULTIPLIER[seat_class]


def _create_reference_data(db: Session) -> None:
    fake = Faker("en_IN")
    fake.seed_instance(42)

    airlines = [Airline(name=name, iata_code=code) for name, code, *_ in AIRLINES]
    classes = [SeatClass(class_name=name, description=description) for name, description, _ in SEAT_CLASSES]
    db.add_all(airlines + classes)
    db.add_all(Airport(name=n, city=c, country="India", iata_code=code) for n, c, code, *_ in AIRPORTS)
    db.flush()

    economy, business, first = (seat_class.class_id for seat_class in classes)
    for airline, (_, _, model, manufacturer, total_seats) in zip(airlines, AIRLINES):
        aircraft = Aircraft(
            airline_id=airline.airline_id, model=model, manufacturer=manufacturer, total_seats=total_seats
        )
        db.add(aircraft)
        db.flush()
        db.execute(
            insert(Seat),
            [
                {
                    "aircraft_id": aircraft.aircraft_id,
                    "seat_number": f"{index // 6 + 1}{'ABCDEF'[index % 6]}",
                    "class_id": first if index < 12 else business if index < 24 else economy,
                }
                for index in range(total_seats)
            ],
        )

    roles = ["Pilot", "Co-Pilot", "Cabin Crew", "Cabin Crew"]
    db.add_all(Crew(name=fake.name(), role=role, contact=fake.phone_number()) for role in roles * 10)
    db.add_all(
        Passenger(
            name=fake.name(),
            email=f"passenger{number}@{SAMPLE_EMAIL_DOMAIN}",
            phone=fake.phone_number(),
            passport_no=f"X{number:07d}",
        )
        for number in range(1, 301)
    )
    db.flush()


def _add_missing_routes(db: Session) -> None:
    airlines = db.query(Airline).order_by(Airline.airline_id).all()
    airports = [a for a in db.query(Airport).order_by(Airport.airport_id) if a.iata_code in POSITIONS]
    classes = [c for c in db.query(SeatClass).order_by(SeatClass.class_id) if c.class_name in PRICE_MULTIPLIER]
    existing = set(db.scalars(select(Flight.flight_number)))

    # Two airlines fly every route.
    for index, (origin, destination) in enumerate(permutations(airports, 2)):
        for turn in range(2):
            airline = airlines[(index + 2 * turn) % len(airlines)]
            flight_number = f"{airline.iata_code}{100 + 2 * index + turn}"
            if flight_number in existing:
                continue
            db.add(
                Flight(
                    airline_id=airline.airline_id,
                    flight_number=flight_number,
                    origin_airport_id=origin.airport_id,
                    destination_airport_id=destination.airport_id,
                    fares=[
                        Fare(
                            class_id=c.class_id,
                            price=_price(origin.iata_code, destination.iata_code, c.class_name) + 150 * turn,
                        )
                        for c in classes
                    ],
                )
            )
    db.flush()


def _remove_old_departures(db: Session) -> None:
    cutoff = {"cutoff": local_now() - timedelta(days=DAYS_KEPT)}
    old = "SELECT schedule_id FROM schedule WHERE departure_time < :cutoff"
    old_bookings = list(
        db.scalars(text(f"SELECT DISTINCT booking_id FROM ticket WHERE schedule_id IN ({old})"), cutoff)
    )
    db.execute(text(f"DELETE FROM ticket WHERE schedule_id IN ({old})"), cutoff)
    db.execute(text("DELETE FROM booking WHERE booking_id = ANY(:ids)"), {"ids": old_bookings})
    db.execute(text(f"DELETE FROM schedule_crew WHERE schedule_id IN ({old})"), cutoff)
    db.execute(text("DELETE FROM schedule WHERE departure_time < :cutoff"), cutoff)
    # People who tried the demo are forgotten once their flight is gone.
    db.execute(
        text(
            "DELETE FROM passenger p WHERE p.email NOT LIKE :sample "
            "AND NOT EXISTS (SELECT 1 FROM booking b WHERE b.passenger_id = p.passenger_id)"
        ),
        {"sample": f"%@{SAMPLE_EMAIL_DOMAIN}"},
    )


def _add_missing_departures(db: Session) -> list:
    """Every flight leaves once a day, always at the same time. Returns the new departures."""
    now = local_now()
    aircraft_by_airline = {a.airline_id: a.aircraft_id for a in db.query(Aircraft)}
    codes = {airport.airport_id: airport.iata_code for airport in db.query(Airport)}

    rows = []
    for flight in db.query(Flight).order_by(Flight.flight_id):
        source, destination = codes[flight.origin_airport_id], codes[flight.destination_airport_id]
        if source not in POSITIONS or destination not in POSITIONS or flight.airline_id not in aircraft_by_airline:
            continue
        slot = random.Random(flight.flight_number).randrange(17 * 12)  # five-minute steps from 05:00 to 21:55
        for day in range(DAYS_AHEAD + 1):
            departure = datetime.combine(now.date() + timedelta(days=day), time(5)) + timedelta(minutes=5 * slot)
            if departure > now:
                rows.append(
                    {
                        "flight_id": flight.flight_id,
                        "aircraft_id": aircraft_by_airline[flight.airline_id],
                        "departure_time": departure,
                        "arrival_time": departure + _flight_time(source, destination),
                        "status": "Scheduled",
                    }
                )
    if not rows:
        return []
    return db.execute(
        pg_insert(Schedule)
        .on_conflict_do_nothing(constraint="uq_schedule_flight_departure")
        .returning(Schedule.schedule_id, Schedule.flight_id, Schedule.aircraft_id),
        rows,
    ).all()


def _add_sample_bookings(db: Session, departures: list) -> None:
    """Sell seats on each new departure so the seat maps look lived in.

    PostgreSQL picks the seats itself, which is far quicker than sending every ticket over the network.
    """
    if not departures:
        return
    ids = [departure.schedule_id for departure in departures]
    values = {
        "ids": ids,
        "today": local_now().date(),
        "sample": f"%@{SAMPLE_EMAIL_DOMAIN}",
        "alphabet": REFERENCE_ALPHABET,
    }

    # How full each flight is varies from 10% to 70%. The dice are rolled in "roll", once per seat.
    # In a plain WHERE, PostgreSQL would roll once per flight and sell all of its seats or none.
    db.execute(
        text(
            """
            CREATE TEMP TABLE sale ON COMMIT DROP AS
            WITH departure AS MATERIALIZED (
                SELECT schedule_id, flight_id, aircraft_id, 0.1 + 0.6 * random() AS fullness
                FROM schedule WHERE schedule_id = ANY(:ids)
            ), roll AS MATERIALIZED (
                SELECT d.schedule_id, d.fullness, seat.seat_id, f.fare_id, f.price,
                       random() AS sold, random() AS person, floor(random() * 1073741824)::int AS code
                FROM departure d
                JOIN seat ON seat.aircraft_id = d.aircraft_id
                JOIN fare f ON f.flight_id = d.flight_id AND f.class_id = seat.class_id
            ), picked AS (
                SELECT schedule_id, seat_id, fare_id, price, person,
                       substr(:alphabet, 1 + (code & 31), 1) || substr(:alphabet, 1 + ((code >> 5) & 31), 1)
                       || substr(:alphabet, 1 + ((code >> 10) & 31), 1) || substr(:alphabet, 1 + ((code >> 15) & 31), 1)
                       || substr(:alphabet, 1 + ((code >> 20) & 31), 1) || substr(:alphabet, 1 + ((code >> 25) & 31), 1)
                       AS reference
                FROM roll WHERE sold < fullness
            ), people AS MATERIALIZED (
                SELECT array_agg(passenger_id) AS ids FROM passenger WHERE email LIKE :sample
            )
            SELECT DISTINCT ON (picked.reference) picked.*,
                   people.ids[1 + floor(picked.person * cardinality(people.ids))::int] AS passenger_id
            FROM picked CROSS JOIN people
            WHERE cardinality(people.ids) > 0
              AND NOT EXISTS (SELECT 1 FROM booking b WHERE b.reference = picked.reference)
            """
        ),
        values,
    )
    db.execute(
        text(
            """
            INSERT INTO booking (reference, passenger_id, booking_date, status, total_price)
            SELECT reference, passenger_id, :today, 'Confirmed', price FROM sale
            """
        ),
        values,
    )
    db.execute(
        text(
            """
            INSERT INTO ticket (booking_id, schedule_id, seat_id, fare_id, sequence_number,
                                layover_minutes, price, issue_date)
            SELECT b.booking_id, sale.schedule_id, sale.seat_id, sale.fare_id, 1, 0, sale.price, :today
            FROM sale JOIN booking b USING (reference)
            """
        ),
        values,
    )

    crew = list(db.scalars(select(Crew.crew_id).order_by(Crew.crew_id)))
    if len(crew) >= 4:
        db.execute(
            insert(ScheduleCrew),
            [
                {"schedule_id": schedule_id, "crew_id": crew[(4 * index + n) % len(crew)]}
                for index, schedule_id in enumerate(ids)
                for n in range(4)
            ],
        )
