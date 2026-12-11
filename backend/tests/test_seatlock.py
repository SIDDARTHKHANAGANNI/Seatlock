import hashlib
import hmac
import json
import os
import threading
from datetime import datetime, timedelta, timezone

os.environ["DATABASE_URL"] = "sqlite:///./test.db"
os.environ["PBKDF2_ITERATIONS"] = "1000"

import fakeredis
import pytest
from fastapi.testclient import TestClient

from app import locks, main, payments, security
from app.db import Base, SessionLocal, engine
from app.models import User

GOOD_CARD = "4111 1111 1111 1111"
BAD_CARD = "4000 0000 0000 0002"


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    server = fakeredis.FakeServer()
    monkeypatch.setattr(locks, "r", fakeredis.FakeStrictRedis(server=server, decode_responses=True))
    monkeypatch.setattr(locks, "async_client",
                        lambda: fakeredis.FakeAsyncRedis(server=server, decode_responses=True))
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)


@pytest.fixture
def c():
    return TestClient(main.app)


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def signup(c, n="Asha Rao", email="asha@example.com", organizer=False):
    body = {"name": n, "email": email, "phone": "9876543210", "password": "password123"}
    if organizer:
        body["invite_code"] = "SEATLOCK-ORG"
        r = c.post("/auth/organizer/register", json=body)
    else:
        r = c.post("/auth/register", json=body)
    assert r.status_code == 200, r.text
    return r.json()["token"]


def make_event(c, org_token, days=10.0, rows=2, cols=5):
    starts = (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()
    r = c.post("/events", json={"name": "Gig", "venue": "Hall", "starts_at": starts, "rows": rows,
                                "cols": cols, "price_paise": 50000}, headers=auth(org_token))
    assert r.status_code == 200, r.text
    return r.json()["id"]


def book(c, user_token, event_id, seat_ids, pay=True):
    h = c.post("/holds", json={"event_id": event_id, "seat_ids": seat_ids}, headers=auth(user_token))
    assert h.status_code == 200, h.text
    hold = h.json()
    co = c.post("/checkout", json={
        "hold_id": hold["hold_id"], "contact_email": "asha@example.com", "contact_phone": "9876543210",
        "attendees": [{"seat_id": s, "name": f"Guest {s}"} for s in seat_ids]}, headers=auth(user_token))
    assert co.status_code == 200, co.text
    co = co.json()
    if pay:
        r = c.post("/payments/sandbox", json={"order_id": co["order_id"], "method": "card",
                                              "card_number": GOOD_CARD}, headers=auth(user_token))
        assert r.status_code == 200 and r.json()["status"] == "CONFIRMED", r.text
    return co


def test_auth_and_role_separation(c):
    signup(c)
    assert c.post("/auth/login", json={"email": "asha@example.com", "password": "password123"}).status_code == 200
    assert c.post("/auth/login", json={"email": "asha@example.com", "password": "wrongpass1"}).status_code == 401
    # attendee cannot use organizer portal
    assert c.post("/auth/organizer/login", json={"email": "asha@example.com", "password": "password123"}).status_code == 403
    # organizer signup needs invite code
    bad = c.post("/auth/organizer/register", json={"name": "Org", "email": "o@x.com", "phone": "9876543210",
                                                   "password": "password123", "invite_code": "nope"})
    assert bad.status_code == 403
    org = signup(c, "Org One", "org1@example.com", organizer=True)
    assert c.post("/auth/login", json={"email": "org1@example.com", "password": "password123"}).status_code == 403
    assert c.get("/auth/me", headers=auth(org)).json()["role"] == "ORGANIZER"
    assert c.post("/auth/register", json={"name": "Dup", "email": "ASHA@example.com", "phone": "9876543210",
                                          "password": "password123"}).status_code == 409


def test_event_creation_is_organizer_only(c):
    user = signup(c)
    org = signup(c, "Org One", "org1@example.com", organizer=True)
    body = {"name": "Gig", "starts_at": (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()}
    assert c.post("/events", json=body).status_code == 401
    assert c.post("/events", json=body, headers=auth(user)).status_code == 403
    assert c.post("/events", json=body, headers=auth(org)).status_code == 200
    past = {"name": "Old", "starts_at": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()}
    assert c.post("/events", json=past, headers=auth(org)).status_code == 422
    # organizer cannot book
    eid = c.get("/events").json()[0]["id"]
    assert c.post("/holds", json={"event_id": eid, "seat_ids": [1]}, headers=auth(org)).status_code == 403


def test_concurrent_holds_single_winner(c):
    org = signup(c, "Org One", "org1@example.com", organizer=True)
    eid = make_event(c, org)
    tokens = []
    with SessionLocal() as db:
        for i in range(50):
            u = User(name=f"U{i}", email=f"u{i}@x.com", phone="9876543210", password_hash="x", role="USER")
            db.add(u)
            db.flush()
            tokens.append(security.make_token(u.id, "USER"))
        db.commit()
    results = []

    def go(tok):
        r = c.post("/holds", json={"event_id": eid, "seat_ids": [1]}, headers=auth(tok))
        results.append(r.status_code)

    ts = [threading.Thread(target=go, args=(t,)) for t in tokens]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert results.count(200) == 1
    assert results.count(409) == 49


def test_multi_seat_hold_is_all_or_nothing(c):
    org = signup(c, "Org One", "org1@example.com", organizer=True)
    eid = make_event(c, org)
    a, b = signup(c, "A User", "a@x.com"), signup(c, "B User", "b@x.com")
    assert c.post("/holds", json={"event_id": eid, "seat_ids": [1]}, headers=auth(a)).status_code == 200
    assert c.post("/holds", json={"event_id": eid, "seat_ids": [2, 1, 3]}, headers=auth(b)).status_code == 409
    seats = {s["id"]: s["status"] for s in c.get(f"/events/{eid}/seats").json()}
    assert seats[2] == "AVAILABLE" and seats[3] == "AVAILABLE"


def test_checkout_requires_attendee_details(c):
    org = signup(c, "Org One", "org1@example.com", organizer=True)
    eid = make_event(c, org)
    u = signup(c)
    hold = c.post("/holds", json={"event_id": eid, "seat_ids": [1, 2]}, headers=auth(u)).json()
    base = {"hold_id": hold["hold_id"], "contact_email": "asha@example.com", "contact_phone": "9876543210"}
    # missing a name for seat 2
    r = c.post("/checkout", json={**base, "attendees": [{"seat_id": 1, "name": "Asha"}]}, headers=auth(u))
    assert r.status_code == 400
    # empty name rejected by validation
    r = c.post("/checkout", json={**base, "attendees": [{"seat_id": 1, "name": ""}, {"seat_id": 2, "name": "B"}]}, headers=auth(u))
    assert r.status_code == 422
    # bad phone
    r = c.post("/checkout", json={**base, "contact_phone": "123", "attendees": [
        {"seat_id": 1, "name": "Asha"}, {"seat_id": 2, "name": "Ravi"}]}, headers=auth(u))
    assert r.status_code == 422
    r = c.post("/checkout", json={**base, "attendees": [
        {"seat_id": 1, "name": "Asha"}, {"seat_id": 2, "name": "Ravi"}]}, headers=auth(u))
    assert r.status_code == 200


def test_sandbox_payment_decline_then_success(c):
    org = signup(c, "Org One", "org1@example.com", organizer=True)
    eid = make_event(c, org)
    u = signup(c)
    co = book(c, u, eid, [1], pay=False)
    pay = lambda **kw: c.post("/payments/sandbox", json={"order_id": co["order_id"], **kw}, headers=auth(u))
    assert pay(method="card", card_number=BAD_CARD).status_code == 402
    assert pay(method="card", card_number="1234 5678 9012 3456").status_code == 400  # fails Luhn
    assert pay(method="upi", upi_id="fail@upi").status_code == 402
    assert c.get("/bookings/mine", headers=auth(u)).json() == []  # still pending, hidden
    assert pay(method="upi", upi_id="asha@okbank").status_code == 200
    mine = c.get("/bookings/mine", headers=auth(u)).json()
    assert len(mine) == 1 and mine[0]["status"] == "CONFIRMED" and mine[0]["qr_token"]
    assert mine[0]["attendees"][0]["name"] == "Guest 1"
    # another user cannot pay or read someone else's order
    other = signup(c, "Other", "other@x.com")
    r = c.post("/payments/sandbox", json={"order_id": co["order_id"], "method": "card", "card_number": GOOD_CARD}, headers=auth(other))
    assert r.status_code == 404
    assert c.get(f"/bookings/{mine[0]['id']}", headers=auth(other)).status_code == 404


def test_ttl_expiry_blocks_payment_and_releases(c):
    org = signup(c, "Org One", "org1@example.com", organizer=True)
    eid = make_event(c, org)
    u = signup(c)
    co = book(c, u, eid, [1], pay=False)
    for k in locks.r.keys("hold:*"):
        locks.r.delete(k)  # simulate TTL expiry
    r = c.post("/payments/sandbox", json={"order_id": co["order_id"], "method": "card", "card_number": GOOD_CARD}, headers=auth(u))
    assert r.status_code == 410
    v = signup(c, "Vee", "v@x.com")
    assert c.post("/holds", json={"event_id": eid, "seat_ids": [1]}, headers=auth(v)).status_code == 200


@pytest.mark.parametrize("days,pct", [(10, 10), (5, 25), (2, 50)])
def test_cancellation_charge_by_days(c, days, pct):
    org = signup(c, "Org One", "org1@example.com", organizer=True)
    eid = make_event(c, org, days=days + 0.1)
    u = signup(c)
    co = book(c, u, eid, [1, 2])
    amount = 100000
    q = c.get(f"/bookings/{co['booking_id']}/cancel-quote", headers=auth(u)).json()
    assert q["allowed"] and q["charge_pct"] == pct
    assert q["charge_paise"] == amount * pct // 100 and q["refund_paise"] == amount - q["charge_paise"]
    r = c.post(f"/bookings/{co['booking_id']}/cancel", json={}, headers=auth(u))
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED"
    assert r.json()["refund_paise"] == q["refund_paise"]
    seats = {s["id"]: s["status"] for s in c.get(f"/events/{eid}/seats").json()}
    assert seats[1] == seats[2] == "AVAILABLE"  # seats freed
    assert c.post(f"/bookings/{co['booking_id']}/cancel", json={}, headers=auth(u)).status_code == 409
    stats = c.get("/organizer/events", headers=auth(org)).json()[0]
    assert stats["revenue_paise"] == q["charge_paise"]  # organizer keeps only the charge


def test_cancellation_closed_within_24h(c):
    org = signup(c, "Org One", "org1@example.com", organizer=True)
    eid = make_event(c, org, days=0.5)
    u = signup(c)
    co = book(c, u, eid, [1])
    q = c.get(f"/bookings/{co['booking_id']}/cancel-quote", headers=auth(u)).json()
    assert q["allowed"] is False and q["refund_paise"] == 0
    assert c.post(f"/bookings/{co['booking_id']}/cancel", json={}, headers=auth(u)).status_code == 409


def test_checkin_only_by_owning_organizer(c):
    org = signup(c, "Org One", "org1@example.com", organizer=True)
    org2 = signup(c, "Org Two", "org2@example.com", organizer=True)
    u = signup(c)
    eid = make_event(c, org)
    co = book(c, u, eid, [1])
    code = c.get("/bookings/mine", headers=auth(u)).json()[0]["qr_token"]
    assert c.post("/organizer/checkin", json={"code": code}, headers=auth(u)).status_code == 403
    assert c.post("/organizer/checkin", json={"code": code}, headers=auth(org2)).status_code == 404
    r = c.post("/organizer/checkin", json={"code": code}, headers=auth(org))
    assert r.status_code == 200 and r.json()["attendees"][0]["name"] == "Guest 1"
    assert c.post("/organizer/checkin", json={"code": code}, headers=auth(org)).status_code == 409
    # used ticket cannot be cancelled
    assert c.post(f"/bookings/{co['booking_id']}/cancel", json={}, headers=auth(u)).status_code == 409
    rows = c.get(f"/organizer/events/{eid}/bookings", headers=auth(org)).json()
    assert rows[0]["checked_in"] is True
    assert c.get(f"/organizer/events/{eid}/bookings", headers=auth(org2)).status_code == 404


def test_webhook_replay_and_bad_signature(c):
    org = signup(c, "Org One", "org1@example.com", organizer=True)
    eid = make_event(c, org)
    u = signup(c)
    co = book(c, u, eid, [1], pay=False)
    body = json.dumps({"event": "payment.captured",
                       "payload": {"payment": {"entity": {"order_id": co["order_id"]}}}}).encode()
    sig = hmac.new(payments.WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()
    for _ in range(2):
        r = c.post("/webhooks/razorpay", content=body, headers={"X-Razorpay-Signature": sig})
        assert r.json()["status"] == "CONFIRMED"
    assert c.post("/webhooks/razorpay", content=b"{}", headers={"X-Razorpay-Signature": "nope"}).status_code == 400


def test_rate_limit_blocks_login_bruteforce(c):
    signup(c)
    codes = [c.post("/auth/login", json={"email": "asha@example.com", "password": "badpassword"}).status_code
             for _ in range(12)]
    assert codes[:10] == [401] * 10
    assert codes[10] == 429
    r = c.post("/auth/login", json={"email": "asha@example.com", "password": "password123"})
    assert r.status_code == 429 and "Retry-After" in r.headers


def test_idempotent_checkout_returns_same_order(c):
    org = signup(c, "Org One", "org1@example.com", organizer=True)
    eid = make_event(c, org)
    u = signup(c)
    hold = c.post("/holds", json={"event_id": eid, "seat_ids": [1]}, headers=auth(u)).json()
    body = {"hold_id": hold["hold_id"], "contact_email": "asha@example.com", "contact_phone": "9876543210",
            "attendees": [{"seat_id": 1, "name": "Asha Rao"}]}
    h = {**auth(u), "Idempotency-Key": "key-123"}
    a = c.post("/checkout", json=body, headers=h).json()
    b = c.post("/checkout", json=body, headers=h).json()
    assert a["order_id"] == b["order_id"] and a["booking_id"] == b["booking_id"]
    other = c.post("/checkout", json=body, headers={**auth(u), "Idempotency-Key": "key-456"}).json()
    assert other["booking_id"] != a["booking_id"]


def test_booking_timeline_records_lifecycle(c):
    org = signup(c, "Org One", "org1@example.com", organizer=True)
    eid = make_event(c, org, days=10.1)
    u = signup(c)
    co = book(c, u, eid, [1])
    kinds = [t["kind"] for t in c.get(f"/bookings/{co['booking_id']}", headers=auth(u)).json()["timeline"]]
    assert kinds == ["ORDER_CREATED", "PAYMENT_CAPTURED", "CONFIRMED"]
    c.post(f"/bookings/{co['booking_id']}/cancel", json={}, headers=auth(u))
    t = c.get(f"/bookings/{co['booking_id']}", headers=auth(u)).json()["timeline"]
    assert t[-1]["kind"] == "CANCELLED" and "10% charge" in t[-1]["note"]


def test_organizer_analytics_and_csv_export(c):
    org = signup(c, "Org One", "org1@example.com", organizer=True)
    org2 = signup(c, "Org Two", "org2@example.com", organizer=True)
    eid = make_event(c, org, rows=2, cols=5)
    u = signup(c)
    book(c, u, eid, [1, 2])
    a = c.get(f"/organizer/events/{eid}/analytics", headers=auth(org)).json()
    assert a["totals"]["occupancy_pct"] == 20.0 and a["totals"]["net_revenue_paise"] == 100000
    assert a["daily"][0]["tickets"] == 2 and a["totals"]["avg_order_paise"] == 100000
    csv_text = c.get(f"/organizer/events/{eid}/export.csv", headers=auth(org))
    assert csv_text.headers["content-type"].startswith("text/csv")
    lines = csv_text.text.strip().splitlines()
    assert len(lines) == 3 and "Guest 1" in lines[1]
    assert c.get(f"/organizer/events/{eid}/analytics", headers=auth(org2)).status_code == 404
    assert c.get(f"/organizer/events/{eid}/export.csv", headers=auth(u)).status_code == 403


def test_request_id_header(c):
    r = c.get("/health", headers={"X-Request-ID": "abc123"})
    assert r.headers["x-request-id"] == "abc123"
    assert c.get("/health").headers["x-request-id"]


def test_websocket_pushes_seat_changes(c):
    org = signup(c, "Org One", "org1@example.com", organizer=True)
    eid = make_event(c, org)
    u = signup(c)
    with c.websocket_connect(f"/ws/events/{eid}") as ws:
        assert ws.receive_json()["type"] == "hello"
        r = c.post("/holds", json={"event_id": eid, "seat_ids": [1]}, headers=auth(u))
        assert r.status_code == 200
        assert ws.receive_json()["type"] == "changed"
