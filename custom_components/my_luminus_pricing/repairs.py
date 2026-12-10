"""Repairs platform for My Luminus Pricing."""

from __future__ import annotations

from homeassistant.components.repairs import RepairsFlow
from homeassistant.core import HomeAssistant

from .config_flow import LuminusRepairFlow
from .const import DOMAIN


async def async_create_fix_flow(
    hass: HomeAssistant,
    issue_id: str,
    data: dict | None,
) -> RepairsFlow:
    """Create a fix flow for the session_expired repair issue."""
    entry = next(
        (e for e in hass.config_entries.async_entries(DOMAIN)),
        None,
    )
    return LuminusRepairFlow(entry)
