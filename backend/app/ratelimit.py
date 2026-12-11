"""Fixed-window rate limiter on Redis. Fails open if Redis is down."""
import os
import redis
from fastapi import HTTPException, Request
from . import locks

ENABLED = os.getenv("RATE_LIMIT_ENABLED", "1") == "1"


def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    return fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "unknown")


def check(key: str, max_calls: int, window_seconds: int) -> None:
    if not ENABLED:
        return
    k = f"rl:{key}"
    try:
        n = locks.r.incr(k)
        if n == 1 or locks.r.ttl(k) < 0:
            locks.r.expire(k, window_seconds)
        if n > max_calls:
            wait = max(locks.r.ttl(k), 1)
            raise HTTPException(429, f"Too many requests. Try again in {wait} seconds.",
                                headers={"Retry-After": str(wait)})
    except redis.RedisError:
        return
