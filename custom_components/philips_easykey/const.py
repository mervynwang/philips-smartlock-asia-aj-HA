"""Constants for the Philips EasyKey integration.

Values lifted from the reverse-engineered scripts at the repo root:
  ../../listen_lock.py  — advert layout, EVENT_TYPE/UNLOCK_METHOD tables
  ../../unlock_lock.py  — GATT UUIDs, frame layout, command opcodes
"""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "philips_easykey"

# BLE advertisement — company id for Philips/Alfred adverts on the wire (LE).
# Source: ../../listen_lock.py:35
COMPANY_ID: Final = 0x081A

# GATT characteristic UUIDs on the lock.
# Source: ../../unlock_lock.py:58-59
WRITE_UUID: Final = "0000ffe9-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID: Final = "0000ffe4-0000-1000-8000-00805f9b34fb"

# Frame command opcodes (byte 3 of the 20-byte GATT frame).
# Source: ../../unlock_lock.py:61-63
CMD_AUTH: Final = 0x01
CMD_AUTH_REPORT: Final = 0x08
CMD_ACTION: Final = 0x02

# Action payload byte 0 for cmd=0x02.
# Source: ../../unlock_lock.py:65-66
ACTION_UNLOCK: Final = 0x00
ACTION_LOCK: Final = 0x01

# Frame byte 0 (encflag).
# Source: ../../unlock_lock.py:68-69
ENCFLAG_OFF: Final = 0x00
ENCFLAG_ON: Final = 0x01

# Advert event type → human-readable label.
# CONFIRMED (from live captures): 3/4 LOCK/UNLOCK, 7/8 INSIDE_LOCK on/off,
# 25/26 INFRARED off/on. PROVISIONAL: 2, 9-14, 24, 27, 28 — carried over from
# RecordType.java naming, exposed by string name but not yet matched to
# real events. Source: ../../listen_lock.py:41-46
EVENT_TYPE: Final[dict[int, str]] = {
    2: "UNLOCK",
    3: "LOCK",
    4: "UNLOCK",
    7: "INSIDE_LOCK_ON",
    8: "INSIDE_LOCK_OFF",
    9: "AWAY_ON",
    10: "AWAY_OFF",
    11: "SAFE_OFF",
    12: "SAFE_ON",
    13: "DELETE_CODES",
    14: "ADD_CODES",
    24: "KEY_CHANGED",
    25: "INFRARED_OFF",
    26: "INFRARED_ON",
    27: "EXIT_MASTER",
    28: "ENTER_MASTER",
}

# Unlock method code → label. CONFIRMED: 0x02 manual/mechanical (inside),
# 0x0A door handle IR (inside). Rest borrowed from GATT KdsLockRecord.
# Source: ../../listen_lock.py:49-53
UNLOCK_METHOD: Final[dict[int, str]] = {
    0x00: "PIN",
    0x02: "manual/mechanical",
    0x03: "RFID card",
    0x04: "fingerprint",
    0x07: "face",
    0x0A: "door handle IR",
    0x0B: "inside button (indoor)",
    0x0C: "temp password",
    0x64: "mechanical key",
    0x67: "app",
    0x68: "one-touch",
    0x69: "z-wave/remote",
}

# Location classification derived from method code.
# Source: ../../listen_lock.py:76-77
INSIDE_METHODS: Final[frozenset[int]] = frozenset({0x0B, 0x02, 0x0A})
OUTSIDE_METHODS: Final[frozenset[int]] = frozenset(
    {0x00, 0x03, 0x04, 0x07, 0x64, 0x67, 0x68, 0x69, 0x0C}
)

# Config-flow field keys.
CONF_LOCK_KEY: Final = "lock_key"
CONF_SYSTEM_ID: Final = "system_id"
CONF_MAC: Final = "mac"
CONF_NAME: Final = "name"

# Dispatcher signal for advert fan-out; formatted per config entry.
SIGNAL_ADVERT: Final = "philips_easykey_advert_{entry_id}"

# Seconds to hold the optimistic locking/unlocking flag before clearing it
# if no confirming advert arrives.
UNLOCK_CONFIRM_TIMEOUT: Final = 8.0

# Dedupe window for identical advert bursts (seq, cipher).
DEDUPE_WINDOW: Final = 3.0
DEDUPE_PRUNE_INTERVAL: Final = 60.0
DEDUPE_PRUNE_AGE: Final = 300.0

MANUFACTURER: Final = "Philips"
MODEL: Final = "EasyKey"
