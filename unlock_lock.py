#!/usr/bin/env python3
"""
unlock_lock.py — active BLE control (unlock/lock) for Philips EasyKey 702E (Alfred/AJCloud).

Connects via GATT, performs the auth handshake to get a session token, derives the active
AES key, then sends an encrypted unlock (or lock) command.


DEPENDENCIES:
    pip install bleak cryptography   (same venv as listen_lock.py)

USAGE:
    python3 unlock_lock.py --mac <AA:BB:CC:DD:EE:FF> --key <32hex> --system-id <hex> --action unlock
    python3 unlock_lock.py --mac <AA:BB:CC:DD:EE:FF> --key <32hex> --system-id <hex> --action lock
    BTMAC=<mac> LOCK_KEY=<32hex> LOCK_SYSTEM_ID=<hex> python3 unlock_lock.py --action unlock
    python3 unlock_lock.py --mac <mac> --key <32hex> --system-id <hex> --action unlock --debug
"""
import argparse
import asyncio
import os
import sys

WRITE_UUID    = "0000ffe9-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID   = "0000ffe4-0000-1000-8000-00805f9b34fb"

CMD_AUTH        = 0x01
CMD_AUTH_REPORT = 0x08   # notify opcode carrying the session-token report
CMD_ACTION      = 0x02   # single opcode for both unlock and lock

ACTION_UNLOCK = 0x00
ACTION_LOCK   = 0x01

ENCFLAG_OFF   = 0x00
ENCFLAG_ON    = 0x01


def aes_ecb_encrypt(plain16: bytes, key16: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    e = Cipher(algorithms.AES(key16), modes.ECB()).encryptor()
    return e.update(plain16) + e.finalize()


def aes_ecb_decrypt(cipher16: bytes, key16: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    d = Cipher(algorithms.AES(key16), modes.ECB()).decryptor()
    return d.update(cipher16) + d.finalize()


def checksum(payload16: bytes) -> int:
    """8-bit sum (mod 256) of the 16 plaintext payload bytes, computed pre-encryption."""
    return sum(payload16) & 0xFF


def build_frame(cmd: int, payload: bytes, seq: int, key16: bytes | None) -> bytes:
    """key16=None sends the payload in cleartext (encflag=0); otherwise AES-128-ECB encrypts it."""
    assert len(payload) == 16
    cksum = checksum(payload)
    if key16 is None:
        encflag = ENCFLAG_OFF
        body = payload
    else:
        encflag = ENCFLAG_ON
        body = aes_ecb_encrypt(payload, key16)
    frame = bytearray([encflag, seq & 0xFF, cksum, cmd]) + body
    return bytes(frame)


def build_auth_frame(seq: int, auth_key: bytes, system_id: bytes) -> bytes:
    assert len(system_id) <= 16
    payload = system_id + b'\x00' * (16 - len(system_id))
    return build_frame(CMD_AUTH, payload, seq, key16=auth_key)


def build_action_payload(action: int) -> bytes:
    payload = bytearray(16)
    payload[0] = action
    payload[1] = 0x04
    payload[2] = 0x00
    payload[3] = 0x00
    return bytes(payload)


async def run(args):
    try:
        from bleak import BleakClient
    except ImportError:
        sys.exit("pip install bleak")

    pw1 = bytes.fromhex(args.key[:24])   # password1 = first 12 bytes
    pw2 = bytes.fromhex(args.key[24:])   # password2 = last 4 bytes
    auth_key = pw1 + pw2
    system_id = bytes.fromhex(args.system_id)
    action = ACTION_UNLOCK if args.action == "unlock" else ACTION_LOCK

    notify_queue: asyncio.Queue[bytes] = asyncio.Queue()

    def on_notify(sender, data: bytearray):
        if args.debug:
            print(f"[notify] {bytes(data).hex()}")
        notify_queue.put_nowait(bytes(data))

    async def wait_for_cmd(cmd: int, timeout: float) -> bytes:
        """Wait for a 20-byte notify frame whose cmd byte (index 3) matches."""
        loop_deadline = asyncio.get_event_loop().time() + timeout
        while True:
            remaining = loop_deadline - asyncio.get_event_loop().time()
            if remaining <= 0:
                raise asyncio.TimeoutError
            frame = await asyncio.wait_for(notify_queue.get(), timeout=remaining)
            if len(frame) >= 4 and frame[3] == cmd:
                return frame

    print(f"[*] connecting to {args.mac} ...")
    async with BleakClient(args.mac, timeout=10.0) as client:
        print(f"[*] connected")

        if args.debug:
            print("[*] discovered services:")
            for svc in client.services:
                print(f"    svc {svc.uuid}")
                for ch in svc.characteristics:
                    print(f"        char {ch.uuid}  props={ch.properties}")

        try:
            await client.start_notify(NOTIFY_UUID, on_notify)
        except Exception as e:
            print(f"[!] start_notify failed: {e}")
            print("[!] characteristics found:")
            for svc in client.services:
                for ch in svc.characteristics:
                    print(f"    {ch.uuid}  props={ch.properties}")
            sys.exit(1)

        # Step 1: auth handshake — cmd=0x01, encrypted with password1‖password2
        auth_frame = build_auth_frame(seq=1, auth_key=auth_key, system_id=system_id)
        if args.debug:
            print(f"[write] auth  {auth_frame.hex()}")
        await client.write_gatt_char(WRITE_UUID, auth_frame, response=True)

        # Wait for the cmd=0x08 report carrying the session token
        try:
            report_frame = await wait_for_cmd(CMD_AUTH_REPORT, timeout=5.0)
        except asyncio.TimeoutError:
            sys.exit("[!] no auth report (cmd=0x08) from lock — check key / characteristics")

        cipher_payload = report_frame[4:20]
        plain = aes_ecb_decrypt(cipher_payload, auth_key)
        session_token = plain[1:5]
        print(f"[*] session token: {session_token.hex()}")

        # Step 2: derive active key = password1 ‖ session_token (plain concatenation)
        active_key = pw1 + session_token
        print(f"[*] active key:   {active_key.hex()}")

        # Step 3: build and send the action command (cmd=0x02)
        payload = build_action_payload(action)
        cmd_frame = build_frame(CMD_ACTION, payload, seq=2, key16=active_key)
        if args.debug:
            print(f"[write] cmd   {cmd_frame.hex()}  (payload plain: {payload.hex()})")

        await client.write_gatt_char(WRITE_UUID, cmd_frame, response=True)

        try:
            result = await wait_for_cmd(CMD_ACTION, timeout=5.0)
            print(f"[*] lock response: {result.hex()}")
            print(f"[+] {args.action} command sent successfully")
        except asyncio.TimeoutError:
            print(f"[?] no response to {args.action} command — motor may have triggered anyway")


def main():
    ap = argparse.ArgumentParser(description="Active BLE unlock/lock for Philips EasyKey 702E")
    ap.add_argument("--mac", default=os.environ.get("BTMAC"),
                    help="lock's BLE MAC address, e.g. AA:BB:CC:DD:EE:FF — via --mac or BTMAC env")
    ap.add_argument("--key", default=os.environ.get("LOCK_KEY"),
                    help="32-hex AES key (password1‖password2) — same key as listen_lock.py")
    ap.add_argument("--system-id", default=os.environ.get("LOCK_SYSTEM_ID"),
                    help="lock's systemId as hex (from get_lock_key.py) — required for the auth "
                         "handshake payload, via --system-id or LOCK_SYSTEM_ID env")
    ap.add_argument("--action", choices=["unlock", "lock"], default="unlock")
    ap.add_argument("--debug", action="store_true", help="show raw GATT frames")
    args = ap.parse_args()

    if not args.mac:
        ap.error("--mac or BTMAC env var required (the lock's BLE MAC address)")
    if not args.key:
        ap.error("--key or LOCK_KEY env var required")
    if len(args.key) != 32:
        ap.error("key must be 32 hex chars (16 bytes)")
    if not args.system_id:
        ap.error("--system-id or LOCK_SYSTEM_ID env required (get it from get_lock_key.py)")

    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        print("\nstopped.")


if __name__ == "__main__":
    main()
