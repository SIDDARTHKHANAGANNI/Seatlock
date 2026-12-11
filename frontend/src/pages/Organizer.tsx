import { FormEvent, useCallback, useEffect, useState } from "react";
import { Analytics, api, downloadCsv, errMsg, fmtDate, OrgBooking, OrgEvent, rupees } from "../api";
import BarChart from "../components/BarChart";

type Tab = "events" | "create" | "checkin";

export default function Organizer() {
  const [tab, setTab] = useState<Tab>("events");
  const [events, setEvents] = useState<OrgEvent[]>([]);
  const [sel, setSel] = useState<number | null>(null);
  const [bookings, setBookings] = useState<OrgBooking[]>([]);
  const [err, setErr] = useState("");
  const [stats, setStats] = useState<Analytics | null>(null);

  const load = useCallback(() => {
    api.orgEvents().then((e) => { setEvents(e); setSel((s) => s ?? e[0]?.id ?? null); }).catch((x) => setErr(errMsg(x)));
  }, []);
  useEffect(() => { load(); const t = setInterval(load, 4000); return () => clearInterval(t); }, [load]);
  useEffect(() => {
    if (sel === null) return;
    api.orgBookings(sel).then(setBookings).catch(() => setBookings([]));
    api.analytics(sel).then(setStats).catch(() => setStats(null));
  }, [sel, events]);

  const ev = events.find((e) => e.id === sel);

  return (
    <div>
      <h1>Organizer dashboard</h1>
      <div className="tabs">
        {([["events", "My events"], ["create", "Create event"], ["checkin", "Gate check-in"]] as [Tab, string][]).map(([t, l]) => (
          <button key={t} className={tab === t ? "tab active" : "tab"} onClick={() => setTab(t)}>{l}</button>
        ))}
      </div>
      {err && <p className="error">{err}</p>}

      {tab === "events" && (
        events.length === 0 ? <p className="muted pad">No events yet. Create your first event.</p> : (
          <>
            <table className="table">
              <thead><tr><th>Event</th><th>Date</th><th>Sold</th><th>Revenue</th><th>Checked in</th></tr></thead>
              <tbody>
                {events.map((e) => (
                  <tr key={e.id} className={"clickable" + (e.id === sel ? " sel" : "")} onClick={() => setSel(e.id)}>
                    <td>{e.name}</td><td>{fmtDate(e.starts_at)}</td><td>{e.sold} / {e.total}</td><td>{rupees(e.revenue_paise)}</td><td>{e.checked_in}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {ev && stats && (
              <div className="panel">
                <div className="t-top"><h3>Sales analytics: {ev.name}</h3>
                  <button onClick={() => downloadCsv(ev.id, `${ev.name.replace(/\W+/g, "_")}_attendees.csv`).catch((x) => setErr(errMsg(x)))}>Export attendees CSV</button>
                </div>
                <div className="tiles">
                  <div><b>{stats.totals.occupancy_pct}%</b><span>Occupancy</span></div>
                  <div><b>{rupees(stats.totals.net_revenue_paise)}</b><span>Net revenue</span></div>
                  <div><b>{stats.totals.confirmed_bookings}</b><span>Confirmed bookings</span></div>
                  <div><b>{stats.totals.cancelled_bookings}</b><span>Cancellations ({rupees(stats.totals.cancellation_charges_paise)} kept)</span></div>
                  <div><b>{rupees(stats.totals.avg_order_paise)}</b><span>Average order</span></div>
                </div>
                <h3 className="sub">Tickets sold per day</h3>
                <BarChart data={stats.daily.map((d) => ({ label: d.date.slice(5), value: d.tickets }))} />
              </div>
            )}
            {ev && (
              <div className="panel">
                <h3>Bookings for {ev.name}</h3>
                {bookings.length === 0 ? <p className="muted">No bookings yet.</p> : (
                  <table className="table compact">
                    <thead><tr><th>Attendees (seat)</th><th>Contact</th><th>Amount</th><th>Status</th></tr></thead>
                    <tbody>{bookings.map((b) => (
                      <tr key={b.id}>
                        <td>{b.attendees.map((a) => `${a.name} (${a.seat})`).join(", ")}</td>
                        <td>{b.contact_email}</td><td>{rupees(b.amount_paise)}</td>
                        <td>{b.status}{b.checked_in ? " · IN" : ""}</td>
                      </tr>
                    ))}</tbody>
                  </table>
                )}
              </div>
            )}
          </>
        )
      )}
      {tab === "create" && <CreateEvent onCreated={() => { load(); setTab("events"); }} />}
      {tab === "checkin" && <CheckIn onDone={load} />}
    </div>
  );
}

function CreateEvent({ onCreated }: { onCreated: () => void }) {
  const [f, setF] = useState({ name: "", venue: "", when: "", rows: 6, cols: 10, price: 500 });
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault(); setErr(""); setBusy(true);
    try {
      await api.createEvent({ name: f.name, venue: f.venue, starts_at: new Date(f.when).toISOString(), rows: f.rows, cols: f.cols, price_paise: Math.round(f.price * 100) });
      onCreated();
    } catch (x) { setErr(errMsg(x)); } finally { setBusy(false); }
  }

  return (
    <form className="form panel narrow" onSubmit={submit}>
      <h3>Create event</h3>
      <label>Event name<input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} required /></label>
      <label>Venue<input value={f.venue} onChange={(e) => setF({ ...f, venue: e.target.value })} /></label>
      <label>Date and time<input type="datetime-local" value={f.when} onChange={(e) => setF({ ...f, when: e.target.value })} required /></label>
      <div className="three">
        <label>Rows (A to Z)<input type="number" min={1} max={26} value={f.rows} onChange={(e) => setF({ ...f, rows: +e.target.value })} /></label>
        <label>Seats per row<input type="number" min={1} max={50} value={f.cols} onChange={(e) => setF({ ...f, cols: +e.target.value })} /></label>
        <label>Price per seat (₹)<input type="number" min={1} value={f.price} onChange={(e) => setF({ ...f, price: +e.target.value })} /></label>
      </div>
      {err && <p className="error">{err}</p>}
      <button className="primary" disabled={busy}>Create event</button>
    </form>
  );
}

function CheckIn({ onDone }: { onDone: () => void }) {
  const [code, setCode] = useState("");
  const [res, setRes] = useState("");
  const [err, setErr] = useState("");

  async function submit(e: FormEvent) {
    e.preventDefault(); setErr(""); setRes("");
    try {
      const r = await api.checkin(code);
      setRes(`Valid ticket for ${r.event}: ${r.attendees.map((a) => `${a.name} (${a.seat})`).join(", ")}`);
      setCode(""); onDone();
    } catch (x) { setErr(errMsg(x)); }
  }

  return (
    <form className="form panel narrow" onSubmit={submit}>
      <h3>Gate check-in</h3>
      <p className="muted">Enter the full ticket code from the attendee QR scan. Each ticket works once.</p>
      <label>Ticket code<input value={code} onChange={(e) => setCode(e.target.value)} required /></label>
      <button className="primary">Validate and admit</button>
      {res && <div className="notice strong">{res}</div>}
      {err && <p className="error">{err}</p>}
    </form>
  );
}
