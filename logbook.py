"""Seal the private part of a logbook (dates, flight numbers, tail numbers, seats and classes) with a password.

The published flights.json keeps what the map needs (route, airline, aircraft) in the clear.
Dates, flight numbers, tail numbers, seats and classes go into its "sealed" field, which the page opens in the browser once
someone types the password.

    key   = PBKDF2-HMAC-SHA256(password, salt, ITER) -> 64 bytes: 32 for AES, 32 for HMAC
    iv    = HMAC(mac, "iv" + plaintext)[:16]     the same logbook always seals to the same bytes,
                                                 so an unchanged sync changes nothing in git
    data  = AES-256-CTR(enc, iv, plaintext)      by the openssl that ships with macOS
    tag   = HMAC(mac, iv + data)                 checked before anything is decrypted

Uses only the Python standard library and /usr/bin/openssl.
"""
import base64
import hashlib
import hmac
import json
import os
import subprocess

ITER = 600_000
PRIVATE = ("date", "code", "flight", "reg", "seat", "cls")
b64 = lambda b: base64.b64encode(b).decode()


def _keys(password, salt):
    bits = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITER, 64)
    return bits[:32], bits[32:]


def _ctr(key, iv, data):
    r = subprocess.run(["openssl", "enc", "-aes-256-ctr", "-K", key.hex(), "-iv", iv.hex()],
                       input=data, capture_output=True, check=True)
    return r.stdout


def seal(flights, password, old=None):
    """Split flights into public records and a sealed blob. `old` is the previous flights.json,
    whose salt is kept so the output only changes when the flights do."""
    salt = base64.b64decode(old["sealed"]["salt"]) if old and old.get("sealed") and old["sealed"].get("iter") == ITER else os.urandom(16)
    enc, mac = _keys(password, salt)
    private = {f["id"]: [f.get(k, "") for k in PRIVATE] for f in flights}
    pt = json.dumps(private, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
    iv = hmac.new(mac, b"iv" + pt, "sha256").digest()[:16]
    data = _ctr(enc, iv, pt)
    tag = hmac.new(mac, iv + data, "sha256").digest()
    public = [{k: v for k, v in f.items() if k not in PRIVATE} for f in flights]
    return {"version": 2, "flights": public,
            "sealed": {"fields": list(PRIVATE), "iter": ITER, "salt": b64(salt), "iv": b64(iv), "data": b64(data), "tag": b64(tag)}}


def unseal(doc, password):
    """The full flights from a sealed flights.json, or None if the password is wrong."""
    s = doc.get("sealed")
    if not s:
        return doc["flights"]
    enc, mac = _keys(password, base64.b64decode(s["salt"]))
    iv, data = base64.b64decode(s["iv"]), base64.b64decode(s["data"])
    if not hmac.compare_digest(hmac.new(mac, iv + data, "sha256").digest(), base64.b64decode(s["tag"])):
        return None
    private = json.loads(_ctr(enc, iv, data))
    out = []
    for f in doc["flights"]:
        g = dict(f)
        for k, v in zip(s["fields"], private.get(f["id"], [""] * len(s["fields"]))):
            g[k] = v
        out.append(g)
    return out
