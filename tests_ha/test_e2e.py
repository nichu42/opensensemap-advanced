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

"""End-to-end tests against a real Home Assistant Core instance.

Exercises full ConfigFlow setup, OptionsFlow reconfiguration, Pull Mode
(coordinator, dynamic sensors, AQI, diagnostics, outage retention), and
Push Mode (initial push, state-change batching, unit conversion, test push,
error handling, and clean unload).
"""

from __future__ import annotations

from datetime import timedelta
import json
import logging
import re
from typing import Any

import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.opensensemap_advanced.const import (
    CONF_AQI_ENABLED,
    CONF_AQI_SYSTEM,
    CONF_PUSH_INTERVAL,
    CONF_RETAIN_STATE,
    CONF_SCAN_INTERVAL,
    CONF_STATION_ID,
    DOMAIN,
)

STATION_ID = "5cd9440aff898b001a3ba6c0"
STATION_URL = f"https://api.opensensemap.org/boxes/{STATION_ID}"
PUSH_URL = f"https://api.opensensemap.org/boxes/{STATION_ID}/data"
NEARBY_RE = re.compile(r"https://api\.opensensemap\.org/boxes\?near=.*")


def _sample_station_payload(
    *,
    temp_value: str = "21.5",
    pressure_value: str = "101325",
    pm25_value: str = "12.0",
    pm10_value: str = "24.0",
) -> dict[str, Any]:
    """Return a realistic openSenseMap /boxes/{id} JSON response."""
    return {
        "_id": STATION_ID,
        "name": "Münster Test Box",
        "exposure": "outdoor",
        "model": "custom",
        "status": "active",
        "description": "E2E test weather station",
        "grouptag": ["test"],
        "heightAboveSeaLevel": 60.5,
        "createdAt": "2024-01-15T10:00:00.000Z",
        "currentLocation": {"coordinates": [7.6261, 51.9607, 60.5]},
        "sensors": [
            {
                "_id": "s_pres",
                "title": "Luftdruck",
                "unit": "Pa",
                "sensorType": "WS90",
                "lastMeasurement": {
                    "value": pressure_value,
                    "createdAt": "2026-12-27T12:00:00.000Z",
                },
            },
            {
                "_id": "s_temp",
                "title": "Temperatur",
                "unit": "°C",
                "sensorType": "WS90",
                "lastMeasurement": {
                    "value": temp_value,
                    "createdAt": "2026-12-27T12:05:00.000Z",
                },
            },
            {
                "_id": "s_pm25",
                "title": "PM2.5",
                "unit": "µg/m³",
                "sensorType": "SDS011",
                "lastMeasurement": {
                    "value": pm25_value,
                    "createdAt": "2026-12-27T12:05:00.000Z",
                },
            },
            {
                "_id": "s_pm10",
                "title": "PM10",
                "unit": "µg/m³",
                "sensorType": "SDS011",
                "lastMeasurement": {
                    "value": pm10_value,
                    "createdAt": "2026-12-27T12:05:00.000Z",
                },
            },
        ],
    }


async def test_full_setup_pull_and_push_with_live_test_push(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Exercise full setup (ConfigFlow + test push), Pull Mode, Push Mode, and unload."""
    # Seed local HA sensors, including atmospheric_pressure (Issue #3) and a
    # device_class-less template sensor.
    hass.states.async_set(
        "sensor.ws90_pressure",
        "1013.25",
        {"unit_of_measurement": "hPa", "device_class": "atmospheric_pressure"},
    )
    hass.states.async_set(
        "sensor.ws90_temp",
        "68.0",
        {"unit_of_measurement": "°F", "device_class": "temperature"},
    )
    hass.states.async_set(
        "sensor.custom_pm25_template",
        "14.5",
        {"unit_of_measurement": "µg/m³"},
    )

    aioclient_mock.get(NEARBY_RE, json=[])
    aioclient_mock.get(STATION_URL, json=_sample_station_payload())
    # First test push fails with 401 (bad key)
    aioclient_mock.post(PUSH_URL, status=401, text="Unauthorized")

    # 1. Start config flow (paste full opensensemap.org URL, enable Pull + Push)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_STATION_ID: f"https://opensensemap.org/explore/{STATION_ID}",
            "pull_enabled": True,
            "push_enabled": True,
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "push_api_key"

    # 2. Enter initial (wrong) API key
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"api_key": "wrong-key"},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "push_config"
    assert result["description_placeholders"]["sensor_index"] == "1"
    assert result["description_placeholders"]["sensor_total"] == "4"

    # 3. Map sensors: atmospheric_pressure, temperature (°F -> °C), template PM2.5, skip PM10
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"entity_id": "sensor.ws90_pressure"}
    )
    assert result["step_id"] == "push_config"
    assert result["description_placeholders"]["sensor_index"] == "2"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"entity_id": "sensor.ws90_temp"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"entity_id": "sensor.custom_pm25_template"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {}
    )

    # 4. Land on push_test menu with live preview of converted values
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "push_test"
    summary = result["description_placeholders"]["mapping_summary"]
    assert "101325.0 Pa" in summary
    assert "20.0 °C" in summary

    # 5. Send test push -> fails with HTTP 401
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "push_test_send"}
    )
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "push_test_failed"
    assert "HTTP 401" in result["description_placeholders"]["error_detail"]

    # 6. Fix API key without losing mappings
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "push_edit_api_key"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "push_edit_api_key"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"api_key": "valid-api-key"}
    )
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "push_test"

    # 7. Retry test push -> succeeds with converted payload
    aioclient_mock.clear_requests()
    aioclient_mock.get(STATION_URL, json=_sample_station_payload())
    aioclient_mock.post(PUSH_URL, status=201, json={"message": "ok"})

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "push_test_send"}
    )
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "push_test_ok"
    assert result["description_placeholders"]["uploaded_count"] == "3"

    post_calls = [c for c in aioclient_mock.mock_calls if c[0] == "POST"]
    assert len(post_calls) == 1
    assert post_calls[0][2] == {
        "s_pres": 101325.0,
        "s_temp": 20.0,
        "s_pm25": 14.5,
    }
    assert post_calls[0][3]["Authorization"] == "valid-api-key"

    # 8. Continue to pull_config and finish setup
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "push_continue"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "pull_config"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_SCAN_INTERVAL: 60,
            CONF_RETAIN_STATE: True,
            CONF_AQI_ENABLED: True,
            CONF_AQI_SYSTEM: "US_EPA",
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    await hass.async_block_till_done()

    # 9. Verify Pull entities and device registered in real HA
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)

    devices = dr.async_entries_for_config_entry(dev_reg, entry.entry_id)
    assert len(devices) == 1
    device = devices[0]
    assert device.name == "Münster Test Box"

    pres_eid = ent_reg.async_get_entity_id("sensor", DOMAIN, "opensensemap_sensor_s_pres")
    temp_eid = ent_reg.async_get_entity_id("sensor", DOMAIN, "opensensemap_sensor_s_temp")
    aqi_eid = ent_reg.async_get_entity_id("sensor", DOMAIN, f"opensensemap_aqi_{STATION_ID}")
    status_eid = ent_reg.async_get_entity_id(
        "sensor", DOMAIN, f"opensensemap_station_status_{STATION_ID}"
    )
    last_upd_eid = ent_reg.async_get_entity_id(
        "sensor", DOMAIN, f"opensensemap_last_successful_update_{STATION_ID}"
    )

    assert pres_eid is not None
    assert temp_eid is not None
    assert aqi_eid is not None
    assert status_eid is not None
    assert last_upd_eid is not None
    assert ent_reg.async_get(last_upd_eid).disabled_by is er.RegistryEntryDisabler.INTEGRATION

    assert float(hass.states.get(temp_eid).state) == pytest.approx(21.5)
    assert hass.states.get(status_eid).state == "active"
    assert int(hass.states.get(aqi_eid).state) > 0

    # 10. Verify initial startup push fires after the 5s debounce window
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=6))
    await hass.async_block_till_done()

    post_calls = [c for c in aioclient_mock.mock_calls if c[0] == "POST"]
    assert len(post_calls) == 2
    assert post_calls[1][2] == {
        "s_pres": 101325.0,
        "s_temp": 20.0,
        "s_pm25": 14.5,
    }

    # 11. Verify subsequent state change batches & pushes after push_interval
    hass.states.async_set(
        "sensor.ws90_pressure",
        "1015.0",
        {"unit_of_measurement": "hPa", "device_class": "atmospheric_pressure"},
    )
    await hass.async_block_till_done()

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=70))
    await hass.async_block_till_done()

    post_calls = [c for c in aioclient_mock.mock_calls if c[0] == "POST"]
    assert len(post_calls) == 3
    assert post_calls[2][2] == {"s_pres": 101500.0}

    # 12. Clean unload
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_push_only_mode_and_unit_mismatch_warning(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Push-only mode uploads converted + raw incompatible values without creating pull sensors."""
    hass.states.async_set(
        "sensor.ws90_pressure",
        "1012.5",
        {"unit_of_measurement": "hPa", "device_class": "atmospheric_pressure"},
    )
    hass.states.async_set(
        "sensor.rain_rate",
        "3.2",
        {"unit_of_measurement": "mm/h"},
    )
    aioclient_mock.post(PUSH_URL, status=201, json={"message": "ok"})

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Push Only Box",
        unique_id=STATION_ID,
        data={CONF_STATION_ID: STATION_ID},
        options={
            "pull_enabled": False,
            "push_enabled": True,
            "api_key": "push-only-key",
            CONF_PUSH_INTERVAL: 60,
            "push_mappings_json": json.dumps(
                {
                    "sensor.ws90_pressure": "s_pres",
                    "sensor.rain_rate": "s_rain",
                }
            ),
            "push_sensor_units_json": json.dumps({"s_pres": "Pa", "s_rain": "mm"}),
        },
    )
    entry.add_to_hass(hass)

    with caplog.at_level(logging.WARNING, logger="custom_components.opensensemap_advanced"):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=6))
        await hass.async_block_till_done()

    # No pull entities should be created
    ent_reg = er.async_get(hass)
    assert er.async_entries_for_config_entry(ent_reg, entry.entry_id) == []

    # Converted pressure + raw incompatible rain rate uploaded
    post_calls = [c for c in aioclient_mock.mock_calls if c[0] == "POST"]
    assert len(post_calls) == 1
    assert post_calls[0][2] == {"s_pres": 101250.0, "s_rain": 3.2}
    assert any("Unit mismatch" in rec.message for rec in caplog.records)

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_pull_outage_retains_state_and_recovers(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """When retain_state is enabled, temporary HTTP 503 outages preserve cached states."""
    aioclient_mock.get(STATION_URL, json=_sample_station_payload(temp_value="19.5"))

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Outage Test Box",
        unique_id=STATION_ID,
        data={CONF_STATION_ID: STATION_ID},
        options={
            "pull_enabled": True,
            "push_enabled": False,
            CONF_SCAN_INTERVAL: 60,
            CONF_RETAIN_STATE: True,
            CONF_AQI_ENABLED: False,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    ent_reg = er.async_get(hass)
    temp_eid = ent_reg.async_get_entity_id("sensor", DOMAIN, "opensensemap_sensor_s_temp")
    assert temp_eid is not None
    assert float(hass.states.get(temp_eid).state) == pytest.approx(19.5)

    # Trigger poll during 503 outage -> retains 19.5
    aioclient_mock.clear_requests()
    aioclient_mock.get(STATION_URL, status=503, text="Service Unavailable")
    coordinator = entry.runtime_data.coordinator
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert float(hass.states.get(temp_eid).state) == pytest.approx(19.5)

    # Trigger poll after recovery -> updates to 20.2
    aioclient_mock.clear_requests()
    aioclient_mock.get(STATION_URL, json=_sample_station_payload(temp_value="20.2"))
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert float(hass.states.get(temp_eid).state) == pytest.approx(20.2)

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_options_flow_preserves_mappings_on_error_and_supports_test_push(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """OptionsFlow aborts cleanly on API error and supports remap + test push on success."""
    hass.states.async_set(
        "sensor.ws90_pressure",
        "1010.0",
        {"unit_of_measurement": "hPa", "device_class": "atmospheric_pressure"},
    )
    aioclient_mock.get(STATION_URL, json=_sample_station_payload())
    aioclient_mock.post(PUSH_URL, status=201, json={"message": "ok"})

    initial_mappings = {"sensor.ws90_pressure": "s_pres"}
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Options Test Box",
        unique_id=STATION_ID,
        data={CONF_STATION_ID: STATION_ID},
        options={
            "pull_enabled": True,
            "push_enabled": True,
            "api_key": "existing-key",
            CONF_SCAN_INTERVAL: 60,
            CONF_PUSH_INTERVAL: 60,
            CONF_RETAIN_STATE: False,
            CONF_AQI_ENABLED: False,
            "push_mappings_json": json.dumps(initial_mappings),
            "push_sensor_units_json": json.dumps({"s_pres": "Pa"}),
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    # Open options flow; first submit hits 500 -> shows cannot_connect and keeps saved mappings
    aioclient_mock.clear_requests()
    aioclient_mock.get(STATION_URL, status=500, text="Internal Server Error")
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "pull_enabled": True,
            CONF_SCAN_INTERVAL: 90,
            CONF_RETAIN_STATE: False,
            CONF_AQI_ENABLED: False,
            CONF_AQI_SYSTEM: "US_EPA",
            "push_enabled": True,
            "api_key": "existing-key",
            CONF_PUSH_INTERVAL: 60,
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}
    assert json.loads(entry.options["push_mappings_json"]) == initial_mappings

    # Retry submit -> succeeds and walks through push_config -> push_test -> test push -> save
    aioclient_mock.clear_requests()
    aioclient_mock.get(STATION_URL, json=_sample_station_payload())
    aioclient_mock.post(PUSH_URL, status=201, json={"message": "ok"})
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "pull_enabled": True,
            CONF_SCAN_INTERVAL: 90,
            CONF_RETAIN_STATE: False,
            CONF_AQI_ENABLED: False,
            CONF_AQI_SYSTEM: "US_EPA",
            "push_enabled": True,
            "api_key": "existing-key",
            CONF_PUSH_INTERVAL: 60,
        },
    )
    assert result["step_id"] == "push_config"
    # Map s_pres, skip remaining 3 sensors
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"entity_id": "sensor.ws90_pressure"}
    )
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})

    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "push_test"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "push_test_send"}
    )
    assert result["step_id"] == "push_test_ok"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "push_continue"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    assert entry.options[CONF_SCAN_INTERVAL] == 90
    assert json.loads(entry.options["push_sensor_units_json"]) == {"s_pres": "Pa"}
    assert await hass.config_entries.async_unload(entry.entry_id)
