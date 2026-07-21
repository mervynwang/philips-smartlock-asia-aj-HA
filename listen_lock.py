#!/usr/bin/env python3
"""
listen_lock.py — standalone passive BLE listener for a Philips EasyKey 702E (Alfred/AJCloud) lock.

KEY: password1 ‖ password2 for this lock — get it with ../get_lock_key.py, then pass the
     "Full AES Key" it prints via --key or the LOCK_KEY env var. Required; no default baked in.

USAGE
    python3 listen_lock.py --key <32hex>                          # scan forever, print events
    LOCK_KEY=<32hex> python3 listen_lock.py                       # key via env instead of --key
    python3 listen_lock.py --key <32hex> --device <your-device-id>  # filter to one lock (by adv deviceID)
    python3 listen_lock.py --key <32hex> --raw                    # also print raw frames / idle beacons
    python3 listen_lock.py --key <32hex> --mqtt-host homeassistant.local   # publish events to MQTT for HA

The advertisement format and decrypted-plaintext layout are documented in
../untether/examples/devices/philips-easykey-702e.md
"""
import argparse
import asyncio
import os
import sys
import time

COMPANY_ID = 0x081A  #


EVENT_TYPE = {
    2: "UNLOCK", 3: "LOCK", 4: "UNLOCK", 7: "INSIDE_LOCK_ON", 8: "INSIDE_LOCK_OFF",
    9: "AWAY_ON", 10: "AWAY_OFF", 11: "SAFE_OFF", 12: "SAFE_ON",
    13: "DELETE_CODES", 14: "ADD_CODES", 24: "KEY_CHANGED",
    25: "INFRARED_OFF", 26: "INFRARED_ON", 27: "EXIT_MASTER", 28: "ENTER_MASTER",
}

UNLOCK_METHOD = {
    0x00: "PIN", 0x02: "manual/mechanical", 0x03: "RFID card", 0x04: "fingerprint",
    0x07: "face", 0x0A: "door handle IR", 0x0B: "inside button (indoor)", 0x0C: "temp password",
    0x64: "mechanical key", 0x67: "app", 0x68: "one-touch", 0x69: "z-wave/remote",
}


def aes_ecb_decrypt(cipher16: bytes, key16: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    d = Cipher(algorithms.AES(key16), modes.ECB()).decryptor()
    return d.update(cipher16) + d.finalize()


def parse_mfg(mfg: bytes):
    """mfg = manufacturer-specific data AFTER the 2-byte company id."""
    if len(mfg) < 2:
        return None
    flags = mfg[0]
    if flags & 0x20:  # EVENT
        return {"kind": "EVENT", "sequence": flags & 0x1F,
                "checksum": mfg[1], "cipher": mfg[2:18]}
    # idle beacon
    plat = (mfg[1] & 0xE0) >> 5
    dev = "".join(chr(x) if 32 <= x < 127 else "." for x in mfg[3:16])
    return {"kind": "NORMAL", "platform": {1: "TI", 2: "Cypress"}.get(plat, plat), "device_id": dev}


INSIDE_METHODS = {0x0B, 0x02, 0x0A}  # inside button, manual/mechanical, door handle IR
OUTSIDE_METHODS = {0x00, 0x03, 0x04, 0x07, 0x64, 0x67, 0x68, 0x69, 0x0C}  # PIN, card, fingerprint, face, mechanical key, app, etc.


def interpret(plain: bytes) -> str:
    if len(plain) < 7 or plain[0] != 0x20:
        return f"raw={plain.hex()} (unrecognized)"
    counter = plain[2]
    tpx = plain[3:6].hex()
    payload = plain[6:]
    end = payload.index(0xFF) if 0xFF in payload else len(payload)
    payload = payload[:end]
    if not payload:
        return f"counter={counter} time~{tpx} (empty)"
    et = payload[0]
    method_code = payload[1] if len(payload) >= 2 else None
    param = payload[2] if len(payload) >= 3 else None

    # Determine inside/outside
    if method_code is not None:
        if method_code in INSIDE_METHODS:
            location = "INSIDE"
        elif method_code in OUTSIDE_METHODS:
            location = "OUTSIDE"
        else:
            location = "UNKNOWN"
    else:
        location = "NO_METHOD"

    parts = [f"event={EVENT_TYPE.get(et, f'0x{et:02X}?')}"]
    parts.append(f"loc={location}")
    if method_code is not None:
        parts.append(f"method={UNLOCK_METHOD.get(method_code, f'0x{method_code:02X}?')}")
    if param is not None:
        parts.append(f"param={param}")
    parts.append(f"counter={counter}")
    return "  ".join(parts)


class Listener:
    PRUNE_INTERVAL = 60.0    # seconds between sweeps
    PRUNE_AGE = 300.0        # drop de-dupe entries older than this

    def __init__(self, key_hex, device_filter, show_raw, mqtt=None):
        self.key = bytes.fromhex(key_hex)
        self.device_filter = device_filter
        self.show_raw = show_raw
        self.mqtt = mqtt
        self.seen = {}  # de-dupe: (sequence, cipher) -> last time
        self.last_prune = time.time()
        # MAC addresses learned from NORMAL beacons matching device_filter
        self.allowed_macs = set()

    def _prune_seen(self):
        now = time.time()
        if now - self.last_prune < self.PRUNE_INTERVAL:
            return
        self.last_prune = now
        cutoff = now - self.PRUNE_AGE
        self.seen = {k: t for k, t in self.seen.items() if t >= cutoff}

    def handle(self, address, rssi, mfg_map):
        # bleak gives manufacturer_data as {company_id: bytes} (bytes are AFTER the company id)
        mfg = mfg_map.get(COMPANY_ID)
        if mfg is None:
            return
        rec = parse_mfg(bytes(mfg))
        if not rec:
            return
        ts = time.strftime("%H:%M:%S")
        if rec["kind"] == "NORMAL":
            if self.device_filter and rec["device_id"] != self.device_filter:
                return
            self.allowed_macs.add(address)
            if self.show_raw:
                print(f"{ts} [{address} {rssi}dBm] idle beacon dev={rec['device_id']} plat={rec['platform']}")
            return
        # EVENT — filter by MAC if we've already learned which MAC belongs to the device
        if self.device_filter and self.allowed_macs and address not in self.allowed_macs:
            return
        # de-dupe repeated adv of the same frame
        self._prune_seen()
        dedupe_key = (rec["sequence"], bytes(rec["cipher"]))
        if dedupe_key in self.seen and ts_recent(self.seen[dedupe_key]):
            return
        self.seen[dedupe_key] = time.time()
        try:
            plain = aes_ecb_decrypt(rec["cipher"], self.key)
        except Exception as e:
            print(f"{ts} decrypt error: {e}")
            return
        desc = interpret(plain)
        print(f"{ts} [{address} {rssi}dBm seq{rec['sequence']}] {desc}")
        if self.show_raw:
            print(f"         cipher={rec['cipher'].hex()} plain={plain.hex()}")
        if self.mqtt:
            self.mqtt(desc, plain, address)


def ts_recent(t, window=3.0):
    return (time.time() - t) < window


async def run(args):
    try:
        from bleak import BleakScanner
    except ImportError:
        sys.exit("pip3 install bleak")

    mqtt_pub = None
    if args.mqtt_host:
        mqtt_pub = make_mqtt(args)

    lis = Listener(args.key, args.device, args.raw, mqtt_pub)

    def cb(device, adv):
        lis.handle(device.address, adv.rssi, adv.manufacturer_data)

    print(f"[*] scanning for Philips/Alfred lock adverts (company 0x{COMPANY_ID:04X}) ... Ctrl-C to stop")
    if args.device:
        print(f"[*] filtering to device {args.device}")
    scanner = BleakScanner(detection_callback=cb)
    await scanner.start()
    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        await scanner.stop()


def make_mqtt(args):
    try:
        import paho.mqtt.client as mqtt
    except ImportError:
        print("[!] paho-mqtt not installed; --mqtt-host ignored"); return None
    import json
    cli = mqtt.Client()
    if args.mqtt_user:
        cli.username_pw_set(args.mqtt_user, args.mqtt_pass)
    cli.connect(args.mqtt_host, args.mqtt_port, 60)
    cli.loop_start()

    def pub(desc, plain, address):
        cli.publish(args.mqtt_topic, json.dumps({
            "description": desc, "plain": plain.hex(), "address": address, "ts": time.time()}))
    print(f"[*] publishing events to mqtt://{args.mqtt_host}:{args.mqtt_port} topic={args.mqtt_topic}")
    return pub


def main():
    ap = argparse.ArgumentParser(description="Standalone passive BLE listener for Philips EasyKey lock")
    ap.add_argument("--key", default=os.environ.get("LOCK_KEY"),
                    help="32-hex AES key (password1‖password2) — required, via --key or LOCK_KEY env; "
                         "get it with ../get_lock_key.py")
    ap.add_argument("--device", help="filter to this adv deviceID, e.g. HX-prefixed serial")
    ap.add_argument("--raw", action="store_true", help="also show idle beacons + raw hex")
    ap.add_argument("--mqtt-host")
    ap.add_argument("--mqtt-port", type=int, default=1883)
    ap.add_argument("--mqtt-user")
    ap.add_argument("--mqtt-pass")
    ap.add_argument("--mqtt-topic", default="philips_lock/event")
    args = ap.parse_args()
    if not args.key:
        ap.error("--key or LOCK_KEY env var is required (32-hex AES key from ../get_lock_key.py)")
    if len(args.key) != 32:
        ap.error("key must be 32 hex chars (16 bytes)")
    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        print("\nstopped.")


if __name__ == "__main__":
    main()
