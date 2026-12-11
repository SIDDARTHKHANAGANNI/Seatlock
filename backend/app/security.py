import hashlib
import hmac
import os
import secrets
import time

import jwt

SECRET = os.getenv("JWT_SECRET", "dev-only-change-me")
TOKEN_TTL = int(os.getenv("TOKEN_TTL_SECONDS", str(60 * 60 * 12)))
ITERATIONS = int(os.getenv("PBKDF2_ITERATIONS", "200000"))


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), ITERATIONS).hex()
    return f"{salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt, digest = stored.split("$")
    except ValueError:
        return False
    calc = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), ITERATIONS).hex()
    return hmac.compare_digest(calc, digest)


def make_token(user_id: int, role: str) -> str:
    return jwt.encode({"sub": str(user_id), "role": role, "exp": int(time.time()) + TOKEN_TTL}, SECRET, algorithm="HS256")


def read_token(token: str) -> dict:
    return jwt.decode(token, SECRET, algorithms=["HS256"])
