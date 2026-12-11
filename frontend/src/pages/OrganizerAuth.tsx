import { FormEvent, useState } from "react";
import { api, errMsg } from "../api";
import { useAuth } from "../auth";
import { navigate } from "../router";

export default function OrganizerAuth() {
  const { signIn } = useAuth();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [f, setF] = useState({ name: "", email: "", phone: "", password: "", code: "" });
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });

  async function submit(e: FormEvent) {
    e.preventDefault();
    setErr(""); setBusy(true);
    try {
      const r = mode === "login"
        ? await api.orgLogin({ email: f.email, password: f.password })
        : await api.orgRegister({ name: f.name, email: f.email, phone: f.phone, password: f.password, invite_code: f.code });
      signIn(r.token, r.user);
      navigate("/organizer");
    } catch (e2) { setErr(errMsg(e2)); } finally { setBusy(false); }
  }

  return (
    <div className="auth inverse-head">
      <div className="portal-bar">ORGANIZER PORTAL</div>
      <h1>{mode === "login" ? "Organizer sign in" : "Register as organizer"}</h1>
      <p className="muted">Create events, track sales and check in guests at the gate.</p>
      <form className="form" onSubmit={submit}>
        {mode === "register" && <label>Full name or organisation<input value={f.name} onChange={set("name")} required minLength={2} /></label>}
        <label>Work email<input type="email" value={f.email} onChange={set("email")} required /></label>
        {mode === "register" && <label>Mobile number<input inputMode="numeric" value={f.phone} onChange={set("phone")} required /></label>}
        <label>Password<input type="password" value={f.password} onChange={set("password")} required minLength={8} /></label>
        {mode === "register" && <label>Invite code<input value={f.code} onChange={set("code")} required /></label>}
        {err && <p className="error">{err}</p>}
        <button className="primary wide" disabled={busy}>{busy ? "Please wait" : mode === "login" ? "Sign in" : "Create organizer account"}</button>
      </form>
      <p className="alt">
        {mode === "login"
          ? <>Need an organizer account? <button className="link" onClick={() => { setMode("register"); setErr(""); }}>Register with invite code</button></>
          : <>Already registered? <button className="link" onClick={() => { setMode("login"); setErr(""); }}>Sign in</button></>}
      </p>
      <p className="alt small">Looking to buy tickets? <a href="#/login">Attendee sign in</a></p>
      {mode === "login" && <p className="muted small">Demo organizer: org@seatlock.dev / organizer123. Invite code for new accounts: SEATLOCK-ORG</p>}
    </div>
  );
}
