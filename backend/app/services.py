from datetime import datetime
from sqlalchemy.orm import Session
from .models import BookingEvent, Event, Seat


def create_event_with_seats(db: Session, *, name: str, venue: str, starts_at: datetime, rows: int,
                            cols: int, price_paise: int, organizer_id: int | None) -> Event:
    ev = Event(name=name, venue=venue, starts_at=starts_at, organizer_id=organizer_id)
    db.add(ev)
    db.flush()
    for i in range(rows):
        for j in range(1, cols + 1):
            db.add(Seat(event_id=ev.id, label=f"{chr(65 + i)}{j}", price_paise=price_paise))
    db.commit()
    return ev


def log_event(db: Session, booking_id: str, kind: str, note: str = "") -> None:
    db.add(BookingEvent(booking_id=booking_id, kind=kind, note=note[:300]))
