from datetime import datetime, timedelta, timezone
from sqlalchemy import select
from sqlalchemy.orm import Session
from . import security
from .models import User, Event
from .services import create_event_with_seats


def seed_demo(db: Session) -> None:
    if db.scalars(select(User.id)).first():
        return
    org = User(name="Demo Organizer", email="org@seatlock.dev", phone="9000000001",
               password_hash=security.hash_password("organizer123"), role="ORGANIZER")
    usr = User(name="Demo User", email="demo@seatlock.dev", phone="9000000002",
               password_hash=security.hash_password("demo12345"), role="USER")
    db.add_all([org, usr])
    db.commit()
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    for name, venue, days, price in [
        ("Rock Night Live", "Palace Grounds, Bengaluru", 20, 150000),
        ("Classical Evening", "Chowdiah Memorial Hall, Bengaluru", 9, 80000),
        ("Stand-up Comedy Night", "Ranga Shankara, Bengaluru", 4, 60000),
    ]:
        create_event_with_seats(db, name=name, venue=venue, starts_at=now + timedelta(days=days, hours=2),
                                rows=6, cols=10, price_paise=price, organizer_id=org.id)
