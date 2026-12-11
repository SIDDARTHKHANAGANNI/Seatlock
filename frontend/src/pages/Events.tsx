import { useEffect, useState } from "react";
import { api, errMsg, EventItem, fmtDate, rupees } from "../api";
import { navigate } from "../router";

export default function Events() {
  const [events, setEvents] = useState<EventItem[] | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => { api.events().then(setEvents).catch((e) => setErr(errMsg(e))); }, []);

  return (
    <div>
      <h1>Upcoming events</h1>
      <p className="muted">Pick an event, choose your seats and pay securely. Seats are held for 5 minutes while you check out.</p>
      {err && <p className="error">Cannot reach server. {err}</p>}
      {events && events.length === 0 && <p className="muted">No events yet.</p>}
      <div className="list">
        {events?.map((e) => {
          const past = new Date(e.starts_at) <= new Date();
          const left = e.total - e.booked;
          const d = new Date(e.starts_at);
          return (
            <div className="event" key={e.id}>
              <div className="datebox">
                <span className="mon">{d.toLocaleString("en-IN", { month: "short" }).toUpperCase()}</span>
                <span className="day">{d.getDate()}</span>
              </div>
              <div className="info">
                <h3>{e.name}</h3>
                <div className="muted">{fmtDate(e.starts_at)} · {e.venue || "Venue to be announced"}</div>
                <div className="muted">From {rupees(e.price_paise)} · {past ? "Ended" : left === 0 ? "Sold out" : `${left} seats left`}</div>
              </div>
              <button className="primary" disabled={past || left === 0} onClick={() => navigate(`/events/${e.id}`)}>
                {past ? "Ended" : left === 0 ? "Sold out" : "Book tickets"}
              </button>
            </div>
          );
        })}
      </div>
    </div>
  );
}
