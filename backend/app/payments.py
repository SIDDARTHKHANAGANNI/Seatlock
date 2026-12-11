import hashlib
import hmac
import os
import re
import uuid

KEY_ID = os.getenv("RAZORPAY_KEY_ID")
KEY_SECRET = os.getenv("RAZORPAY_KEY_SECRET")
WEBHOOK_SECRET = os.getenv("RAZORPAY_WEBHOOK_SECRET", "dev-secret")
SANDBOX = os.getenv("PAYMENT_SANDBOX", "1") == "1"

DECLINED_CARDS = {"4000000000000002"}  # sandbox test card that always declines
DECLINED_UPI = {"fail@upi"}


def create_order(amount_paise: int, receipt: str) -> str:
    if KEY_ID and KEY_SECRET:
        import razorpay
        client = razorpay.Client(auth=(KEY_ID, KEY_SECRET))
        return client.order.create({"amount": amount_paise, "currency": "INR", "receipt": receipt})["id"]
    return f"order_sbx_{uuid.uuid4().hex[:14]}"


def verify_signature(body: bytes, signature: str) -> bool:
    expected = hmac.new(WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature or "")


def luhn_ok(number: str) -> bool:
    digits = [int(c) for c in number][::-1]
    total = sum(d if i % 2 == 0 else (d * 2 - 9 if d * 2 > 9 else d * 2) for i, d in enumerate(digits))
    return total % 10 == 0


UPI_RE = re.compile(r"^[\w.\-]{2,}@[a-zA-Z]{2,}$")
