import { FormEvent, useState } from "react";
import { api, errMsg } from "../api";
import { useAuth } from "../auth";
import { navigate } from "../router";

export default function UserAuth({ mode, next }: { mode: "login" | "register"; next: string }) {
  const { signIn } = useAuth();
  const [f, setF] = useState({ name: "", email: "", phone: "", password: "", confirm: "" });
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const q = next ? `?next=${encodeURIComponent(next)}` : "";

  async function submit(e: FormEvent) {
    e.preventDefault();
    setErr("");
    if (mode === "register") {
      if (f.password !== f.confirm) return setErr("Passwords do not match.");
      if (f.password.length < 8) return setErr("Password must be at least 8 characters.");
    }
    setBusy(true);
    try {
      const r = mode === "login"
        ? await api.login({ email: f.email, password: f.password })
        : await api.register({ name: f.name, email: f.email, phone: f.phone, password: f.password });
      signIn(r.token, r.user);
      navigate(next || "/");
    } catch (e2) { setErr(errMsg(e2)); } finally { setBusy(false); }
  }

  return (
    <div className="auth">
      <h1>{mode === "login" ? "Sign in" : "Create account"}</h1>
      <p className="muted">{mode === "login" ? "Sign in to book tickets and manage your bookings." : "Create an attendee account to book tickets."}</p>
      <form className="form" onSubmit={submit}>
        {mode === "register" && <label>Full name<input value={f.name} onChange={set("name")} required minLength={2} autoComplete="name" /></label>}
        <label>Email<input type="email" value={f.email} onChange={set("email")} required autoComplete="email" /></label>
        {mode === "register" && <label>Mobile number<input inputMode="numeric" value={f.phone} onChange={set("phone")} required placeholder="10 digit number" autoComplete="tel" /></label>}
        <label>Password<input type="password" value={f.password} onChange={set("password")} required autoComplete={mode === "login" ? "current-password" : "new-password"} /></label>
        {mode === "register" && <label>Confirm password<input type="password" value={f.confirm} onChange={set("confirm")} required autoComplete="new-password" /></label>}
        {err && <p className="error">{err}</p>}
        <button className="primary wide" disabled={busy}>{busy ? "Please wait" : mode === "login" ? "Sign in" : "Create account"}</button>
      </form>
      <p className="alt">
        {mode === "login"
          ? <>New here? <a href={`#/register${q}`}>Create an account</a></>
          : <>Already registered? <a href={`#/login${q}`}>Sign in</a></>}
      </p>
      <p className="alt small">Event organizer? <a href="#/organizer/login">Organizer portal</a></p>
      {mode === "login" && <p className="muted small">Demo attendee: demo@seatlock.dev / demo12345</p>}
    </div>
  );
}
