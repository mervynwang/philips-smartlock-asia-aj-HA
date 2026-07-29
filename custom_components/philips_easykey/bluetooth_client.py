"""Active GATT client for the Philips EasyKey lock.

Encapsulates the auth handshake + action write from
``../../unlock_lock.py:118-203`` and uses Home Assistant's Bluetooth
stack for device lookup, so ESPHome bluetooth-proxy also works.
"""

from __future__ import annotations

import asyncio
import logging

from bleak import BleakClient
from bleak_retry_connector import establish_connection
from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .const import (
    CMD_ACTION,
    CMD_AUTH_REPORT,
    NOTIFY_UUID,
    WRITE_UUID,
)
from .protocol import (
    aes_ecb_decrypt,
    build_action_payload,
    build_auth_frame,
    build_frame,
)

_LOGGER = logging.getLogger(__name__)


class LockGattClient:
    """One-shot connect/auth/act/disconnect wrapper around the lock's GATT."""

    def __init__(
        self,
        hass: HomeAssistant,
        mac: str,
        auth_key: bytes,
        system_id: bytes,
    ) -> None:
        self._hass = hass
        self._mac = mac
        # auth_key = password1 (12B) ‖ password2 (4B), used for the cmd=0x01
        # handshake and to decrypt the cmd=0x08 report.
        self._auth_key = auth_key
        # password1, used with the session token to build the active key.
        self._pw1 = auth_key[:12]
        self._system_id = system_id

    async def perform_action(self, action: int) -> None:
        """Connect, auth, send lock/unlock action, disconnect. Raises on failure."""
        ble_device = bluetooth.async_ble_device_from_address(
            self._hass, self._mac, connectable=True
        )
        if ble_device is None:
            raise HomeAssistantError(
                f"Lock {self._mac} is not currently visible over BLE"
            )

        client = await establish_connection(
            BleakClient,
            ble_device,
            name=f"philips_easykey_{self._mac}",
            max_attempts=3,
        )
        try:
            await self._run_session(client, action)
        finally:
            with _suppress_disconnect_errors():
                await client.disconnect()

    async def _run_session(self, client: BleakClient, action: int) -> None:
        notify_queue: asyncio.Queue[bytes] = asyncio.Queue()

        def on_notify(_sender: int, data: bytearray) -> None:
            notify_queue.put_nowait(bytes(data))

        await client.start_notify(NOTIFY_UUID, on_notify)

        # Step 1 — auth (cmd=0x01, encrypted with password1‖password2).
        auth_frame = build_auth_frame(
            seq=1, auth_key=self._auth_key, system_id=self._system_id
        )
        await client.write_gatt_char(WRITE_UUID, auth_frame, response=True)

        try:
            report = await _wait_for_cmd(notify_queue, CMD_AUTH_REPORT, timeout=5.0)
        except asyncio.TimeoutError as err:
            raise HomeAssistantError(
                "Lock did not respond to auth (cmd=0x08). "
                "Check the LOCK_KEY and system_id."
            ) from err

        cipher = report[4:20]
        plain = aes_ecb_decrypt(cipher, self._auth_key)
        session_token = plain[1:5]
        active_key = self._pw1 + session_token
        _LOGGER.debug("session token acquired: %s", session_token.hex())

        # Step 2 — action (cmd=0x02, encrypted with active key).
        payload = build_action_payload(action)
        cmd_frame = build_frame(CMD_ACTION, payload, seq=2, key16=active_key)
        await client.write_gatt_char(WRITE_UUID, cmd_frame, response=True)

        try:
            await _wait_for_cmd(notify_queue, CMD_ACTION, timeout=5.0)
        except asyncio.TimeoutError:
            # The motor may still have triggered — the lock is fire-and-forget
            # once the frame is accepted. Log and continue; the confirming
            # advert (if any) will update state via the passive path.
            _LOGGER.warning(
                "No cmd=0x02 echo from lock; assuming action queued"
            )


async def _wait_for_cmd(
    queue: asyncio.Queue[bytes], cmd: int, timeout: float
) -> bytes:
    """Drain the notify queue until a 20-byte frame with matching cmd byte."""
    loop = asyncio.get_event_loop()
    deadline = loop.time() + timeout
    while True:
        remaining = deadline - loop.time()
        if remaining <= 0:
            raise asyncio.TimeoutError
        frame = await asyncio.wait_for(queue.get(), timeout=remaining)
        if len(frame) >= 4 and frame[3] == cmd:
            return frame


class _suppress_disconnect_errors:
    """Best-effort disconnect — swallow anything that comes out."""

    def __enter__(self) -> None:
        return None

    def __exit__(self, exc_type, exc, tb) -> bool:
        if exc is not None:
            _LOGGER.debug("ignoring disconnect error: %s", exc)
        return True
