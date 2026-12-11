# SeatLock

Event ticketing with concurrency-safe seat holds, attendee accounts, organizer portal, sandbox payments and date-based cancellation refunds.

**Stack:** FastAPI, PostgreSQL, Redis, JWT auth, Razorpay (with sandbox gateway), React, TypeScript, Vite, Docker, GitHub Actions.

## Features
- **Accounts:** attendee sign up / sign in. Separate organizer portal with invite code. Role enforced on every endpoint. PBKDF2 password hashing, JWT sessions.
- **Booking:** live seat map, 5 minute Redis hold, attendee name per ticket, contact details, sandbox payment page (card, UPI, net banking), QR ticket.
- **My Tickets:** upcoming, past, cancelled. Cancel with refund preview.
- **Cancellation charge by days before event:** 7+ days 10%, 3 to 7 days 25%, 1 to 3 days 50%, under 24h not cancellable. Seats return to sale immediately.
- **Organizer:** create events, sales and revenue, attendee list, gate check-in (own events only).

## Architecture
```mermaid
flowchart LR
  UI[React + TypeScript] -- REST + JWT --> API[FastAPI]
  UI <-- WebSocket live seat updates --> API
  API -- Lua atomic holds, pub/sub, rate limits, idempotency keys --> R[(Redis)]
  API -- unique seat constraint, audit trail --> P[(PostgreSQL)]
  API -- orders + HMAC webhooks --> G[Razorpay / sandbox gateway]
```

## Production-style features
- **Live seat map:** WebSocket fed by Redis pub/sub. Every hold, release, booking and cancellation pushes an update. Polling fallback and auto reconnect.
- **Rate limiting:** Redis fixed window. Login 10/min per IP, holds 30/min per user, checkout 20/min per user. Returns 429 with Retry-After.
- **Idempotent checkout:** `Idempotency-Key` header. Retries and double clicks return the same order.
- **Booking timeline:** append-only audit trail per booking (order created, payment, confirmed, cancelled, checked in), shown on each ticket.
- **Organizer analytics:** occupancy, net revenue, cancellations, average order, daily sales chart, attendee CSV export (formula-injection safe).
- **Observability:** JSON access logs with request id (`X-Request-ID`) on every response.

## Design
- **Hold:** Redis Lua script, atomic all-or-nothing multi-seat acquire, TTL auto-release.
- **Final guard:** Postgres `UNIQUE(event_id, seat_id)` on `booking_seats`. Late payment after hold expiry and seat lost => booking `NEEDS_REFUND`.
- **Payments:** HMAC-verified Razorpay webhook, idempotent confirm with row lock. Sandbox gateway validates and discards card data, never stores it.
- **Refund math:** `app/policy.py`, single source of truth for API and UI.

## Run
```
docker compose up --build
cd frontend && npm install && npm run dev
```
App http://localhost:5173 · API docs http://localhost:8000/docs

Demo accounts (seeded): attendee `demo@seatlock.dev` / `demo12345`, organizer `org@seatlock.dev` / `organizer123`. New organizer invite code: `SEATLOCK-ORG`.
Sandbox cards: `4111 1111 1111 1111` succeeds, `4000 0000 0000 0002` declined. UPI `fail@upi` declined.

Schema changed since v1: run `docker compose down -v` once to reset the database.

## Test
```
cd backend && pip install -r requirements.txt && pytest -q
```
19 tests: role separation, rate limiting, idempotent checkout, websocket push, booking timeline, analytics and CSV, 50 concurrent holds one winner, all-or-nothing holds, attendee validation, payment decline then success, hold expiry, cancellation tiers (10/25/50%) and seat release, 24h cutoff, check-in ownership, webhook replay.

## Load test
`k6 run scripts/k6_hold.js` (needs a token now: set `TOKEN` env). Results: _add p95 and RPS here_.
