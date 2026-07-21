#!/usr/bin/env python3
"""
USAGE:
  python3 get_lock_key.py --email user@example.com --password mypass --device-id HX12345678901
"""

import argparse
import base64
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.parse
from typing import Optional

try:
    import requests
except ImportError:
    sys.exit("Need `requests`:  pip install requests")

BLOWFISH_TEXT_KEY = b"lhcwysghbc"

APP_VERSION = "3.9.26041304"


def decrypt_text(b64_str: str) -> Optional[str]:
    try:
        from Crypto.Cipher import Blowfish
    except ImportError:
        print("[!] pycryptodome not installed. Install with: pip install pycryptodome")
        sys.exit(1)

    if not b64_str:
        return None

    ct = base64.b64decode(b64_str)
    cipher = Blowfish.new(BLOWFISH_TEXT_KEY, Blowfish.MODE_ECB)
    pt = cipher.decrypt(ct)
    last = pt[-1]
    if 1 <= last <= 8:
        pt = pt[:-last]
    return pt.rstrip(b"\x00").decode("utf-8", errors="replace")


def nacl_box_seal(password: str, client_secret_key: str, server_public_key: str, nonce: str) -> Optional[str]:
    try:
        from nacl.public import Box, PrivateKey, PublicKey
    except ImportError:
        print("[!] pynacl not installed. Install with: pip install pynacl")
        sys.exit(1)

    def add_padding(s: str) -> str:
        return s + '=' * (4 - len(s) % 4) if len(s) % 4 else s

    try:

        raw_private_key = base64.b64decode(add_padding(client_secret_key))
        raw_public_key = base64.b64decode(add_padding(server_public_key))

        my_private_key = PrivateKey(raw_private_key)
        their_public_key = PublicKey(raw_public_key)
        box = Box(my_private_key, their_public_key)

        nonce_bytes = base64.b64decode(add_padding(nonce)) if isinstance(nonce, str) else nonce

        encrypted = box.encrypt(password.encode('utf-8'), nonce_bytes)
        # Extract ciphertext only — matches Java q.z() stripped result: [mac][ciphertext]
        return base64.b64encode(bytes(encrypted.ciphertext)).decode('utf-8')
    except Exception as e:
        print(f"  NaCl encrypt error: {e}")
        return None


def get_uac_url(email: str) -> Optional[dict]:
    portal = "https://uac-portal.cone-x.com/api"

    url = f"{portal}/v1/base-node-query"
    body = gson_dumps(build_envelope("", {"crCode": "", "ctCode": ""}, "", ""))

    headers = {
        "Content-Type": "application/json",
        "User-Agent": f"PhilipsHome/{APP_VERSION}",
    }

    try:
        resp = requests.post(url, data=body.encode("utf-8"), headers=headers, timeout=10, verify=False)
        if resp.status_code == 200:
            data = resp.json()
            if data.get("status") == "ok" and data.get("result"):
                result = data["result"]
                uac_node_url = result.get("uacNodeUrl")
                cr_code = result.get("crCode")
                ct_code = result.get("ctCode")

                if uac_node_url and cr_code and ct_code:
                    # Step 2: Validate account on the correct regional node, using the
                    # SAME crCode/ctCode base-node-query just discovered.
                    acct_url = f"{uac_node_url}/v1/account-node-query"

                    acct_body = gson_dumps(build_envelope("", {
                        "accountType": "email",
                        "username": email,
                        "crCode": cr_code,
                        "ctCode": ct_code,
                    }, cr_code, ct_code))

                    requests.post(acct_url, data=acct_body.encode("utf-8"), headers=headers, timeout=10, verify=False)
                    # Account validation failure is non-fatal — login may still work.
                    return {"uac_node_url": uac_node_url, "crCode": cr_code, "ctCode": ct_code}
                else:
                    print("[!] base-node-query: missing uacNodeUrl/crCode/ctCode in response")
    except Exception as e:
        print(f"[!] base-node-query failed: {e}")

    return None


def get_challenge(uac_base: str, username: str, agent_token: str, cr_code: str, ct_code: str) -> Optional[dict]:
    url = f"{uac_base}/v3/outer-challenge"
    # Wrapped via CloudApiImpl.X0()
    body = gson_dumps(build_envelope("", {
        "username": username,
        "action": "signin",
        "agentName": "rpi",
        "agentToken": agent_token,
    }, cr_code, ct_code))

    headers = {
        "Content-Type": "application/json",
        "User-Agent": f"PhilipsHome/{APP_VERSION}",
    }

    try:
        resp = requests.post(url, data=body.encode("utf-8"), headers=headers, timeout=15, verify=False)
        if resp.status_code == 200:
            data = resp.json()
            if data.get("status") == "ok" and data.get("result"):
                return data["result"]
            print(f"[!] outer-challenge error: {data.get('message', 'Unknown error')}")
        return None
    except Exception as e:
        print(f"[!] outer-challenge failed: {e}")
        return None


def login(uac_base: str, username: str, password: str, agent_token: str, cr_code: str, ct_code: str) -> Optional[dict]:

    challenge = get_challenge(uac_base, username, agent_token, cr_code, ct_code)
    if not challenge:
        print("[!] Failed to get challenge")
        return None

    client_secret_key = challenge.get("clientSecretKey")
    server_pub_key = challenge.get("serverPubKey")

    if not client_secret_key or not server_pub_key:
        print("[!] Missing challenge data")
        return None

    nonce = base64.b64encode(os.urandom(24)).decode('utf-8')
    encrypted_password = nacl_box_seal(password, client_secret_key, server_pub_key, nonce)
    if not encrypted_password:
        print("[!] Failed to encrypt password")
        return None

    url = f"{uac_base}/v1/signin"
    body = gson_dumps(build_envelope("", {
        "username": username,
        "password": encrypted_password,
        "nonce": nonce,
        "agentName": "rpi",
        "agentToken": agent_token,  
        "osName": "android",
        "grantType": "password",
        "scope": "all",
    }, cr_code, ct_code))

    headers = {
        "Content-Type": "application/json",
        "User-Agent": f"PhilipsHome/{APP_VERSION}",
    }

    try:
        resp = requests.post(url, data=body.encode("utf-8"), headers=headers, timeout=15, verify=False)
        if resp.status_code == 200:
            data = resp.json()
            result = data.get("result") or data.get("data")
            if result:
                return result
            print(f"[!] signin error: {data.get('message', data.get('error', 'Unknown error'))}")
        return None
    except Exception as e:
        print(f"[!] signin failed: {e}")
        return None


def build_meta(account: str, cr_code: str, ct_code: str, timezone_offset: int = 288,
               agent_token: str = "rpi-client") -> dict:
    return {
        "account": account,
        "devtype": "Android",
        "version": APP_VERSION,
        "locale": "en_US",
        "localtz": timezone_offset,
        "appVendorCode": "PHL",
        "crCode": cr_code,
        "ctCode": ct_code,
        "appName": "easykey",
        "x-agent-token": agent_token,
    }


def build_envelope(account: str, payload, cr_code: str, ct_code: str, timezone_offset: int = 288,
                    agent_token: str = "rpi-client") -> dict:
    return {"meta": build_meta(account, cr_code, ct_code, timezone_offset, agent_token), "data": payload}


def gson_dumps(obj) -> str:
    return json.dumps(obj, separators=(',', ':'), ensure_ascii=False)


def encrypt_body(body_bytes: bytes) -> str:
    """encryptBody() is CONFIRMED to be plain SHA-256."""
    return hashlib.sha256(body_bytes).hexdigest()


def compute_signature(method: str, path: str, body_bytes: bytes, sign_token_raw: str) -> str:
    timestamp = str(int(time.time() * 1000))

    body_hex = encrypt_body(body_bytes)

    sign_body = f"{method.upper()}\n{path}\n{body_hex}\n"
    sign_body_hex = hashlib.sha256(sign_body.encode("utf-8")).hexdigest()


    string_to_sign = "\n".join(["HMAC-SHA256", timestamp, sign_body_hex])

    signature = hmac.new(
        sign_token_raw.encode("utf-8"),
        string_to_sign.encode("utf-8"),
        hashlib.sha256
    ).digest()

    signature_base64 = base64.urlsafe_b64encode(signature).decode("utf-8").rstrip("=")

    x_uac_signature = f"UAC1-HMAC-SHA256;{timestamp};{signature_base64}"

    return x_uac_signature


def call_device_list(tokens: dict, uac_base: str, email: str, agent_token: str,
                      cr_code: str, ct_code: str) -> Optional[dict]:
    access_token_raw = tokens["accessToken"]
    sign_token_raw = tokens["signToken"]

    envelope = build_envelope(email, {}, cr_code, ct_code, timezone_offset=288, agent_token=agent_token)
    body_json = gson_dumps(envelope)


    body_bytes: bytes = body_json.encode("utf-8")

    endpoint = "/v3/device-list"
    url = f"{uac_base}{endpoint}"
    signed_path = urllib.parse.urlparse(url).path

    x_uac_signature = compute_signature(
        "POST", signed_path, body_bytes, sign_token_raw
    )

    headers = {
        "Authorization": f"Bearer {access_token_raw}",
        "X-UAC-Signature": x_uac_signature,
        "Content-Type": "application/json",
        "User-Agent": f"PhilipsHome/{APP_VERSION}",
    }

    try:
        # Pass body_bytes directly (not body_json str) to avoid requests internal encoding
        resp = requests.post(url, data=body_bytes, headers=headers, timeout=15, verify=False)
        if resp.status_code == 200:
            data = resp.json()
            if data.get("status") == "ok":
                return data.get("result")
            print(f"[!] device-list error: {data.get('message', 'Unknown error')}")
        else:
            print(f"[!] device-list HTTP {resp.status_code}: {resp.text[:300]}")
        return None
    except Exception as e:
        print(f"[!] device-list failed: {e}")
        return None


def get_lock_gateway_url(device_list_result: dict, device_id: str) -> Optional[str]:
    dev_generals = device_list_result.get("devGenerals", [])
    device_type = None
    master_id = None
    for dg in dev_generals:
        if dg.get("deviceId") == device_id:
            device_type = dg.get("deviceType")
            master_id = dg.get("master")
            break
    if not master_id:
        return None

    for dg in dev_generals:
        if dg.get("deviceId") == master_id:
            try:
                context = json.loads(dg.get("context") or "{}")
                sub_dev_configs = context.get("config", {}).get("subDevConfigs", {})
                return sub_dev_configs.get(f"{device_type}.appGatewayUrl")
            except (json.JSONDecodeError, AttributeError):
                return None
    return None


def call_dev_detail(tokens: dict, gateway_base: str, email: str, agent_token: str,
                     cr_code: str, ct_code: str, device_id: str) -> Optional[list]:

    access_token_raw = tokens["accessToken"]
    sign_token_raw = tokens["signToken"]

    envelope = build_envelope(
        email, {"devs": [{"deviceid": device_id, "isshare": 0}]},
        cr_code, ct_code, timezone_offset=288, agent_token=agent_token,
    )
    body_json = gson_dumps(envelope)
    body_bytes: bytes = body_json.encode("utf-8")

    endpoint = "/v3/dev/detail"
    url = f"{gateway_base}{endpoint}"
    signed_path = urllib.parse.urlparse(url).path

    x_uac_signature = compute_signature("POST", signed_path, body_bytes, sign_token_raw)

    headers = {
        "Authorization": f"Bearer {access_token_raw}",
        "X-UAC-Signature": x_uac_signature,
        "Content-Type": "application/json",
        "User-Agent": f"PhilipsHome/{APP_VERSION}",
    }

    try:
        resp = requests.post(url, data=body_bytes, headers=headers, timeout=15, verify=False)
        if resp.status_code == 200:
            data = resp.json()
            if data.get("status") == "ok":
                return data.get("result")
            print(f"[!] dev/detail error: {data.get('message', 'Unknown error')}")
        else:
            print(f"[!] dev/detail HTTP {resp.status_code}: {resp.text[:300]}")
        return None
    except Exception as e:
        print(f"[!] dev/detail failed: {e}")
        return None


def extract_key_material(dev_detail_result: list, device_id: str) -> Optional[dict]:
    if not isinstance(dev_detail_result, list):
        return None

    for entry in dev_detail_result:
        if entry.get("deviceid") != device_id:
            continue
        extend = entry.get("extend", {})
        p1_raw = extend.get("password1")
        p2_raw = extend.get("password2")
        if not p1_raw and not p2_raw:
            continue
        return {
            "password1": decrypt_text(p1_raw),
            "password2": decrypt_text(p2_raw),
            "systemId": extend.get("systemId"),
        }

    return None


def main():
    ap = argparse.ArgumentParser(
        description="Alfred/Philips Lock — Login and get password1/password2"
    )
    ap.add_argument("--email", help="Account email")
    ap.add_argument("--password", help="Account password")
    ap.add_argument("--device-id", required=True, help="Lock device ID (deviceId from /v3/device-list)")
    ap.add_argument("--agent-token", default="rpi-client-install-id",
                     help="Client phone installation ID for x-agent-token/agentToken (default: rpi-client-install-id)")
    ap.add_argument("--env", metavar="PATH",
                     help="write LOCK_KEY and LOCK_SYSTEM_ID to this .env file instead of (or in "
                          "addition to) printing them")
    args = ap.parse_args()

    if not args.email or not args.password:
        print("\n[!] Need --email and --password for login")
        print("\nUsage:")
        print("  python3 get_lock_key.py --email user@mail.com --password pass --device-id <your-lock-device-id>")
        sys.exit(1)

    node_info = get_uac_url(args.email)
    if not node_info:
        print("\n[!] Failed to get UAC URL. Cannot proceed.")
        sys.exit(1)

    uac_base = node_info["uac_node_url"]
    cr_code = node_info["crCode"]
    ct_code = node_info["ctCode"]

    tokens = login(uac_base, args.email, args.password, args.agent_token, cr_code, ct_code)
    if not tokens:
        print("\n[!] Login failed. Check your credentials.")
        sys.exit(1)

    device_list = call_device_list(tokens, uac_base, args.email, args.agent_token, cr_code, ct_code)
    if not device_list:
        print("\n[!] Could not get device list.")
        sys.exit(1)

    gateway_base = get_lock_gateway_url(device_list, args.device_id)
    if not gateway_base:
        print(f"\n[!] Could not find gateway URL for device {args.device_id} in device-list response.")
        sys.exit(1)

    dev_detail = call_dev_detail(tokens, gateway_base, args.email, args.agent_token, cr_code, ct_code, args.device_id)
    if not dev_detail:
        print("\n[!] Could not get device detail.")
        sys.exit(1)

    result = extract_key_material(dev_detail, args.device_id)
    if not result:
        print("\n[!] dev/detail response did not contain password1/password2 for this device-id.")
        sys.exit(1)

    print(f"password1: {result['password1']}")
    print(f"password2: {result['password2']}")
    print(f"systemId: {result['systemId']}")
    print(f"Full AES Key: {result['password1']}{result['password2']}")

    if args.env:
        write_env(args.env, result['password1'] + result['password2'], result['systemId'])
        print(f"\n[+] wrote LOCK_KEY and LOCK_SYSTEM_ID to {args.env}")


def write_env(path: str, lock_key: str, system_id: str) -> None:
    """
    Write/update LOCK_KEY and LOCK_SYSTEM_ID in a .env file, preserving any other
    existing lines (e.g. DEVID/BTMAC) and overwriting prior values for these two keys.
    """
    lines = []
    if os.path.exists(path):
        with open(path) as f:
            lines = f.read().splitlines()

    updates = {"LOCK_KEY": lock_key, "LOCK_SYSTEM_ID": system_id}
    seen = set()
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        name = stripped.split("=", 1)[0]
        if name in updates:
            lines[i] = f"{name}={updates[name]}"
            seen.add(name)

    for name, value in updates.items():
        if name not in seen:
            lines.append(f"{name}={value}")

    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()