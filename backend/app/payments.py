import hmac
import hashlib
import os
import uuid

KEY_ID = os.getenv("RAZORPAY_KEY_ID")
KEY_SECRET = os.getenv("RAZORPAY_KEY_SECRET")
WEBHOOK_SECRET = os.getenv("RAZORPAY_WEBHOOK_SECRET", "dev-secret")


def create_order(amount_paise: int, receipt: str) -> str:
    if KEY_ID and KEY_SECRET:
        import razorpay
        client = razorpay.Client(auth=(KEY_ID, KEY_SECRET))
        return client.order.create({"amount": amount_paise, "currency": "INR", "receipt": receipt})["id"]
    return f"order_mock_{uuid.uuid4().hex[:14]}"


def verify_signature(body: bytes, signature: str) -> bool:
    expected = hmac.new(WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature or "")
