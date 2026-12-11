import { useCallback, useEffect, useState } from "react";
import { QRCodeSVG } from "qrcode.react";
import { api, BookingOut, CancelQuote, errMsg, fmtDate, rupees } from "../api";
import Modal from "../components/Modal";

const KIND: Record<string, string> = {
  ORDER_CREATED: "Order created", PAYMENT_CAPTURED: "Payment received", CONFIRMED: "Seats confirmed",
  NEEDS_REFUND: "Seat conflict, refund initiated", CANCELLED: "Booking cancelled", CHECKED_IN: "Checked in at gate",
};

type Tab = "upcoming" | "past" | "cancelled";

export default function MyTickets({ justPaid }: { justPaid: boolean }) {
  const [rows, setRows] = useState<BookingOut[] | null>(null);
  const [tab, setTab] = useState<Tab>("upcoming");
  const [err, setErr] = useState("");
  const [target, setTarget] = useState<BookingOut | null>(null);
  const [quote, setQuote] = useState<CancelQuote | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState("");

  const load = useCallback(() => { api.myBookings().then(setRows).catch((e) => setErr(errMsg(e))); }, []);
  useEffect(load, [load]);

  const isCancelled = (b: BookingOut) => b.status === "CANCELLED";
  const isPast = (b: BookingOut) => new Date(b.event.starts_at) <= new Date();
  const shown = (rows ?? []).filter((b) =>
    tab === "cancelled" ? isCancelled(b) : tab === "past" ? !isCancelled(b) && isPast(b) : !isCancelled(b) && !isPast(b));

  async function openCancel(b: BookingOut) {
    setTarget(b); setQuote(null); setErr("");
    try { setQuote(await api.cancelQuote(b.id)); } catch (e) { setErr(errMsg(e)); }
  }

  async function confirmCancel() {
    if (!target) return;
    setBusy(true);
    try {
      const r = await api.cancel(target.id);
      setDone(`Booking cancelled. Refund of ${rupees(r.refund_paise)} will reach your original payment method in 5 to 7 working days.`);
      setTarget(null); load(); setTab("cancelled");
    } catch (e) { setErr(errMsg(e)); } finally { setBusy(false); }
  }

  return (
    <div>
      <h1>My tickets</h1>
      {justPaid && <div className="notice strong">Payment successful. Your tickets are below.</div>}
      {done && <div className="notice strong">{done}</div>}
      <div className="tabs">
        {(["upcoming", "past", "cancelled"] as Tab[]).map((t) => (
          <button key={t} className={tab === t ? "tab active" : "tab"} onClick={() => setTab(t)}>{t[0].toUpperCase() + t.slice(1)}</button>
        ))}
      </div>
      {err && !target && <p className="error">{err}</p>}
      {rows && shown.length === 0 && <p className="muted pad">Nothing here. <a href="#/">Browse events</a></p>}
      <div className="list">
        {shown.map((b) => (
          <div className={"ticket" + (isCancelled(b) ? " dim" : "")} key={b.id}>
            <div className="t-main">
              <div className="t-top">
                <h3>{b.event.name}</h3>
                <span className="badge">{b.status === "NEEDS_REFUND" ? "REFUND DUE" : b.status}{b.checked_in ? " · USED" : ""}</span>
              </div>
              <div className="muted">{fmtDate(b.event.starts_at)} · {b.event.venue}</div>
              <table className="table compact">
                <thead><tr><th>Seat</th><th>Attendee</th></tr></thead>
                <tbody>{b.seats.map((s) => (
                  <tr key={s.id}><td>{s.label}</td><td>{b.attendees.find((a) => a.seat_id === s.id)?.name}</td></tr>
                ))}</tbody>
              </table>
              <div className="muted small">Booking {b.id.slice(0, 8).toUpperCase()} · Paid {rupees(b.amount_paise)} · {b.contact_email}</div>
              <details className="tl">
                <summary>Booking timeline</summary>
                <ol>{b.timeline.map((t, i) => (
                  <li key={i}><strong>{KIND[t.kind] ?? t.kind}</strong><span className="muted small"> · {fmtDate(t.at)}</span>
                    {t.note && <div className="muted small">{t.note}</div>}</li>
                ))}</ol>
              </details>
              {isCancelled(b) && (
                <div className="small">Cancelled {b.cancelled_at ? fmtDate(b.cancelled_at) : ""}. Charge {rupees(b.charge_paise)}. Refund {rupees(b.refund_paise)}.</div>
              )}
              {b.status === "NEEDS_REFUND" && <div className="small">Seats were taken before payment completed. Full refund of {rupees(b.amount_paise)} is being processed.</div>}
              {b.status === "CONFIRMED" && !b.checked_in && !isPast(b) && (
                <button className="danger" onClick={() => openCancel(b)}>Cancel booking</button>
              )}
            </div>
            {b.qr_token && (
              <div className="t-qr">
                <QRCodeSVG value={b.qr_token} size={132} level="M" />
                <div className="code">{b.qr_token.slice(0, 8).toUpperCase()}</div>
                <div className="muted small">Show at entry</div>
              </div>
            )}
          </div>
        ))}
      </div>

      {target && (
        <Modal title="Cancel booking" onClose={() => setTarget(null)}>
          <p><strong>{target.event.name}</strong><br /><span className="muted">{fmtDate(target.event.starts_at)} · seats {target.seats.map((s) => s.label).join(", ")}</span></p>
          {!quote && !err && <p className="muted">Calculating refund</p>}
          {quote && quote.allowed && (
            <table className="table compact">
              <tbody>
                <tr><td>Ticket amount</td><td>{rupees(quote.amount_paise)}</td></tr>
                <tr><td>Cancellation charge ({quote.charge_pct}%)</td><td>− {rupees(quote.charge_paise)}</td></tr>
                <tr className="bold"><td>Refund</td><td>{rupees(quote.refund_paise)}</td></tr>
              </tbody>
            </table>
          )}
          {quote && !quote.allowed && <p className="error">{quote.reason}</p>}
          {err && <p className="error">{err}</p>}
          <p className="muted small">Cancelling releases your seats. This cannot be undone.</p>
          <div className="actions end">
            <button onClick={() => setTarget(null)}>Keep booking</button>
            <button className="primary" disabled={!quote?.allowed || busy} onClick={confirmCancel}>{busy ? "Cancelling" : "Confirm cancellation"}</button>
          </div>
        </Modal>
      )}
    </div>
  );
}
