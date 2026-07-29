"""Event entity: fires once per decoded advert with structured attributes."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.event import EventEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_NAME, DOMAIN, EVENT_TYPE, MANUFACTURER, MODEL
from .coordinator import PhilipsEasyKeyCoordinator

_LOGGER = logging.getLogger(__name__)

_UNKNOWN_EVENT = "UNKNOWN"
_EVENT_TYPES = sorted({*EVENT_TYPE.values(), _UNKNOWN_EVENT})


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: PhilipsEasyKeyCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([PhilipsEasyKeyActivity(coordinator, entry)])


class PhilipsEasyKeyActivity(EventEntity):
    """Fires per decoded advert; carries method/location/counter in attrs."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "activity"
    _attr_event_types = _EVENT_TYPES

    def __init__(
        self,
        coordinator: PhilipsEasyKeyCoordinator,
        entry: ConfigEntry,
    ) -> None:
        self._coordinator = coordinator
        self._attr_unique_id = f"{entry.entry_id}_activity"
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

    @callback
    def _handle_advert(
        self, decoded: dict[str, Any], address: str, rssi: int
    ) -> None:
        event_type = decoded.get("event_type") or _UNKNOWN_EVENT
        self._trigger_event(
            event_type,
            {
                "event_code": decoded.get("event_code"),
                "method": decoded.get("method"),
                "method_code": decoded.get("method_code"),
                "location": decoded.get("location"),
                "counter": decoded.get("counter"),
                "param": decoded.get("param"),
                "address": address,
                "rssi": rssi,
            },
        )
        self.async_write_ha_state()
