import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, Checkout, errMsg, EventItem, fmtDate, Hold, PolicyRow, rupees, Seat, wsUrl } from "../api";
import { useAuth } from "../auth";
import Gateway from "../components/Gateway";
import SeatMap from "../components/SeatMap";
import { navigate } from "../router";

type Step = "seats" | "details" | "payment";

export default function EventPage({ id }: { id: number }) {
  const { user } = useAuth();
  const canBook = user?.role === "USER";
  const [event, setEvent] = useState<EventItem | null>(null);
  const [seats, setSeats] = useState<Seat[]>([]);
  const [policy, setPolicy] = useState<PolicyRow[]>([]);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [hold, setHold] = useState<Hold | null>(null);
  const [expiresAt, setExpiresAt] = useState(0);
  const [now, setNow] = useState(Date.now());
  const [step, setStep] = useState<Step>("seats");
  const [email, setEmail] = useState(user?.email ?? "");
  const [phone, setPhone] = useState(user?.phone ?? "");
  const [names, setNames] = useState<Record<number, string>>({});
  const [order, setOrder] = useState<Checkout | null>(null);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [live, setLive] = useState(false);
  const idemRef = useRef("");
  const holdRef = useRef<Hold | null>(null);
  const paidRef = useRef(false);
  holdRef.current = hold;

  const refresh = useCallback(() => { api.seats(id).then(setSeats).catch((e) => setMsg(errMsg(e))); }, [id]);

  useEffect(() => {
    api.event(id).then(setEvent).catch((e) => setMsg(errMsg(e)));
    api.policy().then(setPolicy).catch(() => {});
    refresh();
    const t = setInterval(refresh, 6000); // fallback: covers hold expiry and dropped sockets
    return () => clearInterval(t);
  }, [id, refresh]);

  // live seat updates over WebSocket, auto reconnect
  useEffect(() => {
    let ws: WebSocket | null = null;
    let retry: ReturnType<typeof setTimeout>;
    let debounce: ReturnType<typeof setTimeout>;
    let closed = false;
    const connect = () => {
      ws = new WebSocket(wsUrl(`/ws/events/${id}`));
      ws.onopen = () => setLive(true);
      ws.onmessage = (m) => {
        if (JSON.parse(m.data).type === "changed") { clearTimeout(debounce); debounce = setTimeout(refresh, 120); }
      };
      ws.onclose = () => { setLive(false); if (!closed) retry = setTimeout(connect, 2000); };
    };
    connect();
    return () => { closed = true; clearTimeout(retry); clearTimeout(debounce); ws?.close(); };
  }, [id, refresh]);

  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 500); return () => clearInterval(t); }, []);

  // release hold when leaving the page without paying
  useEffect(() => () => {
    if (holdRef.current && !paidRef.current) api.release(holdRef.current.hold_id).catch(() => {});
  }, []);

  const secondsLeft = hold ? Math.max(0, Math.ceil((expiresAt - now) / 1000)) : 0;
  useEffect(() => {
    if (hold && secondsLeft === 0) {
      setHold(null); setSelected(new Set()); setOrder(null); setStep("seats");
      setMsg("Your seat hold expired and the seats were released. Select seats again.");
      refresh();
    }
  }, [hold, secondsLeft, refresh]);

  const seatById = useMemo(() => new Map(seats.map((s) => [s.id, s])), [seats]);
  const chosenIds = hold ? hold.seat_ids : [...selected];
  const chosen = chosenIds.map((i) => seatById.get(i)).filter((s): s is Seat => !!s);
  const total = chosen.reduce((a, s) => a + s.price_paise, 0);
  const labels = chosen.map((s) => s.label).join(", ");

  function toggle(sid: number) {
    if (hold) return;
    setMsg("");
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(sid)) next.delete(sid);
      else if (next.size >= 6) setMsg("You can book up to 6 seats at a time.");
      else next.add(sid);
      return next;
    });
  }

  async function continueToDetails() {
    setBusy(true); setMsg("");
    try {
      const h = await api.hold(id, [...selected]);
      setHold(h);
      setExpiresAt(Date.now() + h.ttl_seconds * 1000);
      idemRef.current = crypto.randomUUID();
      setNames(Object.fromEntries(h.seat_ids.map((sid, i) => [sid, i === 0 && user ? user.name : ""])));
      setStep("details");
    } catch (e) { setMsg(errMsg(e)); setSelected(new Set()); }
    finally { setBusy(false); refresh(); }
  }

  async function changeSeats() {
    if (hold) await api.release(hold.hold_id).catch(() => {});
    setHold(null); setOrder(null); setSelected(new Set()); setStep("seats"); refresh();
  }

  async function toPayment() {
    if (!hold) return;
    setMsg("");
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.trim())) return setMsg("Enter a valid email address.");
    if (!/^\d{10}$/.test(phone.replace(/\D/g, "").replace(/^91(?=\d{10}$)/, ""))) return setMsg("Enter a 10 digit mobile number.");
    if (hold.seat_ids.some((sid) => (names[sid] ?? "").trim().length < 2)) return setMsg("Enter the attendee name for every seat.");
    setBusy(true);
    try {
      setOrder(await api.checkout({
        hold_id: hold.hold_id, contact_email: email.trim(), contact_phone: phone,
        attendees: hold.seat_ids.map((sid) => ({ seat_id: sid, name: names[sid].trim() })),
      }, idemRef.current));
      setStep("payment");
    } catch (e) { setMsg(errMsg(e)); }
    finally { setBusy(false); }
  }

  if (!event) return <p className="muted">{msg || "Loading event"}</p>;

  const mm = String(Math.floor(secondsLeft / 60)).padStart(2, "0");
  const ss = String(secondsLeft % 60).padStart(2, "0");
  const stepIdx = { seats: 0, details: 1, payment: 2 }[step];

  return (
    <div>
      <a className="back" href="#/">← All events</a>
      <h1>{event.name}</h1>
      <p className="muted">{fmtDate(event.starts_at)} · {event.venue || "Venue to be announced"}
        <span className={"live" + (live ? " on" : "")}>{live ? "Live seat updates" : "Reconnecting"}</span></p>

      <ol className="steps">
        {["Select seats", "Attendee details", "Payment"].map((s, i) => (
          <li key={s} className={i === stepIdx ? "on" : i < stepIdx ? "done" : ""}><span>{i + 1}</span>{s}</li>
        ))}
      </ol>

      {!user && <div className="notice">Sign in to book. <a href={`#/login?next=${encodeURIComponent(`/events/${id}`)}`}>Sign in</a> or <a href={`#/register?next=${encodeURIComponent(`/events/${id}`)}`}>create an account</a>.</div>}
      {user && !canBook && <div className="notice">You are signed in as an organizer. Use an attendee account to book tickets.</div>}

      {step === "seats" && (
        <>
          <SeatMap seats={seats} selected={selected} mine={new Set()} disabled={!canBook || busy} onToggle={toggle} />
          <div className="bar">
            <div>
              <strong>{selected.size} seat{selected.size === 1 ? "" : "s"}</strong>{selected.size > 0 && <span> · {labels}</span>}
              <div className="total">{rupees(total)}</div>
            </div>
            <button className="primary" disabled={!canBook || selected.size === 0 || busy} onClick={continueToDetails}>Continue</button>
          </div>
        </>
      )}

      {step !== "seats" && hold && (
        <div className="holdbar">
          <span>Seats {labels} held for you</span>
          <span className="timer">{mm}:{ss}</span>
        </div>
      )}

      {step === "details" && hold && (
        <div className="panel">
          <h3>Attendee details</h3>
          <p className="muted">One name per ticket. Entry is checked against these names. Booking confirmation goes to the contact below.</p>
          <div className="form">
            {hold.seat_ids.map((sid) => (
              <label key={sid}>Seat {seatById.get(sid)?.label}: attendee full name
                <input value={names[sid] ?? ""} onChange={(e) => setNames({ ...names, [sid]: e.target.value })} />
              </label>
            ))}
            <div className="two">
              <label>Contact email<input type="email" value={email} onChange={(e) => setEmail(e.target.value)} /></label>
              <label>Contact mobile<input inputMode="numeric" value={phone} onChange={(e) => setPhone(e.target.value)} /></label>
            </div>
          </div>
          <div className="bar flat">
            <div><div className="muted">Total payable</div><div className="total">{rupees(total)}</div></div>
            <div className="actions">
              <button onClick={changeSeats} disabled={busy}>Change seats</button>
              <button className="primary" onClick={toPayment} disabled={busy}>Proceed to payment</button>
            </div>
          </div>
        </div>
      )}

      {step === "payment" && order && (
        <Gateway order={order} secondsLeft={secondsLeft} summary={`${event.name}, seats ${labels}`}
          onBack={() => setStep("details")} onPaid={() => { paidRef.current = true; navigate("/tickets?paid=1"); }} />
      )}

      {msg && <p className="error">{msg}</p>}

      <div className="panel">
        <h3>Cancellation policy</h3>
        <table className="table">
          <thead><tr><th>When you cancel</th><th>Cancellation charge</th></tr></thead>
          <tbody>
            {policy.map((p) => (
              <tr key={p.label}><td>{p.label}</td><td>{p.charge_pct === null ? "Not cancellable" : `${p.charge_pct}% of ticket price`}</td></tr>
            ))}
          </tbody>
        </table>
        <p className="muted small">Refund goes back to the original payment method in 5 to 7 working days.</p>
      </div>
    </div>
  );
}
