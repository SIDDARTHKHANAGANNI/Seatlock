const BASE: string = import.meta.env.VITE_API_URL ?? "http://localhost:8000";
const TOKEN_KEY = "seatlock_token";

export type Role = "USER" | "ORGANIZER";
export interface User { id: number; name: string; email: string; phone: string; role: Role }
export interface AuthResult { token: string; user: User }
export interface EventItem { id: number; name: string; venue: string; starts_at: string; price_paise: number; total: number; booked: number }
export type SeatStatus = "AVAILABLE" | "HELD" | "BOOKED";
export interface Seat { id: number; label: string; price_paise: number; status: SeatStatus }
export interface Hold { hold_id: string; event_id: number; seat_ids: number[]; ttl_seconds: number }
export interface AttendeeIn { seat_id: number; name: string }
export interface Checkout { booking_id: string; order_id: string; amount_paise: number; key_id: string | null }
export type BookingStatus = "PENDING" | "CONFIRMED" | "CANCELLED" | "NEEDS_REFUND";
export interface BookingOut {
  id: string; status: BookingStatus;
  event: { id: number; name: string; venue: string; starts_at: string };
  seats: { id: number; label: string }[]; attendees: AttendeeIn[];
  contact_email: string; contact_phone: string;
  amount_paise: number; charge_paise: number; refund_paise: number;
  checked_in: boolean; qr_token: string | null; created_at: string; cancelled_at: string | null;
  timeline: TimelineItem[];
}
export interface TimelineItem { kind: string; note: string; at: string }
export interface Analytics {
  daily: { date: string; tickets: number; revenue_paise: number }[];
  totals: { occupancy_pct: number; net_revenue_paise: number; confirmed_bookings: number; cancelled_bookings: number; cancellation_charges_paise: number; avg_order_paise: number };
}
export interface CancelQuote { allowed: boolean; reason: string; charge_pct: number; charge_paise: number; refund_paise: number; amount_paise: number }
export interface PolicyRow { label: string; charge_pct: number | null }
export interface OrgEvent extends EventItem { sold: number; revenue_paise: number; checked_in: number }
export interface OrgBooking { id: string; status: BookingStatus; contact_email: string; amount_paise: number; checked_in: boolean; attendees: { name: string; seat: string }[] }
export interface PayIn { order_id: string; method: "card" | "upi" | "netbanking"; card_number?: string; upi_id?: string; bank?: string }

export const tokenStore = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (t: string) => localStorage.setItem(TOKEN_KEY, t),
  clear: () => localStorage.removeItem(TOKEN_KEY),
};

async function req<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = tokenStore.get();
  const res = await fetch(BASE + path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(init.headers ?? {}) },
  });
  if (!res.ok) {
    if (res.status === 401 && token) window.dispatchEvent(new Event("auth-expired"));
    const body = await res.json().catch(() => ({ detail: res.statusText }));
    const d = body.detail;
    throw new Error(typeof d === "string" ? d : Array.isArray(d) ? (d[0]?.msg ?? "Invalid input").replace(/^Value error, /, "") : res.statusText);
  }
  return res.json() as Promise<T>;
}
const post = <T,>(p: string, b: unknown = {}) => req<T>(p, { method: "POST", body: JSON.stringify(b) });

export const api = {
  register: (b: { name: string; email: string; phone: string; password: string }) => post<AuthResult>("/auth/register", b),
  login: (b: { email: string; password: string }) => post<AuthResult>("/auth/login", b),
  orgRegister: (b: { name: string; email: string; phone: string; password: string; invite_code: string }) => post<AuthResult>("/auth/organizer/register", b),
  orgLogin: (b: { email: string; password: string }) => post<AuthResult>("/auth/organizer/login", b),
  me: () => req<User>("/auth/me"),
  policy: () => req<PolicyRow[]>("/cancellation-policy"),
  events: () => req<EventItem[]>("/events"),
  event: (id: number) => req<EventItem>(`/events/${id}`),
  seats: (id: number) => req<Seat[]>(`/events/${id}/seats`),
  hold: (event_id: number, seat_ids: number[]) => post<Hold>("/holds", { event_id, seat_ids }),
  release: (hold_id: string) => req<{ released: boolean }>(`/holds/${hold_id}`, { method: "DELETE" }),
  checkout: (b: { hold_id: string; contact_email: string; contact_phone: string; attendees: AttendeeIn[] }, idempotencyKey: string) =>
    req<Checkout>("/checkout", { method: "POST", body: JSON.stringify(b), headers: { "Idempotency-Key": idempotencyKey } }),
  sandboxPay: (b: PayIn) => post<{ status: string; payment_id: string | null }>("/payments/sandbox", b),
  booking: (id: string) => req<BookingOut>(`/bookings/${id}`),
  myBookings: () => req<BookingOut[]>("/bookings/mine"),
  cancelQuote: (id: string) => req<CancelQuote>(`/bookings/${id}/cancel-quote`),
  cancel: (id: string) => post<BookingOut>(`/bookings/${id}/cancel`),
  orgEvents: () => req<OrgEvent[]>("/organizer/events"),
  analytics: (id: number) => req<Analytics>(`/organizer/events/${id}/analytics`),
  orgBookings: (id: number) => req<OrgBooking[]>(`/organizer/events/${id}/bookings`),
  createEvent: (b: { name: string; venue: string; starts_at: string; rows: number; cols: number; price_paise: number }) => post<EventItem>("/events", b),
  checkin: (code: string) => post<{ ok: boolean; event: string; attendees: { name: string; seat: string }[] }>("/organizer/checkin", { code }),
};

export const wsUrl = (path: string) => BASE.replace(/^http/, "ws") + path;

export async function downloadCsv(eventId: number, filename: string) {
  const res = await fetch(`${BASE}/organizer/events/${eventId}/export.csv`, { headers: { Authorization: `Bearer ${tokenStore.get()}` } });
  if (!res.ok) throw new Error("Export failed.");
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url; a.download = filename; a.click();
  URL.revokeObjectURL(url);
}

export const rupees = (paise: number) => "₹" + (paise / 100).toLocaleString("en-IN", { maximumFractionDigits: 2 });
export const fmtDate = (iso: string) => new Date(iso).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });
export const errMsg = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong.");
