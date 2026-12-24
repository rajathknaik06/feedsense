"""Batch codes for QR labels. code = <batch id>.<signature>; the signature is an HMAC so codes cannot be forged without the server secret."""
import base64
import hashlib
import hmac
import io
import secrets

import segno


def new_batch_id():
    return "B" + secrets.token_hex(4).upper()


def sign(batch_id, secret):
    mac = hmac.new(secret.encode(), batch_id.encode(), hashlib.sha256).digest()
    return base64.b32encode(mac)[:12].decode().lower()


def make_code(batch_id, secret):
    return f"{batch_id}.{sign(batch_id, secret)}"


def parse_code(code, secret):
    """returns batch_id if the signature is valid, else None"""
    try:
        bid, sig = code.rsplit(".", 1)
    except ValueError:
        return None
    return bid if hmac.compare_digest(sig, sign(bid, secret)) else None


def qr_bytes(url, fmt="png", scale=8):
    buf = io.BytesIO()
    segno.make(url, error="m").save(buf, kind=fmt, scale=scale, border=2)
    return buf.getvalue()
