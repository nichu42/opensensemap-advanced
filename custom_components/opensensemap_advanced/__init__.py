# Copyright (c) 2026 nichu42 <nichu42@42bit.email> and contributors
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

"""The openSenseMap Advanced integration."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
import json
import math
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later, async_track_state_change_event

from .const import (
    CONF_PUSH_INTERVAL,
    CONF_STATION_ID,
    DEFAULT_PUSH_INTERVAL,
    DOMAIN,
    LOGGER,
    MIN_PUSH_INTERVAL,
    USER_AGENT,
)
from .coordinator import OpenSenseMapCoordinator
from .units import convert_measurement

PLATFORMS: list[Platform] = [Platform.SENSOR]


@dataclass
class OpenSenseMapRuntimeData:
    """Runtime data for the openSenseMap Advanced integration."""

    coordinator: OpenSenseMapCoordinator | None = None
    push_manager: OpenSenseMapPushManager | None = None


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry[OpenSenseMapRuntimeData]
) -> bool:
    """Set up openSenseMap Advanced from a config entry."""
    station_id = entry.data[CONF_STATION_ID]
    options = entry.options

    pull_enabled = options.get("pull_enabled", entry.data.get("pull_enabled", True))
    push_enabled = options.get("push_enabled", entry.data.get("push_enabled", False))

    coordinator = None
    if pull_enabled:
        coordinator = OpenSenseMapCoordinator(hass, entry)
        await coordinator.async_config_entry_first_refresh()

    push_manager = None
    if push_enabled:
        api_key = options.get("api_key", entry.data.get("api_key", ""))
        mappings_str = options.get("push_mappings_json", entry.data.get("push_mappings_json", "{}"))
        try:
            mappings = json.loads(mappings_str)
        except json.JSONDecodeError:
            mappings = {}

        if api_key and mappings:
            sensor_units: dict[str, str] = {}
            if coordinator is not None and coordinator.data is not None:
                for sid, sensor_data in coordinator.data.sensors.items():
                    if sensor_data.unit:
                        sensor_units[sid] = sensor_data.unit
            units_str = options.get(
                "push_sensor_units_json",
                entry.data.get("push_sensor_units_json", "{}"),
            )
            try:
                stored_units = json.loads(units_str)
                if isinstance(stored_units, dict):
                    sensor_units.update(
                        {
                            str(k): str(v).strip()
                            for k, v in stored_units.items()
                            if isinstance(v, str) and v.strip()
                        }
                    )
            except json.JSONDecodeError:
                pass

            push_interval = options.get(CONF_PUSH_INTERVAL, DEFAULT_PUSH_INTERVAL)
            push_manager = OpenSenseMapPushManager(
                hass,
                entry,
                station_id,
                api_key,
                mappings,
                push_interval,
                sensor_units=sensor_units,
            )
            push_manager.start()

    entry.runtime_data = OpenSenseMapRuntimeData(
        coordinator=coordinator, push_manager=push_manager
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Listen to options flow updates
    entry.async_on_unload(entry.add_update_listener(async_update_options))

    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: ConfigEntry[OpenSenseMapRuntimeData]
) -> bool:
    """Unload a config entry."""
    # Stop push manager listeners if active
    if entry.runtime_data.push_manager:
        entry.runtime_data.push_manager.stop()

    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_update_options(
    hass: HomeAssistant, entry: ConfigEntry[OpenSenseMapRuntimeData]
) -> None:
    """Handle options updates by reloading the integration."""
    LOGGER.info("Options updated, reloading openSenseMap Advanced integration")
    await hass.config_entries.async_reload(entry.entry_id)


class OpenSenseMapPushManager:
    """Manages batching and pushing local Home Assistant sensor states to openSenseMap API."""

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ConfigEntry,
        station_id: str,
        api_key: str,
        mappings: dict[str, str],
        push_interval: int,
        sensor_units: dict[str, str] | None = None,
    ) -> None:
        """Initialize the push manager."""
        self._hass = hass
        self._config_entry = config_entry
        self._station_id = station_id
        self._api_key = api_key
        self._mappings = mappings  # dict of ha_entity_id -> opensensemap_sensor_id
        self._sensor_units: dict[str, str] = dict(sensor_units) if sensor_units else {}
        self._push_interval = max(MIN_PUSH_INTERVAL, int(push_interval))

        self._buffer: dict[str, float] = {}
        self._unsub_listeners: list[Any] = []
        self._unsub_push: Any = None
        self._last_push_time: float | None = None
        self._last_push_failed: bool = False
        self._logged_conversions: set[tuple[str, str]] = set()
        self._logged_unit_warnings: set[tuple[str, str]] = set()

    def start(self) -> None:
        """Start listening to state changes on mapped entities and seed an initial push."""
        self.stop()
        LOGGER.info(
            "Starting openSenseMap push exporter for station %s with %d entity mappings",
            self._station_id,
            len(self._mappings),
        )

        for entity_id in self._mappings:
            unsub = async_track_state_change_event(
                self._hass, entity_id, self._handle_state_change
            )
            self._unsub_listeners.append(unsub)

        # Seed the buffer from current entity states so slow-changing sensors
        # are uploaded promptly after Home Assistant starts or reloads.
        states = getattr(self._hass, "states", None)
        if states is not None:
            for entity_id in self._mappings:
                current_state = states.get(entity_id)
                if current_state is not None:
                    self._buffer_state(entity_id, current_state)
            if self._buffer:
                self._schedule_push()

    def stop(self) -> None:
        """Stop listening and clear schedules."""
        if self._unsub_push:
            self._unsub_push()
            self._unsub_push = None

        for unsub in self._unsub_listeners:
            unsub()
        self._unsub_listeners.clear()
        self._buffer.clear()
        self._logged_conversions.clear()
        self._logged_unit_warnings.clear()
        self._last_push_time = None

    def _buffer_state(self, entity_id: str, state: Any) -> bool:
        """Parse, convert if needed, and buffer a numeric entity state."""
        if not entity_id or not state or state.state in ("unavailable", "unknown"):
            return False

        try:
            value = float(state.state)
        except (TypeError, ValueError):
            # Skip if the state is not a parseable number
            return False

        if not math.isfinite(value):
            return False

        sensor_id = self._mappings.get(entity_id)
        if not sensor_id:
            return False

        attrs = getattr(state, "attributes", None)
        source_unit = (
            attrs.get("unit_of_measurement") if isinstance(attrs, Mapping) else None
        )
        target_unit = self._sensor_units.get(sensor_id)

        result = convert_measurement(value, source_unit, target_unit)
        key = (entity_id, sensor_id)
        if result.status == "converted" and key not in self._logged_conversions:
            LOGGER.info(
                "Converting push values for %s from '%s' to '%s' (senseBox sensor %s)",
                entity_id,
                result.source_unit,
                result.target_unit,
                sensor_id,
            )
            self._logged_conversions.add(key)
        elif result.status == "incompatible" and key not in self._logged_unit_warnings:
            LOGGER.warning(
                "Unit mismatch for %s ('%s') -> senseBox sensor %s ('%s'): "
                "cannot convert automatically, uploading raw value",
                entity_id,
                result.source_unit,
                sensor_id,
                result.target_unit,
            )
            self._logged_unit_warnings.add(key)

        self._buffer[sensor_id] = result.value
        return True

    def _schedule_push(self) -> None:
        """Schedule a batched push respecting the minimum push interval."""
        if self._unsub_push:
            return

        if self._last_push_time is None:
            delay = 5.0
        else:
            now = asyncio.get_running_loop().time()
            elapsed = now - self._last_push_time
            delay = max(5.0, float(self._push_interval) - elapsed)
        self._unsub_push = async_call_later(self._hass, delay, self._async_push_data)

    @callback
    def _handle_state_change(self, event: Event) -> None:
        """Process a state change event, buffering the new numeric value."""
        entity_id = event.data.get("entity_id")
        new_state = event.data.get("new_state")

        if self._buffer_state(entity_id, new_state):
            self._schedule_push()

    async def _async_push_data(self, *_: Any) -> None:
        """Send all buffered measurements in a single POST request."""
        self._unsub_push = None
        self._last_push_time = asyncio.get_running_loop().time()
        if not self._buffer:
            return

        payload = dict(self._buffer)
        self._buffer.clear()

        url = f"https://api.opensensemap.org/boxes/{self._station_id}/data"
        headers = {
            "Authorization": self._api_key,
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
        }
        session = async_get_clientsession(self._hass)

        LOGGER.debug("Pushing measurements to openSenseMap: %s", payload)

        try:
            async with session.post(
                url, json=payload, headers=headers, timeout=aiohttp.ClientTimeout(total=10)
            ) as response:
                if response.status in (200, 201):
                    LOGGER.info(
                        "Successfully uploaded %d measurements to openSenseMap station %s",
                        len(payload),
                        self._station_id,
                    )
                    if self._last_push_failed:
                        self._fire_logbook_entry("Push connection restored. Successfully uploaded measurements.")
                        self._last_push_failed = False
                else:
                    text = (await response.text())[:200]
                    LOGGER.error(
                        "Error uploading data (HTTP %d): %s",
                        response.status,
                        text,
                    )
                    if not self._last_push_failed:
                        self._fire_logbook_entry(f"Error uploading measurements (HTTP {response.status}): {text}")
                    self._last_push_failed = True
        except Exception as err:
            LOGGER.error("Failed to push data to openSenseMap API: %s", err)
            if not self._last_push_failed:
                self._fire_logbook_entry(f"Failed to push data to openSenseMap API: {err}")
            self._last_push_failed = True

    def _fire_logbook_entry(self, message: str) -> None:
        """Fire a logbook entry event associated with the push exporter."""
        try:
            entity_reg = er.async_get(self._hass)
            entries = er.async_entries_for_config_entry(entity_reg, self._config_entry.entry_id)
            entity_id = next((e.entity_id for e in entries), None)

            event_data = {
                "name": f"senseBox Exporter ({self._station_id})",
                "message": message,
                "domain": DOMAIN,
            }
            if entity_id:
                event_data["entity_id"] = entity_id

            self._hass.bus.async_fire("logbook_entry", event_data)
        except Exception as err:
            LOGGER.warning("Failed to fire logbook entry for push exporter: %s", err)
