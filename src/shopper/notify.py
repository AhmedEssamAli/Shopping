"""Notifications to your phone and laptop without Telegram (Web Push).

Each message is encrypted for one device (RFC 8291) and signed (RFC 8292). The browser maker's push service
(Google, Apple, Microsoft or Mozilla) passes it on and cannot read it. Off until you press "Turn on notifications".
"""
from __future__ import annotations

import base64
import json
import logging
import os
import struct
import time
from urllib.parse import urlsplit

log = logging.getLogger(__name__)
CONTACT = "mailto:admin@example.com"  # push services ask for a contact; this one says nothing about you


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _point(key) -> bytes:
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    return key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)


def server_key(store):
    """shopper's own signing key, made once and kept in the database."""
    from cryptography.hazmat.primitives.asymmetric import ec

    saved = store.pref("push_key")
    if saved:
        return ec.derive_private_key(int(saved, 16), ec.SECP256R1())
    key = ec.generate_private_key(ec.SECP256R1())
    store.set_pref("push_key", f"{key.private_numbers().private_value:x}")
    return key


def public_key(store) -> str:
    return b64(_point(server_key(store)))


def encrypt(message: bytes, p256dh: str, auth: str, key=None, salt: bytes | None = None) -> bytes:
    """RFC 8291, content encoding aes128gcm, one record."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    def derive(secret: bytes, salt: bytes, info: bytes, n: int) -> bytes:
        return HKDF(hashes.SHA256(), n, salt, info).derive(secret)

    key, salt, device = key or ec.generate_private_key(ec.SECP256R1()), salt or os.urandom(16), unb64(p256dh)
    shared = key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), device))
    mine = _point(key)
    ikm = derive(shared, unb64(auth), b"WebPush: info\x00" + device + mine, 32)
    body = AESGCM(derive(ikm, salt, b"Content-Encoding: aes128gcm\x00", 16)).encrypt(
        derive(ikm, salt, b"Content-Encoding: nonce\x00", 12), message + b"\x02", None)
    return salt + struct.pack(">IB", 4096, len(mine)) + mine + body


def authorization(endpoint: str, key) -> str:
    """The signed "this is the sender you subscribed to" header (VAPID)."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

    where = urlsplit(endpoint)
    claims = {"aud": f"{where.scheme}://{where.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": CONTACT}
    head = ".".join(b64(json.dumps(x, separators=(",", ":")).encode()) for x in ({"typ": "JWT", "alg": "ES256"}, claims))
    r, s = decode_dss_signature(key.sign(head.encode(), ec.ECDSA(hashes.SHA256())))
    return f"vapid t={head}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={b64(_point(key))}"


async def send(store, title: str, body: str, url: str, http=None) -> int:
    """Send to every device that turned notifications on; forget devices that turned them off. Returns how many got it."""
    import httpx

    devices, sent = store.devices(), 0
    if not devices:
        return 0
    key, message = server_key(store), json.dumps({"title": title, "body": body[:600], "url": url}).encode()
    client = http or httpx.AsyncClient(timeout=15)
    try:
        for d in devices:
            try:
                r = await client.post(d["endpoint"], content=encrypt(message, d["p256dh"], d["auth"]), headers={
                    "Authorization": authorization(d["endpoint"], key), "Content-Encoding": "aes128gcm",
                    "Content-Type": "application/octet-stream", "TTL": "86400", "Urgency": "normal"})
            except httpx.HTTPError as e:
                log.warning("notification not sent: %s", type(e).__name__)
                continue
            if r.status_code in (404, 410):
                store.delete_device(d["endpoint"])
            elif r.status_code >= 300:
                log.warning("notification refused: HTTP %s %s", r.status_code, r.text[:200])
            else:
                sent += 1
    finally:
        if http is None:
            await client.aclose()
    return sent
