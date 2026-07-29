"""Coordinator: advert callback, dedupe, dispatch to entities."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import (
    BluetoothCallbackMatcher,
    BluetoothChange,
    BluetoothScanningMode,
    BluetoothServiceInfoBleak,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .bluetooth_client import LockGattClient
from .const import (
    COMPANY_ID,
    CONF_LOCK_KEY,
    CONF_MAC,
    CONF_SYSTEM_ID,
    DEDUPE_PRUNE_AGE,
    DEDUPE_PRUNE_INTERVAL,
    DEDUPE_WINDOW,
    SIGNAL_ADVERT,
)
from .protocol import aes_ecb_decrypt, interpret, parse_mfg

_LOGGER = logging.getLogger(__name__)


class PhilipsEasyKeyCoordinator:
    """Owns the passive advert callback + GATT client for one config entry."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self._key = bytes.fromhex(entry.data[CONF_LOCK_KEY])
        self._system_id = bytes.fromhex(entry.data[CONF_SYSTEM_ID])
        self._mac = entry.data[CONF_MAC].upper()
        self._signal = SIGNAL_ADVERT.format(entry_id=entry.entry_id)
        self._gatt = LockGattClient(hass, self._mac, self._key, self._system_id)
        self._unsub: Any | None = None
        # serialize GATT sessions — one connection to the lock at a time.
        self._action_lock = asyncio.Lock()
        # dedupe: (sequence, cipher_bytes) -> last-seen monotonic time
        self._seen: dict[tuple[int, bytes], float] = {}
        self._last_prune = time.monotonic()

    @property
    def mac(self) -> str:
        return self._mac

    @property
    def signal(self) -> str:
        return self._signal

    async def async_start(self) -> None:
        self._unsub = bluetooth.async_register_callback(
            self.hass,
            self._advert_cb,
            BluetoothCallbackMatcher(manufacturer_id=COMPANY_ID),
            BluetoothScanningMode.PASSIVE,
        )
        _LOGGER.debug(
            "philips_easykey: registered advert callback (mac=%s)", self._mac
        )

    @callback
    def async_stop(self) -> None:
        if self._unsub is not None:
            self._unsub()
            self._unsub = None

    async def async_perform(self, action: int) -> None:
        async with self._action_lock:
            await self._gatt.perform_action(action)

    @callback
    def _advert_cb(
        self,
        service_info: BluetoothServiceInfoBleak,
        _change: BluetoothChange,
    ) -> None:
        address = service_info.address
        # We know our lock's MAC from config — ignore every other device
        # advertising the same company id (e.g. a neighbour's identical lock).
        if address != self._mac:
            return

        mfg = service_info.manufacturer_data.get(COMPANY_ID)
        if mfg is None:
            return
        rec = parse_mfg(bytes(mfg))
        if not rec or rec["kind"] != "EVENT":
            return

        self._prune_seen()
        dedupe_key = (rec["sequence"], bytes(rec["cipher"]))
        now = time.monotonic()
        last = self._seen.get(dedupe_key)
        if last is not None and (now - last) < DEDUPE_WINDOW:
            return
        self._seen[dedupe_key] = now

        try:
            plain = aes_ecb_decrypt(rec["cipher"], self._key)
        except Exception as err:  # noqa: BLE001 — decrypt is opaque
            _LOGGER.debug("decrypt failed: %s", err)
            return

        decoded = interpret(plain)
        _LOGGER.debug(
            "advert decoded from %s (rssi=%s): %s",
            address,
            service_info.rssi,
            decoded,
        )
        async_dispatcher_send(
            self.hass,
            self._signal,
            decoded,
            address,
            service_info.rssi,
        )

    def _prune_seen(self) -> None:
        now = time.monotonic()
        if now - self._last_prune < DEDUPE_PRUNE_INTERVAL:
            return
        self._last_prune = now
        cutoff = now - DEDUPE_PRUNE_AGE
        self._seen = {k: t for k, t in self._seen.items() if t >= cutoff}
