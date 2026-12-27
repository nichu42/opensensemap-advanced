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

"""Live end-to-end smoke test against the real openSenseMap API.

Requires a dedicated test senseBox configured via environment variables:
  OPENSENSEMAP_TEST_BOX_ID   — 24-char station ID of the test senseBox
  OPENSENSEMAP_TEST_API_KEY  — API key with write access to that box

Run with:
  pytest tests_ha/test_live_smoke.py -v --enable-socket -m live
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from unittest.mock import patch

import aiohttp
import pytest
import pytest_socket

from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er

from custom_components.opensensemap_advanced.const import (
    CONF_AQI_ENABLED,
    CONF_AQI_SYSTEM,
    CONF_RETAIN_STATE,
    CONF_SCAN_INTERVAL,
    CONF_STATION_ID,
    DOMAIN,
)


def _probe_value_for_unit(unit: str, offset: float) -> tuple[float, dict[str, str]]:
    """Return (value, entity_attributes) matching the sensor's unit and HA device class."""
    u = unit.strip().lower()
    if u == "pa":
        return round(101000.0 + offset * 100.0, 1), {
            "unit_of_measurement": "Pa",
            "device_class": "pressure",
        }
    if u in ("hpa", "mbar"):
        return round(1010.0 + offset, 2), {
            "unit_of_measurement": unit.strip(),
            "device_class": "pressure",
        }
    if u in ("°c", "c", "celsius"):
        return round(20.0 + offset, 2), {
            "unit_of_measurement": "°C",
            "device_class": "temperature",
        }
    if u == "%":
        return round(50.0 + offset, 1), {
            "unit_of_measurement": "%",
            "device_class": "humidity",
        }
    attrs = {"unit_of_measurement": unit.strip()} if unit.strip() else {}
    return round(10.0 + offset, 2), attrs


@pytest.mark.live
async def test_live_setup_push_and_pull_roundtrip(hass: HomeAssistant) -> None:
    """Run real setup, push, and pull round-trip against api.opensensemap.org."""
    box_id = os.environ.get("OPENSENSEMAP_TEST_BOX_ID", "").strip()
    api_key = os.environ.get("OPENSENSEMAP_TEST_API_KEY", "").strip()
    require_live = os.environ.get("OPENSENSEMAP_REQUIRE_LIVE", "").strip() == "1"

    if not box_id or not api_key:
        msg = (
            "OPENSENSEMAP_TEST_BOX_ID and OPENSENSEMAP_TEST_API_KEY must be set "
            "to run the live openSenseMap smoke test."
        )
        if require_live:
            pytest.fail(msg)
        pytest.skip(msg)

    pytest_socket.enable_socket()

    async with aiohttp.ClientSession() as real_session:
        with (
            patch(
                "custom_components.opensensemap_advanced.config_flow.async_get_clientsession",
                return_value=real_session,
            ),
            patch(
                "custom_components.opensensemap_advanced.coordinator.async_get_clientsession",
                return_value=real_session,
            ),
            patch(
                "custom_components.opensensemap_advanced.async_get_clientsession",
                return_value=real_session,
            ),
        ):
            # 1. Start ConfigFlow against the real openSenseMap station
            result = await hass.config_entries.flow.async_init(
                DOMAIN, context={"source": SOURCE_USER}
            )
            assert result["type"] is FlowResultType.FORM

            result = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                {
                    CONF_STATION_ID: box_id,
                    "pull_enabled": True,
                    "push_enabled": True,
                },
            )
            assert result["type"] is FlowResultType.FORM
            assert result["step_id"] == "push_api_key"

            result = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                {"api_key": api_key},
            )
            assert result["type"] is FlowResultType.FORM
            assert result["step_id"] == "push_config"

            first_unit = result["description_placeholders"]["sensor_unit"]
            if first_unit == "No Unit":
                first_unit = ""

            offset = round(((int(time.time()) % 70) + 1) / 10.0, 2)
            probe_val, attrs = _probe_value_for_unit(first_unit, offset)
            hass.states.async_set(
                "sensor.opensensemap_e2e_probe", str(probe_val - 0.5), attrs
            )

            # Map sensor #1 to our probe entity, skip any remaining sensors
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"], {"entity_id": "sensor.opensensemap_e2e_probe"}
            )
            while result["step_id"] == "push_config":
                result = await hass.config_entries.flow.async_configure(
                    result["flow_id"], {}
                )

            assert result["type"] is FlowResultType.FORM
            assert result["step_id"] == "pull_config"

            pull_input: dict[str, object] = {
                CONF_SCAN_INTERVAL: 60,
                CONF_RETAIN_STATE: False,
            }
            schema_keys = {str(k) for k in result["data_schema"].schema}
            if CONF_AQI_ENABLED in schema_keys:
                pull_input[CONF_AQI_ENABLED] = False
                pull_input[CONF_AQI_SYSTEM] = "US_EPA"

            result = await hass.config_entries.flow.async_configure(
                result["flow_id"], pull_input
            )
            assert result["type"] is FlowResultType.CREATE_ENTRY
            entry = result["result"]
            await hass.async_block_till_done()

            sensor_id = json.loads(entry.options["push_mappings_json"])[
                "sensor.opensensemap_e2e_probe"
            ]
            ent_reg = er.async_get(hass)
            pulled_eid = ent_reg.async_get_entity_id(
                "sensor", DOMAIN, f"opensensemap_sensor_{sensor_id}"
            )
            assert pulled_eid is not None

            # 2. Push a fresh value via Push Mode and verify Pull Mode reads it back
            hass.states.async_set(
                "sensor.opensensemap_e2e_probe", str(probe_val), attrs
            )
            await hass.async_block_till_done()

            push_manager = entry.runtime_data.push_manager
            assert push_manager is not None
            if push_manager._unsub_push is not None:
                push_manager._unsub_push()
                push_manager._unsub_push = None
            await push_manager._async_push_data()

            coordinator = entry.runtime_data.coordinator
            pulled_val = None
            for _ in range(4):
                await asyncio.sleep(2)
                await coordinator.async_refresh()
                pulled_val = coordinator.data.sensors[sensor_id].value
                if pulled_val is not None and abs(pulled_val - probe_val) < 0.05:
                    break
            assert pulled_val == pytest.approx(probe_val, abs=0.05)

            # 3. Clean unload
            assert await hass.config_entries.async_unload(entry.entry_id)
            await hass.async_block_till_done()
