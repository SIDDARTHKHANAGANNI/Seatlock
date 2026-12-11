"""Cancellation policy. Charge depends on days remaining before event start."""
from datetime import datetime, timezone

# (minimum days before event, charge percent, label)
TIERS = [
    (7, 10, "7 or more days before the event"),
    (3, 25, "3 to 7 days before the event"),
    (1, 50, "1 to 3 days before the event"),
]
CLOSED_LABEL = "Less than 24 hours before the event"


def aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def quote(amount_paise: int, starts_at: datetime, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    days = (aware(starts_at) - now).total_seconds() / 86400
    base = {"amount_paise": amount_paise}
    if days <= 0:
        return {**base, "allowed": False, "reason": "Event has already started.",
                "charge_pct": 100, "charge_paise": amount_paise, "refund_paise": 0}
    for min_days, pct, _ in TIERS:
        if days >= min_days:
            charge = round(amount_paise * pct / 100)
            return {**base, "allowed": True, "reason": "", "charge_pct": pct,
                    "charge_paise": charge, "refund_paise": amount_paise - charge}
    return {**base, "allowed": False, "reason": "Cancellation closes 24 hours before the event.",
            "charge_pct": 100, "charge_paise": amount_paise, "refund_paise": 0}


def public_policy() -> list[dict]:
    rows = [{"label": label, "charge_pct": pct} for _, pct, label in TIERS]
    rows.append({"label": CLOSED_LABEL, "charge_pct": None})
    return rows
