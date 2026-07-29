"""Pure crypto + frame helpers for the Philips EasyKey lock protocol.

Everything here is a straight port of the reference implementations in
``../../listen_lock.py`` and ``../../unlock_lock.py`` at the repo root.
Keep these in sync manually — the CLI scripts remain the source of truth
for protocol changes.
"""

from __future__ import annotations

from typing import Any

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from .const import (
    CMD_AUTH,
    ENCFLAG_OFF,
    ENCFLAG_ON,
    EVENT_TYPE,
    INSIDE_METHODS,
    OUTSIDE_METHODS,
    UNLOCK_METHOD,
)


# ---- AES-128-ECB primitives ----
# Source: ../../unlock_lock.py:72 / ../../listen_lock.py:56


def aes_ecb_encrypt(plain16: bytes, key16: bytes) -> bytes:
    e = Cipher(algorithms.AES(key16), modes.ECB()).encryptor()
    return e.update(plain16) + e.finalize()


def aes_ecb_decrypt(cipher16: bytes, key16: bytes) -> bytes:
    d = Cipher(algorithms.AES(key16), modes.ECB()).decryptor()
    return d.update(cipher16) + d.finalize()


# ---- GATT frame construction ----
# Source: ../../unlock_lock.py:84-115


def checksum(payload16: bytes) -> int:
    """8-bit sum (mod 256) of the 16 plaintext payload bytes, pre-encryption."""
    return sum(payload16) & 0xFF


def build_frame(cmd: int, payload: bytes, seq: int, key16: bytes | None) -> bytes:
    """Build a 20-byte GATT frame. key16=None → cleartext body (encflag=0)."""
    assert len(payload) == 16
    cksum = checksum(payload)
    if key16 is None:
        encflag = ENCFLAG_OFF
        body = payload
    else:
        encflag = ENCFLAG_ON
        body = aes_ecb_encrypt(payload, key16)
    return bytes(bytearray([encflag, seq & 0xFF, cksum, cmd]) + body)


def build_auth_frame(seq: int, auth_key: bytes, system_id: bytes) -> bytes:
    assert len(system_id) <= 16
    payload = system_id + b"\x00" * (16 - len(system_id))
    return build_frame(CMD_AUTH, payload, seq, key16=auth_key)


def build_action_payload(action: int) -> bytes:
    payload = bytearray(16)
    payload[0] = action
    payload[1] = 0x04  # constant seen in both callers; semantics unknown
    payload[2] = 0x00
    payload[3] = 0x00
    return bytes(payload)


# ---- Advert (broadcast) parsing ----
# Source: ../../listen_lock.py:62-73


def parse_mfg(mfg: bytes) -> dict[str, Any] | None:
    """Parse manufacturer-specific data AFTER the 2-byte company id."""
    if len(mfg) < 2:
        return None
    flags = mfg[0]
    if flags & 0x20:  # EVENT
        return {
            "kind": "EVENT",
            "sequence": flags & 0x1F,
            "checksum": mfg[1],
            "cipher": mfg[2:18],
        }
    # idle beacon
    plat = (mfg[1] & 0xE0) >> 5
    dev = "".join(chr(x) if 32 <= x < 127 else "." for x in mfg[3:16])
    return {
        "kind": "NORMAL",
        "platform": {1: "TI", 2: "Cypress"}.get(plat, plat),
        "device_id": dev,
    }


def interpret(plain: bytes) -> dict[str, Any]:
    """Decode a decrypted 16-byte plaintext into a structured dict.

    Rewritten variant of ``listen_lock.py:interpret`` — returns fields as a
    dict rather than a display string so the HA event entity can expose
    them as attributes.
    """
    result: dict[str, Any] = {
        "event_type": None,
        "event_code": None,
        "method": None,
        "method_code": None,
        "location": None,
        "counter": None,
        "param": None,
        "raw": plain.hex(),
    }
    if len(plain) < 7 or plain[0] != 0x20:
        return result

    result["counter"] = plain[2]
    payload = plain[6:]
    end = payload.index(0xFF) if 0xFF in payload else len(payload)
    payload = payload[:end]
    if not payload:
        return result

    et = payload[0]
    result["event_code"] = et
    result["event_type"] = EVENT_TYPE.get(et)

    if len(payload) >= 2:
        method_code = payload[1]
        result["method_code"] = method_code
        result["method"] = UNLOCK_METHOD.get(method_code)
        if method_code in INSIDE_METHODS:
            result["location"] = "INSIDE"
        elif method_code in OUTSIDE_METHODS:
            result["location"] = "OUTSIDE"
        else:
            result["location"] = "UNKNOWN"

    if len(payload) >= 3:
        result["param"] = payload[2]

    return result
