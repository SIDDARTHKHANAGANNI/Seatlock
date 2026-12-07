# SeatLock

Event ticketing with concurrency-safe seat holds.

**Stack:** FastAPI, PostgreSQL, Redis, Razorpay, Docker, GitHub Actions. React/TS frontend in `frontend/` (in progress).

## Design
- **Hold:** Redis Lua script, atomic all-or-nothing multi-seat acquire, TTL auto-release (default 300s). No cron cleanup.
- **Why Redis, not DB row locks:** TTL expiry free, no long-held DB transactions, sub-ms contention checks.
- **Final guard:** Postgres `UNIQUE(event_id, seat_id)` on `booking_seats`. If hold expired mid-payment and another user won the seat, confirm hits IntegrityError, booking marked `NEEDS_REFUND`.
- **Payments:** Razorpay order, HMAC-SHA256 webhook verification, idempotent confirm (webhook replay safe).
- **Check-in:** unique QR token per booking, single use.

## Run
```
docker compose up --build
curl -X POST localhost:8000/events -H 'Content-Type: application/json' -d '{"name":"Gig","rows":5,"cols":10}'
```
Docs: http://localhost:8000/docs. Dev payment simulate: `POST /dev/pay/{order_id}`.

## Test
```
cd backend && pip install -r requirements.txt && pytest -q
```
Covers: 50 concurrent threads one seat (1 winner), all-or-nothing multi-seat, TTL expiry, full pay flow, webhook replay, bad signature, QR check-in.

## Load test
`k6 run scripts/k6_hold.js` — results: _add p95 and RPS here_.

## API
`POST /events` · `GET /events/{id}/seats` · `POST /holds` · `DELETE /holds/{id}` · `POST /checkout` · `POST /webhooks/razorpay` · `GET /bookings/{id}` · `GET /organizer/events/{id}/stats` · `POST /checkin/{qr}`
