"""Lock entity: state comes from adverts, actions go through the GATT client."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.lock import LockEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_call_later

from .const import (
    ACTION_LOCK,
    ACTION_UNLOCK,
    CONF_NAME,
    DOMAIN,
    MANUFACTURER,
    MODEL,
    UNLOCK_CONFIRM_TIMEOUT,
)
from .coordinator import PhilipsEasyKeyCoordinator

_LOGGER = logging.getLogger(__name__)

_LOCKED_EVENTS = frozenset({"LOCK", "INSIDE_LOCK_ON"})
_UNLOCKED_EVENTS = frozenset({"UNLOCK", "INSIDE_LOCK_OFF"})


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: PhilipsEasyKeyCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([PhilipsEasyKeyLock(coordinator, entry)])


class PhilipsEasyKeyLock(LockEntity):
    """A HA lock backed by advert-driven state + GATT actions."""

    _attr_has_entity_name = True
    _attr_name = None  # use the device name
    _attr_should_poll = False

    def __init__(
        self,
        coordinator: PhilipsEasyKeyCoordinator,
        entry: ConfigEntry,
    ) -> None:
        self._coordinator = coordinator
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_lock"
        self._clear_optimistic_cancel: CALLBACK_TYPE | None = None
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            connections={(CONNECTION_BLUETOOTH, coordinator.mac)},
            manufacturer=MANUFACTURER,
            model=MODEL,
            name=entry.data.get(CONF_NAME, "Philips EasyKey"),
        )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, self._coordinator.signal, self._handle_advert
            )
        )
        self.async_on_remove(self._cancel_optimistic)

    @callback
    def _handle_advert(
        self, decoded: dict[str, Any], _address: str, _rssi: int
    ) -> None:
        event_type = decoded.get("event_type")
        changed = False
        if event_type in _LOCKED_EVENTS:
            self._attr_is_locked = True
            changed = True
        elif event_type in _UNLOCKED_EVENTS:
            self._attr_is_locked = False
            changed = True

        if not changed:
            # Event that doesn't affect lock state (e.g. INFRARED_ON) and no
            # pending optimistic transition — nothing to write.
            if not (self._attr_is_locking or self._attr_is_unlocking):
                return
            self.async_write_ha_state()
            return

        self._attr_is_locking = False
        self._attr_is_unlocking = False
        self._cancel_optimistic()
        self.async_write_ha_state()

    async def async_lock(self, **_kwargs: Any) -> None:
        await self._perform(ACTION_LOCK)

    async def async_unlock(self, **_kwargs: Any) -> None:
        await self._perform(ACTION_UNLOCK)

    async def _perform(self, action: int) -> None:
        if action == ACTION_LOCK:
            self._attr_is_locking = True
            self._attr_is_unlocking = False
        else:
            self._attr_is_unlocking = True
            self._attr_is_locking = False
        self.async_write_ha_state()
        self._arm_optimistic_clear()

        try:
            await self._coordinator.async_perform(action)
        except Exception:
            self._attr_is_locking = False
            self._attr_is_unlocking = False
            self._cancel_optimistic()
            self.async_write_ha_state()
            raise

    @callback
    def _arm_optimistic_clear(self) -> None:
        self._cancel_optimistic()
        self._clear_optimistic_cancel = async_call_later(
            self.hass, UNLOCK_CONFIRM_TIMEOUT, self._optimistic_timeout
        )

    @callback
    def _cancel_optimistic(self) -> None:
        if self._clear_optimistic_cancel is not None:
            self._clear_optimistic_cancel()
            self._clear_optimistic_cancel = None

    @callback
    def _optimistic_timeout(self, _now: Any) -> None:
        self._clear_optimistic_cancel = None
        if self._attr_is_locking or self._attr_is_unlocking:
            _LOGGER.debug(
                "no confirming advert within %ss; clearing optimistic flag",
                UNLOCK_CONFIRM_TIMEOUT,
            )
        self._attr_is_locking = False
        self._attr_is_unlocking = False
        self.async_write_ha_state()
