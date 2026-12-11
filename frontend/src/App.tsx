import { ReactNode, useEffect } from "react";
import { useAuth } from "./auth";
import { navigate, useRoute } from "./router";
import EventPage from "./pages/EventPage";
import Events from "./pages/Events";
import MyTickets from "./pages/MyTickets";
import Organizer from "./pages/Organizer";
import OrganizerAuth from "./pages/OrganizerAuth";
import UserAuth from "./pages/UserAuth";

function Guard({ role, children, here }: { role: "USER" | "ORGANIZER"; children: ReactNode; here: string }) {
  const { user, loading } = useAuth();
  const ok = !!user && user.role === role;
  useEffect(() => {
    if (loading || ok) return;
    if (!user) navigate(role === "ORGANIZER" ? "/organizer/login" : `/login?next=${encodeURIComponent(here)}`);
    else navigate(user.role === "ORGANIZER" ? "/organizer" : "/");
  }, [loading, ok, user, role, here]);
  return ok ? <>{children}</> : null;
}

export default function App() {
  const { user, loading, signOut } = useAuth();
  const { path, query } = useRoute();
  const next = query.get("next") ?? "";
  const event = /^\/events\/(\d+)$/.exec(path);

  let page: ReactNode;
  if (loading) page = <p className="muted">Loading</p>;
  else if (path === "/login") page = <UserAuth mode="login" next={next} />;
  else if (path === "/register") page = <UserAuth mode="register" next={next} />;
  else if (path === "/organizer/login") page = <OrganizerAuth />;
  else if (path === "/organizer") page = <Guard role="ORGANIZER" here={path}><Organizer /></Guard>;
  else if (path === "/tickets") page = <Guard role="USER" here={path}><MyTickets justPaid={query.get("paid") === "1"} /></Guard>;
  else if (event) page = <EventPage key={event[1]} id={Number(event[1])} />;
  else page = <Events />;

  const link = (to: string, label: string) => <a href={`#${to}`} className={path === to ? "active" : ""}>{label}</a>;

  return (
    <div className="shell">
      <header className="top">
        <a className="brand" href="#/">SEATLOCK</a>
        <nav>
          {(!user || user.role === "USER") && link("/", "Events")}
          {user?.role === "USER" && link("/tickets", "My tickets")}
          {user?.role === "ORGANIZER" && link("/organizer", "Dashboard")}
        </nav>
        <div className="who">
          {user ? (
            <>
              <span>{user.name}{user.role === "ORGANIZER" ? " (Organizer)" : ""}</span>
              <button onClick={() => { signOut(); navigate(user.role === "ORGANIZER" ? "/organizer/login" : "/"); }}>Sign out</button>
            </>
          ) : (
            <>
              <a href="#/login">Sign in</a>
              <a className="btn" href="#/register">Sign up</a>
            </>
          )}
        </div>
      </header>
      <main className="page">{page}</main>
      <footer className="foot">
        <span>SeatLock</span>
        {!user && <a href="#/organizer/login">Organizer portal</a>}
      </footer>
    </div>
  );
}
