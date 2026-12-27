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

"""Data update coordinator for the openSenseMap Advanced integration."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta
import json
import math
import socket
from typing import TYPE_CHECKING, override

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .aqi import (
    compute_aqi,
    find_pm_values,
)
from .const import (
    CONF_AQI_ENABLED,
    CONF_AQI_SYSTEM,
    CONF_RETAIN_STATE,
    CONF_SCAN_INTERVAL,
    CONF_STATION_ID,
    DEFAULT_AQI_ENABLED,
    DEFAULT_AQI_SYSTEM,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    LOGGER,
    MIN_SCAN_INTERVAL,
    USER_AGENT,
)

if TYPE_CHECKING:
    from . import OpenSenseMapRuntimeData

OpenSenseMapConfigEntry = ConfigEntry["OpenSenseMapRuntimeData"]


@dataclass
class OpenSenseMapSensorData:
    """Data for a single sensor of an openSenseMap station."""

    id: str
    title: str
    unit: str
    sensor_type: str
    value: float | None
    created_at: datetime | None


@dataclass
class OpenSenseMapAqiData:
    """Locally computed Air Quality Index for a station (InstantCast)."""

    value: float | None  # Numeric index (None for qualitative EU EAQI bands)
    label: str  # e.g. "Good", "Moderate"
    color_hex: str  # e.g. "#00E400"
    system: str  # AQI system code, e.g. "US_EPA"
    pm25_value: float | None
    pm10_value: float | None


@dataclass
class OpenSenseMapStationData:
    """Structure representing a complete openSenseMap station state."""

    name: str
    station_id: str
    exposure: str | None
    model: str | None
    coordinates: list[float] | None
    sensors: dict[str, OpenSenseMapSensorData]  # Map of sensor_id -> OpenSenseMapSensorData
    aqi: OpenSenseMapAqiData | None = None
    status: str | None = None
    description: str | None = None
    grouptag: list[str] | None = None
    website: str | None = None
    elevation: float | None = None
    created_at: datetime | None = None


class OpenSenseMapCoordinator(DataUpdateCoordinator[OpenSenseMapStationData]):
    """Coordinator to manage data updates for an openSenseMap station."""

    config_entry: OpenSenseMapConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: OpenSenseMapConfigEntry,
    ) -> None:
        """Initialize the coordinator."""
        self.station_id = config_entry.data[CONF_STATION_ID]
        self.last_known_data: OpenSenseMapStationData | None = None
        self.last_update_success_time: datetime | None = None
        self._last_update_failed: bool = False
        self._last_device_meta: tuple[str, str | None] | None = None

        scan_interval = max(
            MIN_SCAN_INTERVAL,
            config_entry.options.get(
                CONF_SCAN_INTERVAL,
                config_entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
            ),
        )
        super().__init__(
            hass,
            LOGGER,
            config_entry=config_entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=scan_interval),
        )

    @override
    async def _async_update_data(self) -> OpenSenseMapStationData:
        """Fetch the latest station measurements from openSenseMap API."""
        url = f"https://api.opensensemap.org/boxes/{self.station_id}"
        session = async_get_clientsession(self.hass)

        try:
            async with session.get(
                url,
                headers={"User-Agent": USER_AGENT},
                timeout=aiohttp.ClientTimeout(total=10),
            ) as response:
                if response.status == 404:
                    raise UpdateFailed(f"openSenseMap station {self.station_id} not found")
                if response.status != 200:
                    raise aiohttp.ClientError(
                        f"HTTP {response.status} fetching station data"
                    )
                data = await response.json()

        except (
            asyncio.TimeoutError,
            aiohttp.ClientError,
            socket.gaierror,
            json.JSONDecodeError,
            ValueError,
        ) as err:
            # Fallback to last known states if retain_state option is enabled
            retain_state = self.config_entry.options.get(
                CONF_RETAIN_STATE,
                self.config_entry.data.get(CONF_RETAIN_STATE, False),
            )
            if retain_state and self.last_known_data is not None:
                LOGGER.warning(
                    "Error connecting to openSenseMap API: %s. Retaining last known sensor states.",
                    err,
                )
                if not self._last_update_failed:
                    self._fire_logbook_entry(
                        f"Connection failed ({err}). Retained cached sensor states."
                    )
                self._last_update_failed = True
                return self.last_known_data
            if not self._last_update_failed:
                self._fire_logbook_entry(f"Failed to communicate with openSenseMap API: {err}")
            self._last_update_failed = True
            raise UpdateFailed(f"Error communicating with openSenseMap API: {err}") from err

        # Parse station level info
        name = data.get("name", "openSenseMap Station")
        exposure = data.get("exposure")
        model = data.get("model")
        coordinates = (data.get("currentLocation") or {}).get("coordinates")
        if not coordinates:
            lon = data.get("longitude")
            lat = data.get("latitude")
            if isinstance(lon, (int, float)) and isinstance(lat, (int, float)):
                coordinates = [float(lon), float(lat)]

        raw_elevation = data.get("heightAboveSeaLevel")
        if raw_elevation is None:
            raw_elevation = data.get("height")
        if raw_elevation is None and isinstance(coordinates, list) and len(coordinates) >= 3:
            raw_elevation = coordinates[2]
        elevation: float | None = None
        if isinstance(raw_elevation, (int, float)) and math.isfinite(float(raw_elevation)):
            elevation = float(raw_elevation)

        raw_grouptag = data.get("grouptag")
        grouptag: list[str] | None = None
        if isinstance(raw_grouptag, list):
            cleaned_tags = [str(t).strip() for t in raw_grouptag if str(t).strip()]
            grouptag = cleaned_tags or None
        elif isinstance(raw_grouptag, str) and raw_grouptag.strip():
            grouptag = [raw_grouptag.strip()]

        website = data.get("website") or data.get("link") or None
        description = data.get("description") or None
        status = data.get("status") or None
        station_created_at: datetime | None = None
        if raw_created := data.get("createdAt"):
            station_created_at = dt_util.parse_datetime(raw_created)

        # Parse sensors list
        sensors_dict: dict[str, OpenSenseMapSensorData] = {}
        for sensor in data.get("sensors", []):
            sensor_id = sensor.get("_id")
            if not sensor_id:
                continue

            title = sensor.get("title", "Unknown")
            unit = sensor.get("unit", "")
            sensor_type = sensor.get("sensorType", "")

            # Get last measurement
            last_measurement = sensor.get("lastMeasurement") or {}
            raw_value = last_measurement.get("value")
            created_at = last_measurement.get("createdAt")

            # Try parsing value to float
            value: float | None = None
            if raw_value is not None:
                try:
                    parsed_value = float(raw_value)
                    if math.isfinite(parsed_value):
                        value = parsed_value
                except (TypeError, ValueError):
                    LOGGER.warning("Could not convert sensor value '%s' to float", raw_value)

            # Parse created_at to a timezone-aware datetime object
            created_at_dt: datetime | None = None
            if created_at:
                created_at_dt = dt_util.parse_datetime(created_at)

            sensors_dict[sensor_id] = OpenSenseMapSensorData(
                id=sensor_id,
                title=title,
                unit=unit,
                sensor_type=sensor_type,
                value=value,
                created_at=created_at_dt,
            )

        station_data = OpenSenseMapStationData(
            name=name,
            station_id=self.station_id,
            exposure=exposure,
            model=model,
            coordinates=coordinates,
            sensors=sensors_dict,
            aqi=self._compute_aqi(sensors_dict),
            status=status,
            description=description,
            grouptag=grouptag,
            website=website,
            elevation=elevation,
            created_at=station_created_at,
        )

        # Keep Device Registry name/model in sync when changed upstream (0 extra API calls)
        if self._last_device_meta is not None and (name, model) != self._last_device_meta:
            try:
                dev_reg = dr.async_get(self.hass)
                if hasattr(dev_reg, "async_get_device_by_identifier"):
                    device = dev_reg.async_get_device_by_identifier(
                        (DOMAIN, self.station_id)
                    )
                else:
                    device = dev_reg.async_get_device(
                        identifiers={(DOMAIN, self.station_id)}
                    )
                if device:
                    dev_reg.async_update_device(device.id, name=name, model=model)
            except Exception as err:
                LOGGER.debug("Failed to update device registry metadata: %s", err)
        self._last_device_meta = (name, model)

        if self._last_update_failed:
            self._fire_logbook_entry("Connection restored. Successfully fetched measurements.")
            self._last_update_failed = False

        self.last_known_data = station_data
        self.last_update_success_time = dt_util.utcnow()
        return station_data

    def _compute_aqi(
        self, sensors_dict: dict[str, OpenSenseMapSensorData]
    ) -> OpenSenseMapAqiData | None:
        """Compute the local Air Quality Index from PM readings (InstantCast)."""
        aqi_enabled = self.config_entry.options.get(
            CONF_AQI_ENABLED,
            self.config_entry.data.get(CONF_AQI_ENABLED, DEFAULT_AQI_ENABLED),
        )
        if not aqi_enabled:
            return None
        system = self.config_entry.options.get(
            CONF_AQI_SYSTEM,
            self.config_entry.data.get(CONF_AQI_SYSTEM, DEFAULT_AQI_SYSTEM),
        )
        pm25_value, pm10_value = find_pm_values(
            (sensor.title, sensor.unit, sensor.value)
            for sensor in sensors_dict.values()
        )
        if pm25_value is None and pm10_value is None:
            return None
        result = compute_aqi(pm25_value, pm10_value, system)
        if result is None or not result.available:
            return None
        return OpenSenseMapAqiData(
            value=result.value,
            label=result.label,
            color_hex=result.color_hex,
            system=system,
            pm25_value=pm25_value,
            pm10_value=pm10_value,
        )

    def _fire_logbook_entry(self, message: str) -> None:
        """Fire a logbook entry event associated with the station."""
        try:
            entity_reg = er.async_get(self.hass)
            entries = er.async_entries_for_config_entry(entity_reg, self.config_entry.entry_id)
            entity_id = next((e.entity_id for e in entries), None)

            name = (
                self.last_known_data.name
                if self.last_known_data
                else f"openSenseMap Station {self.station_id}"
            )

            event_data = {
                "name": name,
                "message": message,
                "domain": DOMAIN,
            }
            if entity_id:
                event_data["entity_id"] = entity_id

            self.hass.bus.async_fire("logbook_entry", event_data)
        except Exception as err:
            LOGGER.warning("Failed to fire logbook entry: %s", err)
