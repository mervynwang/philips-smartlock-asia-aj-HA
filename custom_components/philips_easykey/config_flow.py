"""Config flow for Philips EasyKey."""

from __future__ import annotations

import re
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from .const import (
    CONF_LOCK_KEY,
    CONF_MAC,
    CONF_NAME,
    CONF_SYSTEM_ID,
    DOMAIN,
)

_KEY_RE = re.compile(r"^[0-9a-fA-F]{32}$")
_SYSTEM_ID_RE = re.compile(r"^[0-9a-fA-F]+$")
_MAC_RE = re.compile(r"^[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}$")


def _schema(defaults: dict[str, Any] | None = None) -> vol.Schema:
    d = defaults or {}
    return vol.Schema(
        {
            vol.Required(CONF_LOCK_KEY, default=d.get(CONF_LOCK_KEY, "")): str,
            vol.Required(CONF_SYSTEM_ID, default=d.get(CONF_SYSTEM_ID, "")): str,
            vol.Required(CONF_MAC, default=d.get(CONF_MAC, "")): str,
            vol.Optional(
                CONF_NAME, default=d.get(CONF_NAME, "Philips EasyKey")
            ): str,
        }
    )


class PhilipsEasyKeyConfigFlow(ConfigFlow, domain=DOMAIN):
    """Single-step config flow."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            key = user_input[CONF_LOCK_KEY].strip()
            system_id = user_input[CONF_SYSTEM_ID].strip()
            mac = user_input[CONF_MAC].strip().upper()
            name = user_input.get(CONF_NAME, "Philips EasyKey").strip() or "Philips EasyKey"

            if not _KEY_RE.match(key):
                errors[CONF_LOCK_KEY] = "invalid_key"
            if not (
                _SYSTEM_ID_RE.match(system_id)
                and len(system_id) % 2 == 0
                and 0 < len(system_id) <= 32
            ):
                errors[CONF_SYSTEM_ID] = "invalid_system_id"
            if not _MAC_RE.match(mac):
                errors[CONF_MAC] = "invalid_mac"

            if not errors:
                await self.async_set_unique_id(mac)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=name,
                    data={
                        CONF_LOCK_KEY: key,
                        CONF_SYSTEM_ID: system_id,
                        CONF_MAC: mac,
                        CONF_NAME: name,
                    },
                )

        return self.async_show_form(
            step_id="user",
            data_schema=_schema(user_input),
            errors=errors,
        )
