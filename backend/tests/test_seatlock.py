import json
import os
import threading
import fakeredis
import pytest

os.environ["DATABASE_URL"] = "sqlite:///./test.db"
from fastapi.testclient import TestClient
from app import locks, main, payments
from app.db import Base, engine


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    monkeypatch.setattr(locks, "r", fakeredis.FakeStrictRedis(decode_responses=True))
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield


@pytest.fixture
def client():
    return TestClient(main.app)


def make_event(c):
    return c.post("/events", json={"name": "Gig", "rows": 2, "cols": 5}).json()["id"]


def H(u):
    return {"X-User-Id": u}


def test_concurrent_holds_single_winner(client):
    eid = make_event(client)
    results = []

    def go(i):
        r = client.post("/holds", json={"event_id": eid, "seat_ids": [1]}, headers=H(f"u{i}"))
        results.append(r.status_code)

    ts = [threading.Thread(target=go, args=(i,)) for i in range(50)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert results.count(200) == 1
    assert results.count(409) == 49


def test_multi_seat_hold_is_all_or_nothing(client):
    eid = make_event(client)
    assert client.post("/holds", json={"event_id": eid, "seat_ids": [1]}, headers=H("a")).status_code == 200
    r = client.post("/holds", json={"event_id": eid, "seat_ids": [2, 1, 3]}, headers=H("b"))
    assert r.status_code == 409
    seats = {s["id"]: s["status"] for s in client.get(f"/events/{eid}/seats").json()}
    assert seats[2] == "AVAILABLE" and seats[3] == "AVAILABLE"


def test_ttl_expiry_releases(client, monkeypatch):
    eid = make_event(client)
    h = client.post("/holds", json={"event_id": eid, "seat_ids": [1]}, headers=H("a")).json()
    for k in locks.r.keys("hold:*"):
        locks.r.delete(k)  # simulate TTL expiry
    assert client.post("/checkout", json={"hold_id": h["hold_id"]}, headers=H("a")).status_code == 410
    assert client.post("/holds", json={"event_id": eid, "seat_ids": [1]}, headers=H("b")).status_code == 200


def test_full_flow_and_idempotent_webhook(client):
    eid = make_event(client)
    h = client.post("/holds", json={"event_id": eid, "seat_ids": [1, 2]}, headers=H("a")).json()
    co = client.post("/checkout", json={"hold_id": h["hold_id"]}, headers=H("a")).json()
    body = json.dumps({"event": "payment.captured",
                       "payload": {"payment": {"entity": {"order_id": co["order_id"]}}}}).encode()
    import hmac, hashlib
    sig = hmac.new(payments.WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()
    for _ in range(2):  # replay
        r = client.post("/webhooks/razorpay", content=body, headers={"X-Razorpay-Signature": sig})
        assert r.json()["status"] == "CONFIRMED"
    seats = {s["id"]: s["status"] for s in client.get(f"/events/{eid}/seats").json()}
    assert seats[1] == seats[2] == "BOOKED"
    assert client.post("/holds", json={"event_id": eid, "seat_ids": [1]}, headers=H("z")).status_code == 409
    qr = client.get(f"/bookings/{co['booking_id']}", headers=H("a")).json()["qr_token"]
    assert client.post(f"/checkin/{qr}").status_code == 200
    assert client.post(f"/checkin/{qr}").status_code == 409


def test_bad_webhook_signature(client):
    r = client.post("/webhooks/razorpay", content=b"{}", headers={"X-Razorpay-Signature": "nope"})
    assert r.status_code == 400
