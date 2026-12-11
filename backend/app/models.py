import uuid
from datetime import datetime, timezone
from sqlalchemy import String, Integer, ForeignKey, UniqueConstraint, DateTime, Text
from sqlalchemy.orm import Mapped, mapped_column
from .db import Base


def _now():
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    email: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    phone: Mapped[str] = mapped_column(String(15))
    password_hash: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(12), default="USER")  # USER | ORGANIZER
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Event(Base):
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    venue: Mapped[str] = mapped_column(String(200), default="")
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    organizer_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)


class Seat(Base):
    __tablename__ = "seats"
    __table_args__ = (UniqueConstraint("event_id", "label", name="uq_seat_label"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id"), index=True)
    label: Mapped[str] = mapped_column(String(10))
    price_paise: Mapped[int] = mapped_column(Integer, default=50000)


class Booking(Base):
    __tablename__ = "bookings"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id"), index=True)
    user_id: Mapped[str] = mapped_column(String(64), index=True)
    hold_id: Mapped[str] = mapped_column(String(64), default="")
    seat_ids_json: Mapped[str] = mapped_column(Text)
    attendees_json: Mapped[str] = mapped_column(Text, default="[]")
    contact_email: Mapped[str] = mapped_column(String(160), default="")
    contact_phone: Mapped[str] = mapped_column(String(15), default="")
    amount_paise: Mapped[int] = mapped_column(Integer)
    charge_paise: Mapped[int] = mapped_column(Integer, default=0)
    refund_paise: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="PENDING")  # PENDING|CONFIRMED|CANCELLED|NEEDS_REFUND
    razorpay_order_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    qr_token: Mapped[str] = mapped_column(String(64), default=lambda: uuid.uuid4().hex, unique=True)
    checked_in: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BookingSeat(Base):
    """Final guard: one confirmed row per (event, seat). DB enforces no double-booking."""
    __tablename__ = "booking_seats"
    __table_args__ = (UniqueConstraint("event_id", "seat_id", name="uq_event_seat_booked"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    booking_id: Mapped[str] = mapped_column(ForeignKey("bookings.id"), index=True)
    event_id: Mapped[int] = mapped_column(Integer)
    seat_id: Mapped[int] = mapped_column(ForeignKey("seats.id"))


class BookingEvent(Base):
    """Append-only audit trail per booking (tracking-style status timeline)."""
    __tablename__ = "booking_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    booking_id: Mapped[str] = mapped_column(ForeignKey("bookings.id"), index=True)
    kind: Mapped[str] = mapped_column(String(30))
    note: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
