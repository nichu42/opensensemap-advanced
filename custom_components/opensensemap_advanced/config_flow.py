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

"""Config flow and Options flow for openSenseMap Advanced integration."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
import json
import math
import re
import socket
from typing import Any, override
from urllib.parse import urlparse

import aiohttp
import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .aqi import AQI_SYSTEMS, has_pm_sensor
from .const import (
    CONF_AQI_ENABLED,
    CONF_AQI_SYSTEM,
    CONF_PUSH_INTERVAL,
    CONF_RETAIN_STATE,
    CONF_SCAN_INTERVAL,
    CONF_STATION_ID,
    DEFAULT_AQI_ENABLED,
    DEFAULT_AQI_SYSTEM,
    DEFAULT_PUSH_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    ERROR_CANNOT_CONNECT,
    ERROR_INVALID_STATION,
    MIN_PUSH_INTERVAL,
    MIN_SCAN_INTERVAL,
    USER_AGENT,
)
from .units import convert_measurement

STATION_ID_PATTERN = re.compile(r"^[0-9a-zA-Z]{24}$")
NEARBY_RADII_METERS = (5000, 25000)
NEARBY_API_LIMIT = 20  # Maximum accepted by openSenseMap /boxes endpoint (25+ returns 422)
NEARBY_MIN_RESULTS = 5
NEARBY_MAX_RESULTS = 20
NEARBY_MAX_AGE_DAYS = 30


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Return great-circle distance in kilometres between two WGS84 points."""
    radius_km = 6371.0
    d_lat = math.radians(lat2 - lat1)
    d_lon = math.radians(lon2 - lon1)
    a = (
        math.sin(d_lat / 2) ** 2
        + math.cos(math.radians(lat1))
        * math.cos(math.radians(lat2))
        * math.sin(d_lon / 2) ** 2
    )
    return 2 * radius_km * math.asin(min(1.0, math.sqrt(a)))


def _parse_iso_utc(raw: Any) -> datetime | None:
    """Parse an ISO-8601 timestamp (including trailing 'Z') into a UTC datetime."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        dt = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _format_nearby_options(
    boxes: list[dict[str, Any]],
    home_lat: float,
    home_lon: float,
    exclude_ids: set[str] | None = None,
    max_age_days: int | None = NEARBY_MAX_AGE_DAYS,
    now: datetime | None = None,
) -> list[selector.SelectOptionDict]:
    """Deduplicate, filter to active boxes, sort by distance, and build dropdown options."""
    excluded = exclude_ids or set()
    cutoff = (
        (now or datetime.now(timezone.utc)) - timedelta(days=max_age_days)
        if max_age_days is not None
        else None
    )
    seen: set[str] = set()
    ranked: list[tuple[float, str, str, str | None]] = []
    for box in boxes:
        box_id = box.get("id") or box.get("_id")
        name = box.get("name")
        lat = box.get("latitude")
        lon = box.get("longitude")
        if (
            not isinstance(box_id, str)
            or box_id in excluded
            or box_id in seen
            or not isinstance(name, str)
            or not name.strip()
        ):
            continue
        if cutoff is not None:
            updated_at = _parse_iso_utc(box.get("updatedAt") or box.get("lastMeasurementAt"))
            if updated_at is None or updated_at < cutoff:
                continue
        seen.add(box_id)
        if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
            dist_km = _haversine_km(home_lat, home_lon, float(lat), float(lon))
        else:
            dist_km = float("inf")
        exposure = box.get("exposure") if isinstance(box.get("exposure"), str) else None
        ranked.append((dist_km, box_id, name.strip(), exposure))

    ranked.sort(key=lambda item: item[0])
    options: list[selector.SelectOptionDict] = []
    for dist_km, box_id, name, exposure in ranked[:NEARBY_MAX_RESULTS]:
        meta: list[str] = []
        if math.isfinite(dist_km):
            meta.append(f"{dist_km:.1f} km")
        if exposure and exposure != "unknown":
            meta.append(exposure)
        label = f"{name} ({', '.join(meta)})" if meta else name
        options.append(selector.SelectOptionDict(value=box_id, label=label))
    return options


def _extract_station_id(raw_input: str) -> str | None:
    """Extract and validate a 24-char openSenseMap station ID from a raw ID or URL."""
    candidate = raw_input.strip()
    if not candidate:
        return None

    # Allow URLs pasted without scheme (e.g. "opensensemap.org/explore/<id>")
    url_candidate = candidate
    if candidate.startswith(("opensensemap.org/", "www.opensensemap.org/")):
        url_candidate = f"https://{candidate}"

    parsed = urlparse(url_candidate)
    if parsed.hostname in ("opensensemap.org", "www.opensensemap.org"):
        segments = [seg for seg in parsed.path.split("/") if seg]
        candidate = segments[-1] if segments else ""

    if not STATION_ID_PATTERN.match(candidate):
        return None
    return candidate


class CannotConnect(HomeAssistantError):
    """Error to indicate we cannot connect to the API."""


class InvalidStation(HomeAssistantError):
    """Error to indicate the station ID is invalid."""


def _push_entity_selector() -> selector.EntitySelector:
    """Entity selector for push sensor mapping (all sensor entities, searchable)."""
    return selector.EntitySelector(
        selector.EntitySelectorConfig(domain="sensor")
    )


def _build_push_preview(
    hass: HomeAssistant | None,
    station_sensors: list[dict[str, Any]],
    push_mappings: dict[str, str],
    push_sensor_units: dict[str, str],
) -> tuple[dict[str, float], str]:
    """Build a test-push payload and markdown summary of currently mapped sensors."""
    inverted = {sensor_id: entity_id for entity_id, sensor_id in push_mappings.items()}
    states = getattr(hass, "states", None) if hass is not None else None

    payload: dict[str, float] = {}
    lines: list[str] = []

    for sensor in station_sensors:
        sensor_id = sensor.get("_id")
        if not sensor_id or sensor_id not in inverted:
            continue
        entity_id = inverted[sensor_id]
        title = sensor.get("title", "Sensor")
        target_unit = push_sensor_units.get(sensor_id) or (sensor.get("unit") or "").strip() or None

        state = states.get(entity_id) if states is not None else None
        if state is None or state.state in ("unavailable", "unknown"):
            raw_label = state.state if state is not None else "unavailable"
            lines.append(f"• **{title}** (`{entity_id}`): — ({raw_label})")
            continue

        try:
            value = float(state.state)
        except (TypeError, ValueError):
            lines.append(f"• **{title}** (`{entity_id}`): — ({state.state})")
            continue

        if not math.isfinite(value):
            lines.append(f"• **{title}** (`{entity_id}`): — ({state.state})")
            continue

        attrs = getattr(state, "attributes", None)
        source_unit = (
            attrs.get("unit_of_measurement") if isinstance(attrs, Mapping) else None
        )
        result = convert_measurement(value, source_unit, target_unit)
        payload[sensor_id] = result.value

        if result.status == "converted":
            lines.append(
                f"• **{title}** (`{entity_id}`): {value} {source_unit} → **{result.value} {target_unit}**"
            )
        elif result.status == "incompatible":
            lines.append(
                f"• **{title}** (`{entity_id}`): ⚠️ {value} {source_unit} ≠ {target_unit}"
            )
        else:
            unit_display = target_unit or source_unit or ""
            suffix = f" {unit_display}" if unit_display else ""
            lines.append(f"• **{title}** (`{entity_id}`): {result.value}{suffix}")

    return payload, "\n".join(lines) if lines else "—"


async def _async_send_test_push(
    hass: HomeAssistant,
    station_id: str,
    api_key: str,
    payload: dict[str, float],
) -> tuple[bool, str | None]:
    """Send a one-shot test measurement batch to openSenseMap and report outcome."""
    url = f"https://api.opensensemap.org/boxes/{station_id}/data"
    headers = {
        "Authorization": api_key,
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
    }
    session = async_get_clientsession(hass)

    try:
        async with session.post(
            url,
            json=payload,
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=10),
        ) as response:
            if response.status in (200, 201):
                return True, None
            body = (await response.text()).strip()[:120]
            if response.status in (401, 403):
                return False, f"HTTP {response.status} (API key / unauthorized)"
            detail = f"HTTP {response.status}: {body}" if body else f"HTTP {response.status}"
            return False, detail
    except (
        asyncio.TimeoutError,
        aiohttp.ClientError,
        socket.gaierror,
        ValueError,
    ) as err:
        detail = str(err).strip()[:120] or type(err).__name__
        return False, detail


PUSH_TEST_MENU_INITIAL = [
    "push_test_send",
    "push_remap",
    "push_edit_api_key",
    "push_continue",
]
PUSH_TEST_MENU_OK = [
    "push_continue",
    "push_test_send",
    "push_remap",
    "push_edit_api_key",
]
PUSH_TEST_MENU_FAILED = [
    "push_test_send",
    "push_edit_api_key",
    "push_remap",
    "push_continue",
]


def _aqi_system_selector() -> selector.SelectSelector:
    """Dropdown selector for the AQI standard (codes with human labels)."""
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[
                selector.SelectOptionDict(value=code, label=label)
                for code, label in AQI_SYSTEMS.items()
            ]
        )
    )


class OpenSenseMapConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for openSenseMap Advanced."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the config flow."""
        super().__init__()
        self.station_id: str = ""
        self.station_name: str = ""
        self.pull_enabled: bool = True
        self.push_enabled: bool = False
        self.api_key: str = ""
        self.station_sensors: list[dict[str, Any]] = []

        # Target mappings to build: ha_entity_id -> opensensemap_sensor_id
        self.push_mappings: dict[str, str] = {}
        # Expected target units: opensensemap_sensor_id -> unit string
        self.push_sensor_units: dict[str, str] = {}
        # Previous mappings used as defaults when re-mapping
        self._prefill_mappings: dict[str, str] = {}
        self.current_sensor_index: int = 0
        self._last_test_uploaded_count: int = 0
        self._last_test_error: str = ""

        self.scan_interval: int = DEFAULT_SCAN_INTERVAL
        self.retain_state: bool = False
        self.aqi_enabled: bool = DEFAULT_AQI_ENABLED
        self.aqi_system: str = DEFAULT_AQI_SYSTEM
        self._nearby_options: list[selector.SelectOptionDict] | None = None

    async def _async_discover_nearby_stations(self) -> list[selector.SelectOptionDict]:
        """Discover nearby unconfigured openSenseMap stations using HA's home location."""
        if self._nearby_options is not None:
            return self._nearby_options

        lat = getattr(self.hass.config, "latitude", None)
        lon = getattr(self.hass.config, "longitude", None)
        if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
            self._nearby_options = []
            return self._nearby_options
        if lat == 0.0 and lon == 0.0:
            self._nearby_options = []
            return self._nearby_options

        configured_ids: set[str] = {
            uid for uid in self._async_current_ids() if isinstance(uid, str)
        }
        session = async_get_clientsession(self.hass)
        collected: list[dict[str, Any]] = []

        # Query a tighter radius first (5 km) with limit=20 so the closest boxes aren't
        # cut off by openSenseMap's unsorted /boxes response, then widen to 25 km if needed.
        for radius in NEARBY_RADII_METERS:
            url = (
                f"https://api.opensensemap.org/boxes"
                f"?near={lat},{lon}&maxDistance={radius}&limit={NEARBY_API_LIMIT}"
            )
            try:
                async with session.get(
                    url,
                    headers={"User-Agent": USER_AGENT},
                    timeout=aiohttp.ClientTimeout(total=5),
                ) as response:
                    if response.status != 200:
                        break
                    data = await response.json()
            except (
                asyncio.TimeoutError,
                aiohttp.ClientError,
                socket.gaierror,
                json.JSONDecodeError,
                ValueError,
            ):
                break

            if isinstance(data, list):
                collected.extend(data)

            options = _format_nearby_options(
                collected, float(lat), float(lon), exclude_ids=configured_ids
            )
            if len(options) >= NEARBY_MIN_RESULTS:
                self._nearby_options = options
                return self._nearby_options

        self._nearby_options = _format_nearby_options(
            collected, float(lat), float(lon), exclude_ids=configured_ids
        )
        return self._nearby_options

    async def _async_get_station_details(self, station_id: str) -> tuple[str, list[dict[str, Any]]]:
        """Query openSenseMap API to verify station and retrieve its details."""
        url = f"https://api.opensensemap.org/boxes/{station_id}"
        session = async_get_clientsession(self.hass)

        try:
            async with session.get(
                url,
                headers={"User-Agent": USER_AGENT},
                timeout=aiohttp.ClientTimeout(total=10),
            ) as response:
                if response.status == 404:
                    raise InvalidStation
                if response.status != 200:
                    raise CannotConnect
                data = await response.json()
        except (
            asyncio.TimeoutError,
            aiohttp.ClientError,
            socket.gaierror,
            json.JSONDecodeError,
            ValueError,
        ) as err:
            raise CannotConnect from err

        name = data.get("name")
        sensors = data.get("sensors", [])
        if not name:
            raise InvalidStation
        return name, sensors

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle welcome and mode selection step."""
        errors: dict[str, str] = {}
        if user_input is not None:
            raw_input = user_input[CONF_STATION_ID].strip()
            extracted_id = _extract_station_id(raw_input)
            self.station_id = extracted_id or raw_input

            self.pull_enabled = user_input.get("pull_enabled", True)
            self.push_enabled = user_input.get("push_enabled", False)

            if not self.pull_enabled and not self.push_enabled:
                errors["base"] = "select_at_least_one_mode"
            elif not extracted_id:
                errors["base"] = ERROR_INVALID_STATION

            if not errors:
                try:
                    self.station_name, self.station_sensors = await self._async_get_station_details(
                        self.station_id
                    )
                except CannotConnect:
                    errors["base"] = ERROR_CANNOT_CONNECT
                except InvalidStation:
                    errors["base"] = ERROR_INVALID_STATION
                else:
                    await self.async_set_unique_id(self.station_id)
                    self._abort_if_unique_id_configured()

                    if self.push_enabled:
                        return await self.async_step_push_api_key()
                    if self.pull_enabled:
                        return await self.async_step_pull_config()

        nearby_options = await self._async_discover_nearby_stations()
        station_field: Any = (
            selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=nearby_options,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                    custom_value=True,
                )
            )
            if nearby_options
            else str
        )

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_STATION_ID, default=self.station_id): station_field,
                    vol.Required("pull_enabled", default=self.pull_enabled): bool,
                    vol.Required("push_enabled", default=self.push_enabled): bool,
                }
            ),
            description_placeholders={
                "opensensemap_url": "https://opensensemap.org",
                "repo_url": "https://github.com/nichu42/opensensemap-advanced",
            },
            errors=errors,
        )

    async def async_step_push_api_key(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle entering push API Key."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self.api_key = user_input.get("api_key", "").strip()
            if not self.api_key:
                errors["api_key"] = "api_key_required"

            if not errors:
                self.current_sensor_index = 0
                self.push_mappings = {}
                self.push_sensor_units = {}
                self._prefill_mappings = {}
                return await self.async_step_push_config()

        return self.async_show_form(
            step_id="push_api_key",
            data_schema=vol.Schema(
                {
                    vol.Required("api_key", default=self.api_key): selector.TextSelector(
                        selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                    ),
                }
            ),
            description_placeholders={
                "register_url": "https://opensensemap.org/account/register",
            },
            errors=errors,
        )

    async def async_step_push_config(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle step-by-step mapping of senseBox sensors to HA entities."""
        if user_input is not None:
            entity_id = user_input.get("entity_id")
            sensor = self.station_sensors[self.current_sensor_index]

            # Save the mapping and target unit if an entity was selected
            if entity_id:
                sensor_id = sensor["_id"]
                self.push_mappings[entity_id] = sensor_id
                sensor_unit = sensor.get("unit", "")
                if isinstance(sensor_unit, str) and sensor_unit.strip():
                    self.push_sensor_units[sensor_id] = sensor_unit.strip()

            self.current_sensor_index += 1

        # Check if we have more sensors to map
        if self.current_sensor_index < len(self.station_sensors):
            sensor = self.station_sensors[self.current_sensor_index]
            sensor_id = sensor["_id"]
            sensor_name = sensor.get("title", "Sensor")
            sensor_type = sensor.get("sensorType", "")
            sensor_unit = sensor.get("unit", "")

            prefill_inverted = {v: k for k, v in self._prefill_mappings.items()}
            default_entity = prefill_inverted.get(sensor_id, vol.UNDEFINED)

            # Show form for the current sensor (all sensor entities, searchable)
            return self.async_show_form(
                step_id="push_config",
                data_schema=vol.Schema(
                    {
                        vol.Optional(
                            "entity_id", default=default_entity
                        ): _push_entity_selector(),
                    }
                ),
                description_placeholders={
                    "sensor_index": str(self.current_sensor_index + 1),
                    "sensor_total": str(len(self.station_sensors)),
                    "sensor_name": sensor_name,
                    "sensor_type": sensor_type or "Unknown type",
                    "sensor_unit": sensor_unit or "No Unit",
                },
            )

        # Offer a live test push before finishing if at least one sensor was mapped
        if self.push_mappings:
            return await self.async_step_push_test()

        return await self.async_step_push_continue()

    async def async_step_push_test(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show mapped sensor preview and let the user run an optional test push."""
        _, summary = _build_push_preview(
            self.hass,
            self.station_sensors,
            self.push_mappings,
            self.push_sensor_units,
        )
        return self.async_show_menu(
            step_id="push_test",
            menu_options=PUSH_TEST_MENU_INITIAL,
            description_placeholders={
                "mapping_summary": summary,
                "station_url": f"https://opensensemap.org/explore/{self.station_id}",
            },
        )

    async def async_step_push_test_send(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Send a live test push and show the outcome so the user can verify it."""
        payload, _ = _build_push_preview(
            self.hass,
            self.station_sensors,
            self.push_mappings,
            self.push_sensor_units,
        )

        if not payload:
            self._last_test_error = (
                f"0/{len(self.push_mappings)} unavailable / unknown"
            )
            return await self.async_step_push_test_failed()

        ok, error_detail = await _async_send_test_push(
            self.hass, self.station_id, self.api_key, payload
        )
        if ok:
            self._last_test_uploaded_count = len(payload)
            return await self.async_step_push_test_ok()

        self._last_test_error = error_detail or "Unknown error"
        return await self.async_step_push_test_failed()

    async def async_step_push_test_ok(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show successful test push menu so the user can inspect live readings."""
        _, summary = _build_push_preview(
            self.hass,
            self.station_sensors,
            self.push_mappings,
            self.push_sensor_units,
        )
        return self.async_show_menu(
            step_id="push_test_ok",
            menu_options=PUSH_TEST_MENU_OK,
            description_placeholders={
                "uploaded_count": str(self._last_test_uploaded_count),
                "mapping_summary": summary,
                "station_url": f"https://opensensemap.org/explore/{self.station_id}",
            },
        )

    async def async_step_push_test_failed(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show failed test push menu so the user can fix API key or mappings."""
        _, summary = _build_push_preview(
            self.hass,
            self.station_sensors,
            self.push_mappings,
            self.push_sensor_units,
        )
        return self.async_show_menu(
            step_id="push_test_failed",
            menu_options=PUSH_TEST_MENU_FAILED,
            description_placeholders={
                "error_detail": self._last_test_error or "Unknown error",
                "mapping_summary": summary,
                "station_url": f"https://opensensemap.org/explore/{self.station_id}",
            },
        )

    async def async_step_push_remap(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Return to sensor mapping with the current choices pre-filled."""
        self._prefill_mappings = dict(self.push_mappings)
        self.push_mappings = {}
        self.push_sensor_units = {}
        self.current_sensor_index = 0
        return await self.async_step_push_config()

    async def async_step_push_edit_api_key(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Update the push API key without losing mapped sensors."""
        errors: dict[str, str] = {}
        if user_input is not None:
            api_key = user_input.get("api_key", "").strip()
            if not api_key:
                errors["api_key"] = "api_key_required"
            else:
                self.api_key = api_key
                return await self.async_step_push_test()

        return self.async_show_form(
            step_id="push_edit_api_key",
            data_schema=vol.Schema(
                {
                    vol.Required("api_key", default=self.api_key): selector.TextSelector(
                        selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                    ),
                }
            ),
            errors=errors,
        )

    async def async_step_push_continue(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Proceed to pull configuration or finish creating the entry."""
        if self.pull_enabled:
            return await self.async_step_pull_config()
        return self._async_create_entry()

    async def async_step_pull_config(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle pull configuration step."""
        errors: dict[str, str] = {}
        station_has_pm = has_pm_sensor(
            s.get("title", "") for s in self.station_sensors
        )
        if user_input is not None:
            self.scan_interval = user_input.get("scan_interval", DEFAULT_SCAN_INTERVAL)
            self.retain_state = user_input.get("retain_state", False)
            if station_has_pm:
                self.aqi_enabled = user_input.get(CONF_AQI_ENABLED, DEFAULT_AQI_ENABLED)
                self.aqi_system = user_input.get(CONF_AQI_SYSTEM, DEFAULT_AQI_SYSTEM)
            else:
                self.aqi_enabled = False
            return self._async_create_entry()

        schema_dict: dict[Any, Any] = {
            vol.Required("scan_interval", default=self.scan_interval): vol.All(
                vol.Coerce(int), vol.Range(min=MIN_SCAN_INTERVAL)
            ),
            vol.Required("retain_state", default=self.retain_state): bool,
        }
        if station_has_pm:
            schema_dict[vol.Required(CONF_AQI_ENABLED, default=self.aqi_enabled)] = bool
            schema_dict[vol.Required(CONF_AQI_SYSTEM, default=self.aqi_system)] = (
                _aqi_system_selector()
            )

        return self.async_show_form(
            step_id="pull_config",
            data_schema=vol.Schema(schema_dict),
            errors=errors,
        )

    def _async_create_entry(self) -> ConfigFlowResult:
        """Helper to create the config entry."""
        return self.async_create_entry(
            title=self.station_name,
            data={
                CONF_STATION_ID: self.station_id,
            },
            options={
                "pull_enabled": self.pull_enabled,
                "scan_interval": self.scan_interval,
                "retain_state": self.retain_state,
                CONF_AQI_ENABLED: self.aqi_enabled,
                CONF_AQI_SYSTEM: self.aqi_system,
                "push_enabled": self.push_enabled,
                "api_key": self.api_key,
                "push_mappings_json": json.dumps(self.push_mappings),
                "push_sensor_units_json": json.dumps(self.push_sensor_units),
                CONF_PUSH_INTERVAL: DEFAULT_PUSH_INTERVAL,
            },
        )

    @staticmethod
    @callback
    @override
    def async_get_options_flow(
        config_entry: Any,
    ) -> OpenSenseMapOptionsFlowHandler:
        """Get the options flow for this handler."""
        return OpenSenseMapOptionsFlowHandler()


class OpenSenseMapOptionsFlowHandler(OptionsFlow):
    """Handle openSenseMap Advanced options."""

    def __init__(self) -> None:
        """Initialize the options flow."""
        super().__init__()
        self.new_options: dict[str, Any] = {}
        self.station_sensors: list[dict[str, Any]] = []
        self.push_mappings: dict[str, str] = {}
        self.push_sensor_units: dict[str, str] = {}
        self._prefill_mappings: dict[str, str] = {}
        self.current_sensor_index: int = 0
        self._last_test_uploaded_count: int = 0
        self._last_test_error: str = ""

    async def _async_get_station_sensors(self, station_id: str) -> list[dict[str, Any]]:
        """Query openSenseMap API to retrieve sensors list."""
        url = f"https://api.opensensemap.org/boxes/{station_id}"
        session = async_get_clientsession(self.hass)
        try:
            async with session.get(
                url,
                headers={"User-Agent": USER_AGENT},
                timeout=aiohttp.ClientTimeout(total=10),
            ) as response:
                if response.status != 200:
                    raise CannotConnect
                data = await response.json()
                return data.get("sensors", [])
        except (
            asyncio.TimeoutError,
            aiohttp.ClientError,
            socket.gaierror,
            json.JSONDecodeError,
            ValueError,
        ) as err:
            raise CannotConnect from err

    @override
    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the initial options screen."""
        errors: dict[str, str] = {}

        if user_input is not None:
            pull_enabled = user_input.get("pull_enabled", False)
            push_enabled = user_input.get("push_enabled", False)
            api_key = user_input.get("api_key", "").strip()

            if not pull_enabled and not push_enabled:
                errors["base"] = "select_at_least_one_mode"
            elif push_enabled and not api_key:
                errors["api_key"] = "api_key_required"

            if not errors:
                self.new_options = dict(user_input)
                self.new_options["api_key"] = api_key
                if push_enabled:
                    # Fetch sensors to set up mapping; abort with error rather than wiping saved mappings
                    try:
                        self.station_sensors = await self._async_get_station_sensors(
                            self.config_entry.data[CONF_STATION_ID]
                        )
                    except CannotConnect:
                        errors["base"] = ERROR_CANNOT_CONNECT
                    else:
                        self.current_sensor_index = 0
                        self.push_mappings = {}
                        self.push_sensor_units = {}
                        try:
                            loaded = json.loads(
                                self.config_entry.options.get("push_mappings_json", "{}")
                            )
                            self._prefill_mappings = loaded if isinstance(loaded, dict) else {}
                        except json.JSONDecodeError:
                            self._prefill_mappings = {}
                        return await self.async_step_push_config()
                else:
                    self.new_options["push_mappings_json"] = "{}"
                    self.new_options["push_sensor_units_json"] = "{}"
                    return self.async_create_entry(title="", data=self.new_options)

        # Retrieve current configuration values
        data = self.config_entry.data
        options = self.config_entry.options

        pull_enabled = options.get("pull_enabled", data.get("pull_enabled", True))
        scan_interval = max(
            MIN_SCAN_INTERVAL,
            options.get(
                CONF_SCAN_INTERVAL, data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
            ),
        )
        retain_state = options.get(CONF_RETAIN_STATE, data.get(CONF_RETAIN_STATE, False))
        aqi_enabled = options.get(
            CONF_AQI_ENABLED, data.get(CONF_AQI_ENABLED, DEFAULT_AQI_ENABLED)
        )
        aqi_system = options.get(
            CONF_AQI_SYSTEM, data.get(CONF_AQI_SYSTEM, DEFAULT_AQI_SYSTEM)
        )
        push_enabled = options.get("push_enabled", data.get("push_enabled", False))
        api_key = options.get("api_key", data.get("api_key", ""))
        push_interval = max(
            MIN_PUSH_INTERVAL,
            options.get(
                CONF_PUSH_INTERVAL, data.get(CONF_PUSH_INTERVAL, DEFAULT_PUSH_INTERVAL)
            ),
        )

        # Only show AQI options if the station has PM2.5/PM10 sensors (or data isn't loaded yet)
        runtime_data = getattr(self.config_entry, "runtime_data", None)
        coordinator = getattr(runtime_data, "coordinator", None)
        if coordinator is not None and coordinator.data is not None:
            show_aqi = has_pm_sensor(
                s.title for s in coordinator.data.sensors.values()
            )
        else:
            show_aqi = True

        schema_dict: dict[Any, Any] = {
            vol.Required("pull_enabled", default=pull_enabled): bool,
            vol.Required("scan_interval", default=scan_interval): vol.All(
                vol.Coerce(int), vol.Range(min=MIN_SCAN_INTERVAL)
            ),
            vol.Required(CONF_RETAIN_STATE, default=retain_state): bool,
        }
        if show_aqi:
            schema_dict[vol.Required(CONF_AQI_ENABLED, default=aqi_enabled)] = bool
            schema_dict[vol.Required(CONF_AQI_SYSTEM, default=aqi_system)] = (
                _aqi_system_selector()
            )
        schema_dict.update(
            {
                vol.Required("push_enabled", default=push_enabled): bool,
                vol.Optional("api_key", default=api_key): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                ),
                vol.Required(CONF_PUSH_INTERVAL, default=push_interval): vol.All(
                    vol.Coerce(int), vol.Range(min=MIN_PUSH_INTERVAL)
                ),
            }
        )

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(schema_dict),
            errors=errors,
        )

    async def async_step_push_config(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle step-by-step mapping in options flow."""
        if user_input is not None:
            entity_id = user_input.get("entity_id")
            sensor = self.station_sensors[self.current_sensor_index]

            if entity_id:
                sensor_id = sensor["_id"]
                self.push_mappings[entity_id] = sensor_id
                sensor_unit = sensor.get("unit", "")
                if isinstance(sensor_unit, str) and sensor_unit.strip():
                    self.push_sensor_units[sensor_id] = sensor_unit.strip()

            self.current_sensor_index += 1

        # Check if we have more sensors to map
        if self.current_sensor_index < len(self.station_sensors):
            sensor = self.station_sensors[self.current_sensor_index]
            sensor_id = sensor["_id"]
            sensor_name = sensor.get("title", "Sensor")
            sensor_type = sensor.get("sensorType", "")
            sensor_unit = sensor.get("unit", "")

            # Invert prefill mappings dict to find: opensensemap_sensor_id -> ha_entity_id
            prefill_inverted = {v: k for k, v in self._prefill_mappings.items()}
            default_entity = prefill_inverted.get(sensor_id, vol.UNDEFINED)

            return self.async_show_form(
                step_id="push_config",
                data_schema=vol.Schema(
                    {
                        vol.Optional(
                            "entity_id", default=default_entity
                        ): _push_entity_selector(),
                    }
                ),
                description_placeholders={
                    "sensor_index": str(self.current_sensor_index + 1),
                    "sensor_total": str(len(self.station_sensors)),
                    "sensor_name": sensor_name,
                    "sensor_type": sensor_type or "Unknown type",
                    "sensor_unit": sensor_unit or "No Unit",
                },
            )

        # Offer a live test push before saving if at least one sensor was mapped
        if self.push_mappings:
            return await self.async_step_push_test()

        return await self.async_step_push_continue()

    async def async_step_push_test(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show mapped sensor preview and let the user run an optional test push."""
        station_id = self.config_entry.data[CONF_STATION_ID]
        _, summary = _build_push_preview(
            self.hass,
            self.station_sensors,
            self.push_mappings,
            self.push_sensor_units,
        )
        return self.async_show_menu(
            step_id="push_test",
            menu_options=PUSH_TEST_MENU_INITIAL,
            description_placeholders={
                "mapping_summary": summary,
                "station_url": f"https://opensensemap.org/explore/{station_id}",
            },
        )

    async def async_step_push_test_send(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Send a live test push and show the outcome so the user can verify it."""
        station_id = self.config_entry.data[CONF_STATION_ID]
        api_key = self.new_options.get("api_key", "")
        payload, _ = _build_push_preview(
            self.hass,
            self.station_sensors,
            self.push_mappings,
            self.push_sensor_units,
        )

        if not payload:
            self._last_test_error = (
                f"0/{len(self.push_mappings)} unavailable / unknown"
            )
            return await self.async_step_push_test_failed()

        ok, error_detail = await _async_send_test_push(
            self.hass, station_id, api_key, payload
        )
        if ok:
            self._last_test_uploaded_count = len(payload)
            return await self.async_step_push_test_ok()

        self._last_test_error = error_detail or "Unknown error"
        return await self.async_step_push_test_failed()

    async def async_step_push_test_ok(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show successful test push menu so the user can inspect live readings."""
        station_id = self.config_entry.data[CONF_STATION_ID]
        _, summary = _build_push_preview(
            self.hass,
            self.station_sensors,
            self.push_mappings,
            self.push_sensor_units,
        )
        return self.async_show_menu(
            step_id="push_test_ok",
            menu_options=PUSH_TEST_MENU_OK,
            description_placeholders={
                "uploaded_count": str(self._last_test_uploaded_count),
                "mapping_summary": summary,
                "station_url": f"https://opensensemap.org/explore/{station_id}",
            },
        )

    async def async_step_push_test_failed(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show failed test push menu so the user can fix API key or mappings."""
        station_id = self.config_entry.data[CONF_STATION_ID]
        _, summary = _build_push_preview(
            self.hass,
            self.station_sensors,
            self.push_mappings,
            self.push_sensor_units,
        )
        return self.async_show_menu(
            step_id="push_test_failed",
            menu_options=PUSH_TEST_MENU_FAILED,
            description_placeholders={
                "error_detail": self._last_test_error or "Unknown error",
                "mapping_summary": summary,
                "station_url": f"https://opensensemap.org/explore/{station_id}",
            },
        )

    async def async_step_push_remap(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Return to sensor mapping with the current choices pre-filled."""
        self._prefill_mappings = dict(self.push_mappings)
        self.push_mappings = {}
        self.push_sensor_units = {}
        self.current_sensor_index = 0
        return await self.async_step_push_config()

    async def async_step_push_edit_api_key(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Update the push API key without losing mapped sensors."""
        errors: dict[str, str] = {}
        current_key = self.new_options.get("api_key", "")
        if user_input is not None:
            api_key = user_input.get("api_key", "").strip()
            if not api_key:
                errors["api_key"] = "api_key_required"
            else:
                self.new_options["api_key"] = api_key
                return await self.async_step_push_test()

        return self.async_show_form(
            step_id="push_edit_api_key",
            data_schema=vol.Schema(
                {
                    vol.Required("api_key", default=current_key): selector.TextSelector(
                        selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                    ),
                }
            ),
            errors=errors,
        )

    async def async_step_push_continue(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Save all options on completion."""
        self.new_options["push_mappings_json"] = json.dumps(self.push_mappings)
        self.new_options["push_sensor_units_json"] = json.dumps(self.push_sensor_units)
        return self.async_create_entry(title="", data=self.new_options)
