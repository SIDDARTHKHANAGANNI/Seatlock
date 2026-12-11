import asyncio
import csv
import hmac
import io
import json
import logging
import os
import re
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Literal, Optional

import jwt
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import locks, payments, policy, ratelimit, security
from .db import Base, SessionLocal, engine, get_db
from .models import Booking, BookingEvent, BookingSeat, Event, Seat, User
from .services import create_event_with_seats, log_event

MAX_SEATS = 6
ORGANIZER_INVITE_CODE = os.getenv("ORGANIZER_INVITE_CODE", "SEATLOCK-ORG")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(engine)
    if os.getenv("SEED_DEMO", "0") == "1":
        from .seed import seed_demo
        with SessionLocal() as db:
            seed_demo(db)
    yield


app = FastAPI(title="SeatLock", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=os.getenv("CORS_ORIGINS", "*").split(","), allow_methods=["*"], allow_headers=["*"],
                   expose_headers=["X-Request-ID", "Retry-After"])
logging.basicConfig(level=logging.INFO, format="%(message)s")
access_log = logging.getLogger("seatlock.access")


@app.middleware("http")
async def request_log(request: Request, call_next):
    rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
    start = time.perf_counter()
    response = await call_next(request)
    response.headers["X-Request-ID"] = rid
    access_log.info(json.dumps({"rid": rid, "method": request.method, "path": request.url.path,
                                "status": response.status_code,
                                "ms": round((time.perf_counter() - start) * 1000, 1)}))
    return response


bearer = HTTPBearer(auto_error=False)


# ---------- auth plumbing ----------
def current_user(creds: Optional[HTTPAuthorizationCredentials] = Depends(bearer),
                 db: Session = Depends(get_db)) -> User:
    if not creds:
        raise HTTPException(401, "Sign in required.")
    try:
        payload = security.read_token(creds.credentials)
    except jwt.PyJWTError:
        raise HTTPException(401, "Session expired. Sign in again.")
    user = db.get(User, int(payload["sub"]))
    if not user:
        raise HTTPException(401, "Account not found.")
    return user


def require_attendee(user: User = Depends(current_user)) -> User:
    if user.role != "USER":
        raise HTTPException(403, "Organizer accounts cannot book tickets. Use an attendee account.")
    return user


def require_organizer(user: User = Depends(current_user)) -> User:
    if user.role != "ORGANIZER":
        raise HTTPException(403, "Organizer access only.")
    return user


def user_out(u: User) -> dict:
    return {"id": u.id, "name": u.name, "email": u.email, "phone": u.phone, "role": u.role}


def clean_phone(p: str) -> str:
    digits = re.sub(r"[\s\-+]", "", p)
    if digits.startswith("91") and len(digits) == 12:
        digits = digits[2:]
    if not re.fullmatch(r"\d{10}", digits):
        raise HTTPException(422, "Phone must be a 10 digit number.")
    return digits


def clean_email(e: str) -> str:
    e = e.strip().lower()
    if not EMAIL_RE.match(e):
        raise HTTPException(422, "Enter a valid email address.")
    return e


# ---------- schemas ----------
class RegisterIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    email: str
    phone: str
    password: str = Field(min_length=8, max_length=128)


class OrganizerRegisterIn(RegisterIn):
    invite_code: str


class LoginIn(BaseModel):
    email: str
    password: str


class EventIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    venue: str = Field(default="", max_length=200)
    starts_at: datetime
    rows: int = Field(5, ge=1, le=26)
    cols: int = Field(10, ge=1, le=50)
    price_paise: int = Field(50000, ge=100)


class HoldIn(BaseModel):
    event_id: int
    seat_ids: list[int] = Field(min_length=1, max_length=MAX_SEATS)


class Attendee(BaseModel):
    seat_id: int
    name: str = Field(min_length=2, max_length=80)


class CheckoutIn(BaseModel):
    hold_id: str
    contact_email: str
    contact_phone: str
    attendees: list[Attendee] = Field(min_length=1, max_length=MAX_SEATS)


class SandboxPayIn(BaseModel):
    order_id: str
    method: Literal["card", "upi", "netbanking"]
    card_number: Optional[str] = None
    upi_id: Optional[str] = None
    bank: Optional[str] = None


class CheckinIn(BaseModel):
    code: str


@app.get("/health")
def health():
    return {"ok": True}


# ---------- auth ----------
def _register(db: Session, body: RegisterIn, role: str) -> dict:
    email = clean_email(body.email)
    if db.scalars(select(User.id).where(User.email == email)).first():
        raise HTTPException(409, "An account with this email already exists.")
    user = User(name=body.name.strip(), email=email, phone=clean_phone(body.phone),
                password_hash=security.hash_password(body.password), role=role)
    db.add(user)
    db.commit()
    return {"token": security.make_token(user.id, user.role), "user": user_out(user)}


def _login(db: Session, body: LoginIn, role: str) -> dict:
    user = db.scalars(select(User).where(User.email == body.email.strip().lower())).first()
    if not user or not security.verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Invalid email or password.")
    if user.role != role:
        raise HTTPException(403, "This account belongs to the organizer portal." if user.role == "ORGANIZER"
                            else "This is an attendee account. Use the attendee sign in.")
    return {"token": security.make_token(user.id, user.role), "user": user_out(user)}


@app.post("/auth/register")
def register(body: RegisterIn, request: Request, db: Session = Depends(get_db)):
    ratelimit.check(f"register:{ratelimit.client_ip(request)}", 20, 60)
    return _register(db, body, "USER")


@app.post("/auth/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    ratelimit.check(f"login:{ratelimit.client_ip(request)}", 10, 60)
    return _login(db, body, "USER")


@app.post("/auth/organizer/register")
def organizer_register(body: OrganizerRegisterIn, request: Request, db: Session = Depends(get_db)):
    ratelimit.check(f"register:{ratelimit.client_ip(request)}", 20, 60)
    if not hmac.compare_digest(body.invite_code, ORGANIZER_INVITE_CODE):
        raise HTTPException(403, "Invalid organizer invite code.")
    return _register(db, body, "ORGANIZER")


@app.post("/auth/organizer/login")
def organizer_login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    ratelimit.check(f"login:{ratelimit.client_ip(request)}", 10, 60)
    return _login(db, body, "ORGANIZER")


@app.get("/auth/me")
def me(user: User = Depends(current_user)):
    return user_out(user)


# ---------- events ----------
def event_out(db: Session, e: Event) -> dict:
    total = db.scalar(select(func.count(Seat.id)).where(Seat.event_id == e.id)) or 0
    booked = db.scalar(select(func.count(BookingSeat.id)).where(BookingSeat.event_id == e.id)) or 0
    price = db.scalar(select(func.min(Seat.price_paise)).where(Seat.event_id == e.id)) or 0
    return {"id": e.id, "name": e.name, "venue": e.venue, "starts_at": policy.aware(e.starts_at).isoformat(),
            "price_paise": price, "total": total, "booked": booked}


@app.get("/cancellation-policy")
def cancellation_policy():
    return policy.public_policy()


@app.get("/events")
def list_events(db: Session = Depends(get_db)):
    return [event_out(db, e) for e in db.scalars(select(Event).order_by(Event.starts_at))]


@app.get("/events/{event_id}")
def get_event(event_id: int, db: Session = Depends(get_db)):
    e = db.get(Event, event_id)
    if not e:
        raise HTTPException(404, "Event not found.")
    return event_out(db, e)


@app.post("/events")
def create_event(body: EventIn, org: User = Depends(require_organizer), db: Session = Depends(get_db)):
    ratelimit.check(f"create_event:{org.id}", 5, 3600)
    if (db.scalar(select(func.count(Event.id)).where(Event.organizer_id == org.id)) or 0) >= 15:
        raise HTTPException(409, "Event limit reached for this account.")
    starts = policy.aware(body.starts_at)
    if starts <= datetime.now(timezone.utc):
        raise HTTPException(422, "Event date must be in the future.")
    ev = create_event_with_seats(db, name=body.name.strip(), venue=body.venue.strip(), starts_at=starts,
                                 rows=body.rows, cols=body.cols, price_paise=body.price_paise,
                                 organizer_id=org.id)
    
    return event_out(db, ev)


@app.get("/events/{event_id}/seats")
def seat_map(event_id: int, db: Session = Depends(get_db)):
    seats = db.scalars(select(Seat).where(Seat.event_id == event_id).order_by(Seat.id)).all()
    if not seats:
        raise HTTPException(404, "Event not found.")
    booked = set(db.scalars(select(BookingSeat.seat_id).where(BookingSeat.event_id == event_id)))
    held = locks.held_seat_ids(event_id, [s.id for s in seats])
    return [
        {"id": s.id, "label": s.label, "price_paise": s.price_paise,
         "status": "BOOKED" if s.id in booked else "HELD" if s.id in held else "AVAILABLE"}
        for s in seats
    ]


# ---------- holds ----------
@app.post("/holds")
def create_hold(body: HoldIn, user: User = Depends(require_attendee), db: Session = Depends(get_db)):
    ratelimit.check(f"hold:{user.id}", 30, 60)
    ev = db.get(Event, body.event_id)
    if not ev:
        raise HTTPException(404, "Event not found.")
    if policy.aware(ev.starts_at) <= datetime.now(timezone.utc):
        raise HTTPException(409, "This event has already started.")
    ids = sorted(set(body.seat_ids))
    found = db.scalars(select(Seat.id).where(Seat.event_id == body.event_id, Seat.id.in_(ids))).all()
    if len(found) != len(ids):
        raise HTTPException(404, "Seat not found.")
    if db.scalars(select(BookingSeat.id).where(BookingSeat.event_id == body.event_id,
                                               BookingSeat.seat_id.in_(ids))).first():
        raise HTTPException(409, "One or more seats are already booked.")
    hold = locks.acquire(body.event_id, ids, str(user.id))
    if not hold:
        raise HTTPException(409, "One or more seats are held by another user.")
    locks.publish(body.event_id)
    return hold


@app.delete("/holds/{hold_id}")
def release_hold(hold_id: str, user: User = Depends(require_attendee)):
    meta = locks.get_hold(hold_id)
    if not meta or meta["user_id"] != str(user.id):
        raise HTTPException(404, "Hold not found.")
    locks.release(hold_id, meta["event_id"], meta["seat_ids"])
    locks.publish(meta["event_id"])
    return {"released": True}


# ---------- checkout and payment ----------
@app.post("/checkout")
def checkout(body: CheckoutIn, user: User = Depends(require_attendee), db: Session = Depends(get_db),
             idempotency_key: str = Header(default="")):
    """Idempotency-Key header makes retries and double clicks return the same order."""
    ratelimit.check(f"checkout:{user.id}", 20, 60)
    idem = f"idem:{user.id}:{idempotency_key[:64]}" if idempotency_key else None
    if idem and not locks.r.set(idem, "__pending__", nx=True, ex=60):
        cached = locks.r.get(idem)
        if cached and cached != "__pending__":
            return json.loads(cached)
        raise HTTPException(409, "Duplicate request in progress.")
    try:
        meta = locks.get_hold(body.hold_id)
        if not meta or meta["user_id"] != str(user.id):
            raise HTTPException(410, "Seat hold expired. Select seats again.")
        if {a.seat_id for a in body.attendees} != set(meta["seat_ids"]) or len(body.attendees) != len(meta["seat_ids"]):
            raise HTTPException(400, "Provide exactly one attendee name for each held seat.")
        email, phone = clean_email(body.contact_email), clean_phone(body.contact_phone)
        seats = db.scalars(select(Seat).where(Seat.id.in_(meta["seat_ids"]))).all()
        amount = sum(s.price_paise for s in seats)
        booking = Booking(
            event_id=meta["event_id"], user_id=str(user.id), hold_id=body.hold_id, amount_paise=amount,
            seat_ids_json=json.dumps(meta["seat_ids"]), contact_email=email, contact_phone=phone,
            attendees_json=json.dumps([{"seat_id": a.seat_id, "name": a.name.strip()} for a in body.attendees]),
            razorpay_order_id=f"tmp_{uuid.uuid4().hex}",
        )
        db.add(booking)
        db.flush()
        booking.razorpay_order_id = payments.create_order(amount, booking.id)
        log_event(db, booking.id, "ORDER_CREATED", f"{len(seats)} seat(s) held, order created")
        db.commit()
        resp = {"booking_id": booking.id, "order_id": booking.razorpay_order_id,
                "amount_paise": amount, "key_id": payments.KEY_ID}
    except Exception:
        if idem:
            locks.r.delete(idem)
        raise
    if idem:
        locks.r.set(idem, json.dumps(resp), ex=86400)
    return resp


def confirm_order(db: Session, order_id: str) -> str:
    """Idempotent. Row lock stops concurrent confirms. Unique seat rows; conflict => NEEDS_REFUND."""
    b = db.scalars(select(Booking).where(Booking.razorpay_order_id == order_id).with_for_update()).first()
    if not b:
        raise HTTPException(404, "Order not found.")
    if b.status != "PENDING":
        db.rollback()
        return b.status
    seat_ids = json.loads(b.seat_ids_json)
    booking_id, event_id, hold_id = b.id, b.event_id, b.hold_id
    try:
        for sid in seat_ids:
            db.add(BookingSeat(booking_id=booking_id, event_id=event_id, seat_id=sid))
        b.status = "CONFIRMED"
        log_event(db, booking_id, "PAYMENT_CAPTURED", "Payment received")
        log_event(db, booking_id, "CONFIRMED", f"{len(seat_ids)} seat(s) confirmed")
        db.commit()
        status = "CONFIRMED"
    except IntegrityError:
        db.rollback()
        b = db.get(Booking, booking_id)
        b.status = "NEEDS_REFUND"
        log_event(db, booking_id, "PAYMENT_CAPTURED", "Payment received")
        log_event(db, booking_id, "NEEDS_REFUND", "Seat was taken after the hold expired. Full refund due.")
        db.commit()
        status = "NEEDS_REFUND"
    if hold_id:
        locks.release(hold_id, event_id, seat_ids)
    locks.publish(event_id)
    return status


@app.post("/payments/sandbox")
def sandbox_pay(body: SandboxPayIn, user: User = Depends(require_attendee), db: Session = Depends(get_db)):
    """Mock payment gateway. Card data is validated and discarded, never stored."""
    if not payments.SANDBOX:
        raise HTTPException(404, "Not found.")
    b = db.scalars(select(Booking).where(Booking.razorpay_order_id == body.order_id)).first()
    if not b or b.user_id != str(user.id):
        raise HTTPException(404, "Order not found.")
    if b.status != "PENDING":
        return {"status": b.status, "payment_id": None}
    if body.method == "card":
        number = re.sub(r"\s", "", body.card_number or "")
        if not (number.isdigit() and 13 <= len(number) <= 19 and payments.luhn_ok(number)):
            raise HTTPException(400, "Invalid card number.")
        if number in payments.DECLINED_CARDS:
            raise HTTPException(402, "Card declined by bank (sandbox test card).")
    elif body.method == "upi":
        upi = (body.upi_id or "").strip().lower()
        if not payments.UPI_RE.match(upi):
            raise HTTPException(400, "Invalid UPI ID.")
        if upi in payments.DECLINED_UPI:
            raise HTTPException(402, "UPI request declined (sandbox test id).")
    elif not body.bank:
        raise HTTPException(400, "Select a bank.")
    if not locks.get_hold(b.hold_id):
        raise HTTPException(410, "Seat hold expired before payment. No money was charged.")
    status = confirm_order(db, body.order_id)
    return {"status": status, "payment_id": f"pay_sbx_{uuid.uuid4().hex[:12]}"}


@app.post("/webhooks/razorpay")
async def razorpay_webhook(request: Request, db: Session = Depends(get_db),
                           x_razorpay_signature: str = Header(default="")):
    raw = await request.body()
    if not payments.verify_signature(raw, x_razorpay_signature):
        raise HTTPException(400, "Bad signature.")
    data = json.loads(raw)
    if data.get("event") == "payment.captured":
        order_id = data["payload"]["payment"]["entity"]["order_id"]
        return {"status": confirm_order(db, order_id)}
    return {"ignored": True}


# ---------- bookings, cancellation ----------
def booking_out(db: Session, b: Booking) -> dict:
    ev = db.get(Event, b.event_id)
    seat_ids = json.loads(b.seat_ids_json)
    labels = {s.id: s.label for s in db.scalars(select(Seat).where(Seat.id.in_(seat_ids)))}
    timeline = [{"kind": t.kind, "note": t.note, "at": policy.aware(t.created_at).isoformat()}
                for t in db.scalars(select(BookingEvent).where(BookingEvent.booking_id == b.id).order_by(BookingEvent.id))]
    return {
        "timeline": timeline,
        "id": b.id, "status": b.status,
        "event": {"id": ev.id, "name": ev.name, "venue": ev.venue, "starts_at": policy.aware(ev.starts_at).isoformat()},
        "seats": [{"id": sid, "label": labels.get(sid, str(sid))} for sid in seat_ids],
        "attendees": json.loads(b.attendees_json), "contact_email": b.contact_email,
        "contact_phone": b.contact_phone, "amount_paise": b.amount_paise, "charge_paise": b.charge_paise,
        "refund_paise": b.refund_paise, "checked_in": bool(b.checked_in),
        "qr_token": b.qr_token if b.status == "CONFIRMED" else None,
        "created_at": policy.aware(b.created_at).isoformat(),
        "cancelled_at": policy.aware(b.cancelled_at).isoformat() if b.cancelled_at else None,
    }


def owned_booking(db: Session, booking_id: str, user: User, lock: bool = False) -> Booking:
    q = select(Booking).where(Booking.id == booking_id)
    b = db.scalars(q.with_for_update() if lock else q).first()
    if not b or b.user_id != str(user.id):
        raise HTTPException(404, "Booking not found.")
    return b


@app.get("/bookings/mine")
def my_bookings(user: User = Depends(require_attendee), db: Session = Depends(get_db)):
    rows = db.scalars(select(Booking).where(Booking.user_id == str(user.id), Booking.status != "PENDING")
                      .order_by(Booking.created_at.desc())).all()
    return [booking_out(db, b) for b in rows]


@app.get("/bookings/{booking_id}")
def get_booking(booking_id: str, user: User = Depends(require_attendee), db: Session = Depends(get_db)):
    return booking_out(db, owned_booking(db, booking_id, user))


@app.get("/bookings/{booking_id}/cancel-quote")
def cancel_quote(booking_id: str, user: User = Depends(require_attendee), db: Session = Depends(get_db)):
    b = owned_booking(db, booking_id, user)
    if b.status != "CONFIRMED":
        return {"allowed": False, "reason": "Only confirmed bookings can be cancelled.", "charge_pct": 0,
                "charge_paise": 0, "refund_paise": 0, "amount_paise": b.amount_paise}
    if b.checked_in:
        return {"allowed": False, "reason": "Ticket already used for entry.", "charge_pct": 0,
                "charge_paise": 0, "refund_paise": 0, "amount_paise": b.amount_paise}
    return policy.quote(b.amount_paise, db.get(Event, b.event_id).starts_at)


@app.post("/bookings/{booking_id}/cancel")
def cancel_booking(booking_id: str, user: User = Depends(require_attendee), db: Session = Depends(get_db)):
    b = owned_booking(db, booking_id, user, lock=True)
    if b.status != "CONFIRMED":
        raise HTTPException(409, "Only confirmed bookings can be cancelled.")
    if b.checked_in:
        raise HTTPException(409, "Ticket already used for entry.")
    q = policy.quote(b.amount_paise, db.get(Event, b.event_id).starts_at)
    if not q["allowed"]:
        raise HTTPException(409, q["reason"])
    db.execute(delete(BookingSeat).where(BookingSeat.booking_id == b.id))  # frees seats
    b.status = "CANCELLED"
    b.charge_paise, b.refund_paise = q["charge_paise"], q["refund_paise"]
    b.cancelled_at = datetime.now(timezone.utc)
    log_event(db, b.id, "CANCELLED", f"{q['charge_pct']}% charge, refund {q['refund_paise'] / 100:.2f} INR")
    db.commit()
    locks.publish(b.event_id)
    return booking_out(db, b)


# ---------- organizer ----------
def own_event(db: Session, event_id: int, org: User) -> Event:
    ev = db.get(Event, event_id)
    if not ev or ev.organizer_id != org.id:
        raise HTTPException(404, "Event not found.")
    return ev


@app.get("/organizer/events")
def organizer_events(org: User = Depends(require_organizer), db: Session = Depends(get_db)):
    out = []
    for ev in db.scalars(select(Event).where(Event.organizer_id == org.id).order_by(Event.starts_at)):
        base = event_out(db, ev)
        bookings = db.scalars(select(Booking).where(Booking.event_id == ev.id)).all()
        revenue = sum(b.amount_paise for b in bookings if b.status == "CONFIRMED") + \
            sum(b.charge_paise for b in bookings if b.status == "CANCELLED")
        checked_in = sum(len(json.loads(b.seat_ids_json)) for b in bookings if b.status == "CONFIRMED" and b.checked_in)
        out.append({**base, "sold": base["booked"], "revenue_paise": revenue, "checked_in": checked_in})
    return out


@app.get("/organizer/events/{event_id}/bookings")
def organizer_bookings(event_id: int, org: User = Depends(require_organizer), db: Session = Depends(get_db)):
    own_event(db, event_id, org)
    rows = db.scalars(select(Booking).where(Booking.event_id == event_id, Booking.status != "PENDING")
                      .order_by(Booking.created_at.desc())).all()
    labels = {s.id: s.label for s in db.scalars(select(Seat).where(Seat.event_id == event_id))}
    return [{"id": b.id, "status": b.status, "contact_email": b.contact_email, "amount_paise": b.amount_paise,
             "checked_in": bool(b.checked_in),
             "attendees": [{"name": a["name"], "seat": labels.get(a["seat_id"], "?")} for a in json.loads(b.attendees_json)]}
            for b in rows]


@app.post("/organizer/checkin")
def check_in(body: CheckinIn, org: User = Depends(require_organizer), db: Session = Depends(get_db)):
    b = db.scalars(select(Booking).where(Booking.qr_token == body.code.strip(), Booking.status == "CONFIRMED")
                   .with_for_update()).first()
    if not b:
        raise HTTPException(404, "Invalid ticket.")
    ev = db.get(Event, b.event_id)
    if ev.organizer_id != org.id:
        raise HTTPException(404, "Invalid ticket.")
    if b.checked_in:
        raise HTTPException(409, "Ticket already used.")
    b.checked_in = 1
    log_event(db, b.id, "CHECKED_IN", "Scanned at gate")
    db.commit()
    labels = {s.id: s.label for s in db.scalars(select(Seat).where(Seat.id.in_(json.loads(b.seat_ids_json))))}
    return {"ok": True, "event": ev.name, "attendees": [{"name": a["name"], "seat": labels.get(a["seat_id"], "?")}
                                                        for a in json.loads(b.attendees_json)]}


# ---------- organizer analytics ----------
@app.get("/organizer/events/{event_id}/analytics")
def analytics(event_id: int, org: User = Depends(require_organizer), db: Session = Depends(get_db)):
    ev = own_event(db, event_id, org)
    bookings = db.scalars(select(Booking).where(Booking.event_id == event_id, Booking.status != "PENDING")).all()
    daily: dict[str, dict] = {}
    for b in bookings:
        if b.status != "CONFIRMED":
            continue
        day = policy.aware(b.created_at).date().isoformat()
        d = daily.setdefault(day, {"date": day, "tickets": 0, "revenue_paise": 0})
        d["tickets"] += len(json.loads(b.seat_ids_json))
        d["revenue_paise"] += b.amount_paise
    info = event_out(db, ev)
    confirmed = [b for b in bookings if b.status == "CONFIRMED"]
    cancelled = [b for b in bookings if b.status == "CANCELLED"]
    kept = sum(b.amount_paise for b in confirmed) + sum(b.charge_paise for b in cancelled)
    return {
        "daily": sorted(daily.values(), key=lambda x: x["date"]),
        "totals": {
            "occupancy_pct": round(100 * info["booked"] / info["total"], 1) if info["total"] else 0,
            "net_revenue_paise": kept,
            "confirmed_bookings": len(confirmed),
            "cancelled_bookings": len(cancelled),
            "cancellation_charges_paise": sum(b.charge_paise for b in cancelled),
            "avg_order_paise": round(sum(b.amount_paise for b in confirmed) / len(confirmed)) if confirmed else 0,
        },
    }


@app.get("/organizer/events/{event_id}/export.csv")
def export_csv(event_id: int, org: User = Depends(require_organizer), db: Session = Depends(get_db)):
    ev = own_event(db, event_id, org)
    labels = {s.id: s.label for s in db.scalars(select(Seat).where(Seat.event_id == event_id))}
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["booking_id", "status", "attendee", "seat", "contact_email", "contact_phone", "booking_amount_inr", "checked_in"])
    for b in db.scalars(select(Booking).where(Booking.event_id == event_id, Booking.status != "PENDING")
                        .order_by(Booking.created_at)):
        for a in json.loads(b.attendees_json):
            name = a["name"]
            if name[:1] in "=+-@":  # block CSV formula injection
                name = "'" + name
            w.writerow([b.id, b.status, name, labels.get(a["seat_id"], "?"), b.contact_email, b.contact_phone,
                        f"{b.amount_paise / 100:.2f}", int(bool(b.checked_in))])
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", ev.name)
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{safe}_attendees.csv"'})


# ---------- live seat updates ----------
@app.websocket("/ws/events/{event_id}")
async def seat_updates(ws: WebSocket, event_id: int):
    """Pushes {"type":"changed"} whenever seats for this event are held, released, booked or cancelled."""
    await ws.accept()
    client = locks.async_client()
    pubsub = client.pubsub()
    await pubsub.subscribe(locks.channel(event_id))

    async def watch_disconnect():
        try:
            while True:
                await ws.receive_text()
        except WebSocketDisconnect:
            return

    watcher = asyncio.create_task(watch_disconnect())
    try:
        await ws.send_json({"type": "hello"})
        while not watcher.done():
            msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
            if msg:
                await ws.send_json({"type": "changed"})
    except Exception:
        pass
    finally:
        watcher.cancel()
        try:
            await pubsub.unsubscribe()
            await pubsub.aclose()
            await client.aclose()
        except Exception:
            pass
