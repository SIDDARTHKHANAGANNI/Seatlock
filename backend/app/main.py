import json
import os
from fastapi import FastAPI, Depends, HTTPException, Header, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import locks, payments
from .db import Base, engine, get_db
from .models import Event, Seat, Booking, BookingSeat

MAX_SEATS = 6
app = FastAPI(title="SeatLock")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.on_event("startup")
def _init():
    Base.metadata.create_all(engine)


def user_id(x_user_id: str = Header(default="")) -> str:
    if not x_user_id:
        raise HTTPException(401, "X-User-Id header required")
    return x_user_id


class EventIn(BaseModel):
    name: str
    venue: str = ""
    rows: int = Field(5, ge=1, le=26)
    cols: int = Field(10, ge=1, le=50)
    price_paise: int = 50000


class HoldIn(BaseModel):
    event_id: int
    seat_ids: list[int] = Field(min_length=1, max_length=MAX_SEATS)


class CheckoutIn(BaseModel):
    hold_id: str


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/events")
def create_event(body: EventIn, db: Session = Depends(get_db)):
    ev = Event(name=body.name, venue=body.venue)
    db.add(ev)
    db.flush()
    for i in range(body.rows):
        for j in range(1, body.cols + 1):
            db.add(Seat(event_id=ev.id, label=f"{chr(65 + i)}{j}", price_paise=body.price_paise))
    db.commit()
    return {"id": ev.id, "name": ev.name}


@app.get("/events")
def list_events(db: Session = Depends(get_db)):
    return [{"id": e.id, "name": e.name, "venue": e.venue} for e in db.scalars(select(Event))]


@app.get("/events/{event_id}/seats")
def seat_map(event_id: int, db: Session = Depends(get_db)):
    seats = db.scalars(select(Seat).where(Seat.event_id == event_id).order_by(Seat.id)).all()
    if not seats:
        raise HTTPException(404, "event not found")
    booked = set(db.scalars(select(BookingSeat.seat_id).where(BookingSeat.event_id == event_id)))
    held = locks.held_seat_ids(event_id, [s.id for s in seats])
    return [
        {
            "id": s.id, "label": s.label, "price_paise": s.price_paise,
            "status": "BOOKED" if s.id in booked else "HELD" if s.id in held else "AVAILABLE",
        }
        for s in seats
    ]


@app.post("/holds")
def create_hold(body: HoldIn, uid: str = Depends(user_id), db: Session = Depends(get_db)):
    ids = sorted(set(body.seat_ids))
    found = db.scalars(select(Seat.id).where(Seat.event_id == body.event_id, Seat.id.in_(ids))).all()
    if len(found) != len(ids):
        raise HTTPException(404, "seat not found")
    if db.scalars(select(BookingSeat.id).where(BookingSeat.event_id == body.event_id, BookingSeat.seat_id.in_(ids))).first():
        raise HTTPException(409, "seat already booked")
    hold = locks.acquire(body.event_id, ids, uid)
    if not hold:
        raise HTTPException(409, "seat held by another user")
    return hold


@app.delete("/holds/{hold_id}")
def release_hold(hold_id: str, uid: str = Depends(user_id)):
    meta = locks.get_hold(hold_id)
    if not meta or meta["user_id"] != uid:
        raise HTTPException(404, "hold not found")
    locks.release(hold_id, meta["event_id"], meta["seat_ids"])
    return {"released": True}


@app.post("/checkout")
def checkout(body: CheckoutIn, uid: str = Depends(user_id), db: Session = Depends(get_db)):
    meta = locks.get_hold(body.hold_id)
    if not meta or meta["user_id"] != uid:
        raise HTTPException(410, "hold expired")
    seats = db.scalars(select(Seat).where(Seat.id.in_(meta["seat_ids"]))).all()
    amount = sum(s.price_paise for s in seats)
    booking = Booking(
        event_id=meta["event_id"], user_id=uid, amount_paise=amount,
        seat_ids_json=json.dumps(meta["seat_ids"]), razorpay_order_id="pending",
    )
    db.add(booking)
    db.flush()
    booking.razorpay_order_id = payments.create_order(amount, booking.id)
    db.commit()
    return {"booking_id": booking.id, "order_id": booking.razorpay_order_id, "amount_paise": amount,
            "key_id": payments.KEY_ID}


def confirm_order(db: Session, order_id: str) -> str:
    """Idempotent. Insert unique seat rows; conflict => NEEDS_REFUND."""
    b = db.scalars(select(Booking).where(Booking.razorpay_order_id == order_id)).first()
    if not b:
        raise HTTPException(404, "order not found")
    if b.status != "PENDING":
        return b.status
    seat_ids = json.loads(b.seat_ids_json)
    try:
        for sid in seat_ids:
            db.add(BookingSeat(booking_id=b.id, event_id=b.event_id, seat_id=sid))
        b.status = "CONFIRMED"
        db.commit()
    except IntegrityError:
        db.rollback()
        b = db.get(Booking, b.id)
        b.status = "NEEDS_REFUND"
        db.commit()
    # free holds owned by this user's booking (token match inside Lua)
    meta_keys = [locks.seat_key(b.event_id, s) for s in seat_ids]
    for k in meta_keys:
        token = locks.r.get(k)
        if token:
            locks.release(token, b.event_id, seat_ids)
            break
    return b.status


@app.post("/webhooks/razorpay")
async def razorpay_webhook(request: Request, db: Session = Depends(get_db),
                           x_razorpay_signature: str = Header(default="")):
    raw = await request.body()
    if not payments.verify_signature(raw, x_razorpay_signature):
        raise HTTPException(400, "bad signature")
    data = json.loads(raw)
    if data.get("event") == "payment.captured":
        order_id = data["payload"]["payment"]["entity"]["order_id"]
        return {"status": confirm_order(db, order_id)}
    return {"ignored": True}


if os.getenv("DEV_MODE", "1") == "1":
    @app.post("/dev/pay/{order_id}")
    def dev_pay(order_id: str, db: Session = Depends(get_db)):
        return {"status": confirm_order(db, order_id)}


@app.get("/bookings/{booking_id}")
def get_booking(booking_id: str, uid: str = Depends(user_id), db: Session = Depends(get_db)):
    b = db.get(Booking, booking_id)
    if not b or b.user_id != uid:
        raise HTTPException(404, "not found")
    return {"id": b.id, "status": b.status, "seat_ids": json.loads(b.seat_ids_json),
            "qr_token": b.qr_token if b.status == "CONFIRMED" else None}


@app.get("/organizer/events/{event_id}/stats")
def stats(event_id: int, db: Session = Depends(get_db)):
    total = len(db.scalars(select(Seat.id).where(Seat.event_id == event_id)).all())
    bookings = db.scalars(select(Booking).where(Booking.event_id == event_id, Booking.status == "CONFIRMED")).all()
    sold = sum(len(json.loads(b.seat_ids_json)) for b in bookings)
    return {"total_seats": total, "sold": sold, "revenue_paise": sum(b.amount_paise for b in bookings),
            "checked_in": sum(b.checked_in for b in bookings)}


@app.post("/checkin/{qr_token}")
def check_in(qr_token: str, db: Session = Depends(get_db)):
    b = db.scalars(select(Booking).where(Booking.qr_token == qr_token, Booking.status == "CONFIRMED")).first()
    if not b:
        raise HTTPException(404, "invalid ticket")
    if b.checked_in:
        raise HTTPException(409, "already checked in")
    b.checked_in = 1
    db.commit()
    return {"ok": True, "seats": json.loads(b.seat_ids_json)}
