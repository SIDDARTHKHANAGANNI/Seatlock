// k6 run -e EVENT_ID=1 -e TOKEN=<attendee jwt from POST /auth/login> scripts/k6_hold.js
// Contention test: all VUs fight for the same 10 seats. Expect 409s, never double hold.
import http from 'k6/http';
import { check } from 'k6';
export const options = { vus: 200, duration: '30s', thresholds: { http_req_duration: ['p(95)<200'] } };
export default function () {
  const seat = 1 + Math.floor(Math.random() * 10);
  const r = http.post('http://localhost:8000/holds',
    JSON.stringify({ event_id: Number(__ENV.EVENT_ID || 1), seat_ids: [seat] }),
    { headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${__ENV.TOKEN}` } });
  check(r, { 'ok or conflict': (x) => x.status === 200 || x.status === 409 });
}
