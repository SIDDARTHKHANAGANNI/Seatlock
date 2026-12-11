"""Redis seat holds. Atomic all-or-nothing multi-seat acquire via Lua. TTL auto-releases."""
import json
import os
import uuid
import redis

HOLD_TTL = int(os.getenv("HOLD_TTL_SECONDS", "300"))
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
r = redis.Redis.from_url(REDIS_URL, decode_responses=True)


def channel(event_id: int) -> str:
    return f"seats:{event_id}"


def publish(event_id: int) -> None:
    """Tell live clients the seat map changed. Best effort, never blocks a booking."""
    try:
        r.publish(channel(event_id), "changed")
    except redis.RedisError:
        pass


def async_client():
    import redis.asyncio as aioredis
    return aioredis.Redis.from_url(REDIS_URL, decode_responses=True)

_ACQUIRE = """
for i=1,#KEYS do if redis.call('EXISTS',KEYS[i])==1 then return 0 end end
for i=1,#KEYS do redis.call('SET',KEYS[i],ARGV[1],'EX',ARGV[2]) end
return 1
"""
_RELEASE = """
local n=0
for i=1,#KEYS do if redis.call('GET',KEYS[i])==ARGV[1] then redis.call('DEL',KEYS[i]); n=n+1 end end
return n
"""


def seat_key(event_id: int, seat_id: int) -> str:
    return f"hold:{event_id}:{seat_id}"


def acquire(event_id: int, seat_ids: list[int], user_id: str):
    """Returns hold dict or None if any seat already held."""
    hold_id = uuid.uuid4().hex
    keys = [seat_key(event_id, s) for s in seat_ids]
    ok = r.eval(_ACQUIRE, len(keys), *keys, hold_id, HOLD_TTL)
    if ok != 1:
        return None
    meta = {"hold_id": hold_id, "event_id": event_id, "seat_ids": seat_ids, "user_id": user_id}
    r.set(f"holdmeta:{hold_id}", json.dumps(meta), ex=HOLD_TTL)
    return {**meta, "ttl_seconds": HOLD_TTL}


def get_hold(hold_id: str):
    raw = r.get(f"holdmeta:{hold_id}")
    if not raw:
        return None
    meta = json.loads(raw)
    keys = [seat_key(meta["event_id"], s) for s in meta["seat_ids"]]
    if any(v != hold_id for v in r.mget(keys)):
        return None  # expired or lost
    return meta


def release(hold_id: str, event_id: int, seat_ids: list[int]) -> int:
    keys = [seat_key(event_id, s) for s in seat_ids]
    n = r.eval(_RELEASE, len(keys), *keys, hold_id)
    r.delete(f"holdmeta:{hold_id}")
    return n


def held_seat_ids(event_id: int, seat_ids: list[int]) -> set[int]:
    if not seat_ids:
        return set()
    vals = r.mget([seat_key(event_id, s) for s in seat_ids])
    return {sid for sid, v in zip(seat_ids, vals) if v}
