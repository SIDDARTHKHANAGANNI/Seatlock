import { useState } from "react";
import { api, Checkout, errMsg, rupees } from "../api";

type Method = "card" | "upi" | "netbanking";
const BANKS = ["State Bank of India", "HDFC Bank", "ICICI Bank", "Axis Bank", "Kotak Mahindra Bank", "Punjab National Bank"];
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

function luhn(num: string) {
  let sum = 0;
  [...num].reverse().forEach((ch, i) => {
    let d = Number(ch);
    if (i % 2 === 1) { d *= 2; if (d > 9) d -= 9; }
    sum += d;
  });
  return sum % 10 === 0;
}
const group = (v: string) => v.replace(/\D/g, "").slice(0, 19).replace(/(.{4})/g, "$1 ").trim();
const expiryFmt = (v: string) => { const d = v.replace(/\D/g, "").slice(0, 4); return d.length > 2 ? d.slice(0, 2) + "/" + d.slice(2) : d; };

declare global { interface Window { Razorpay?: new (o: Record<string, unknown>) => { open: () => void } } }
function loadRazorpay(): Promise<boolean> {
  return new Promise((resolve) => {
    if (window.Razorpay) return resolve(true);
    const s = document.createElement("script");
    s.src = "https://checkout.razorpay.com/v1/checkout.js";
    s.onload = () => resolve(true);
    s.onerror = () => resolve(false);
    document.body.appendChild(s);
  });
}

interface Props { order: Checkout; secondsLeft: number; summary: string; onPaid: () => void; onBack: () => void }

export default function Gateway({ order, secondsLeft, summary, onPaid, onBack }: Props) {
  const [method, setMethod] = useState<Method>("card");
  const [card, setCard] = useState({ number: "", name: "", expiry: "", cvv: "" });
  const [upi, setUpi] = useState("");
  const [bank, setBank] = useState("");
  const [phase, setPhase] = useState<"form" | "processing" | "success">("form");
  const [err, setErr] = useState("");

  const mm = String(Math.floor(secondsLeft / 60)).padStart(2, "0");
  const ss = String(secondsLeft % 60).padStart(2, "0");

  function validate(): string {
    if (method === "card") {
      const n = card.number.replace(/\s/g, "");
      if (n.length < 13 || !luhn(n)) return "Enter a valid card number.";
      if (card.name.trim().length < 2) return "Enter the name on card.";
      const m = /^(\d{2})\/(\d{2})$/.exec(card.expiry);
      if (!m || +m[1] < 1 || +m[1] > 12) return "Enter expiry as MM/YY.";
      const exp = new Date(2000 + +m[2], +m[1], 1);
      if (exp <= new Date()) return "Card has expired.";
      if (!/^\d{3,4}$/.test(card.cvv)) return "Enter a valid CVV.";
    } else if (method === "upi") {
      if (!/^[\w.\-]{2,}@[a-zA-Z]{2,}$/.test(upi.trim())) return "Enter a valid UPI ID, for example name@bank.";
    } else if (!bank) return "Select a bank.";
    return "";
  }

  async function pay() {
    const v = validate();
    if (v) return setErr(v);
    setErr(""); setPhase("processing");
    try {
      await sleep(1800); // simulate bank round trip
      await api.sandboxPay({
        order_id: order.order_id, method,
        card_number: method === "card" ? card.number : undefined,
        upi_id: method === "upi" ? upi : undefined,
        bank: method === "netbanking" ? bank : undefined,
      });
      setPhase("success");
      await sleep(1600);
      onPaid();
    } catch (e) {
      setPhase("form");
      setErr(errMsg(e));
    }
  }

  async function payRazorpay() {
    if (!(await loadRazorpay()) || !window.Razorpay) return setErr("Could not load Razorpay.");
    new window.Razorpay({
      key: order.key_id, amount: order.amount_paise, currency: "INR", order_id: order.order_id, name: "SeatLock",
      handler: async () => {
        setPhase("processing");
        for (let i = 0; i < 20; i++) {
          const b = await api.booking(order.booking_id);
          if (b.status !== "PENDING") return onPaid();
          await sleep(1000);
        }
        setPhase("form"); setErr("Payment is taking longer than expected. Check My Tickets shortly.");
      },
    }).open();
  }

  if (phase === "processing") return (
    <div className="gateway center"><div className="spinner" /><h3>Processing payment</h3><p className="muted">Do not close or refresh this page.</p></div>
  );
  if (phase === "success") return (
    <div className="gateway center"><div className="tick">✓</div><h3>Payment successful</h3><p className="muted">Confirming your seats. Redirecting to My Tickets.</p></div>
  );

  return (
    <div className="gateway">
      <div className="gw-head">
        <strong>SecurePay</strong>
        <span className="timer">{mm}:{ss}</span>
      </div>
      <div className="notice">Sandbox mode. No real money is charged. Test card 4111 1111 1111 1111 succeeds. 4000 0000 0000 0002 is declined.</div>
      <div className="gw-body">
        <div className="gw-order">
          <div className="muted">Paying SeatLock</div>
          <div className="gw-amount">{rupees(order.amount_paise)}</div>
          <div className="muted">{summary}</div>
          <div className="muted small">Order {order.order_id}</div>
        </div>
        <div className="gw-pay">
          {order.key_id ? (
            <button className="primary wide" onClick={payRazorpay}>Pay with Razorpay</button>
          ) : (
            <>
              <div className="tabs">
                {(["card", "upi", "netbanking"] as Method[]).map((m) => (
                  <button key={m} className={method === m ? "tab active" : "tab"} onClick={() => { setMethod(m); setErr(""); }}>
                    {m === "card" ? "Card" : m === "upi" ? "UPI" : "Net banking"}
                  </button>
                ))}
              </div>
              {method === "card" && (
                <div className="form">
                  <label>Card number<input inputMode="numeric" placeholder="1234 5678 9012 3456" value={card.number}
                    onChange={(e) => setCard({ ...card, number: group(e.target.value) })} /></label>
                  <label>Name on card<input value={card.name} onChange={(e) => setCard({ ...card, name: e.target.value })} /></label>
                  <div className="two">
                    <label>Expiry<input placeholder="MM/YY" value={card.expiry} onChange={(e) => setCard({ ...card, expiry: expiryFmt(e.target.value) })} /></label>
                    <label>CVV<input type="password" inputMode="numeric" maxLength={4} value={card.cvv}
                      onChange={(e) => setCard({ ...card, cvv: e.target.value.replace(/\D/g, "") })} /></label>
                  </div>
                </div>
              )}
              {method === "upi" && (
                <div className="form">
                  <label>UPI ID<input placeholder="name@bank" value={upi} onChange={(e) => setUpi(e.target.value)} /></label>
                  <p className="muted small">Sandbox: any valid ID succeeds. fail@upi is declined.</p>
                </div>
              )}
              {method === "netbanking" && (
                <div className="form">
                  <label>Select bank
                    <select value={bank} onChange={(e) => setBank(e.target.value)}>
                      <option value="">Choose a bank</option>
                      {BANKS.map((b) => <option key={b}>{b}</option>)}
                    </select>
                  </label>
                </div>
              )}
              <button className="primary wide" onClick={pay}>Pay {rupees(order.amount_paise)}</button>
            </>
          )}
          {err && <p className="error">{err}</p>}
          <button className="link" onClick={onBack}>Back to details</button>
        </div>
      </div>
    </div>
  );
}
