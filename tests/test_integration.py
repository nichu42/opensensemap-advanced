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

"""Unit tests for openSenseMap Advanced (stdlib-only, no HA install required)."""

from __future__ import annotations

import asyncio
import glob
import importlib.util
import json
import math
from pathlib import Path
import re
import sys
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
COMPONENT = ROOT / "custom_components" / "opensensemap_advanced"


def _install_ha_stubs() -> None:
    """Install minimal homeassistant/aiohttp/voluptuous stubs if not installed."""
    if "homeassistant" in sys.modules:
        return

    def _pkg(name: str) -> types.ModuleType:
        mod = types.ModuleType(name)
        mod.__path__ = []  # type: ignore[attr-defined]
        sys.modules[name] = mod
        return mod

    # Lightweight stub for optional third-party deps when running outside HA venv
    if importlib.util.find_spec("aiohttp") is None:
        aiohttp = _pkg("aiohttp")
        aiohttp.ClientError = Exception  # type: ignore[attr-defined]
        aiohttp.ClientResponseError = Exception  # type: ignore[attr-defined]
        aiohttp.ClientTimeout = lambda **kw: kw  # type: ignore[attr-defined]

    if importlib.util.find_spec("voluptuous") is None:
        vol = _pkg("voluptuous")
        vol.Schema = lambda x: x  # type: ignore[attr-defined]
        vol.Required = lambda k, **kw: k  # type: ignore[attr-defined]
        vol.Optional = lambda k, **kw: k  # type: ignore[attr-defined]
        vol.All = lambda *a: a  # type: ignore[attr-defined]
        vol.Coerce = lambda t: t  # type: ignore[attr-defined]
        vol.Range = lambda **kw: kw  # type: ignore[attr-defined]
        vol.UNDEFINED = object()  # type: ignore[attr-defined]

    ha = _pkg("homeassistant")
    _ = ha
    const = _pkg("homeassistant.const")
    const.CONCENTRATION_MICROGRAMS_PER_CUBIC_METER = "µg/m³"  # type: ignore[attr-defined]
    const.CONCENTRATION_PARTS_PER_MILLION = "ppm"  # type: ignore[attr-defined]
    const.LIGHT_LUX = "lx"  # type: ignore[attr-defined]
    const.PERCENTAGE = "%"  # type: ignore[attr-defined]

    class UnitOfTemperature:
        CELSIUS = "°C"
        FAHRENHEIT = "°F"
        KELVIN = "K"

    class UnitOfPressure:
        HPA = "hPa"
        PA = "Pa"
        KPA = "kPa"
        BAR = "bar"
        MBAR = "mbar"
        PSI = "psi"

    class UnitOfSpeed:
        METERS_PER_SECOND = "m/s"
        KILOMETERS_PER_HOUR = "km/h"
        MILES_PER_HOUR = "mph"
        KNOTS = "kn"

    class UnitOfLength:
        METERS = "m"

    class Platform:
        SENSOR = "sensor"

    class EntityCategory:
        DIAGNOSTIC = "diagnostic"

    const.UnitOfTemperature = UnitOfTemperature  # type: ignore[attr-defined]
    const.UnitOfPressure = UnitOfPressure  # type: ignore[attr-defined]
    const.UnitOfSpeed = UnitOfSpeed  # type: ignore[attr-defined]
    const.UnitOfLength = UnitOfLength  # type: ignore[attr-defined]
    const.Platform = Platform  # type: ignore[attr-defined]
    const.EntityCategory = EntityCategory  # type: ignore[attr-defined]

    _pkg("homeassistant.components")
    sensor_mod = _pkg("homeassistant.components.sensor")

    class SensorDeviceClass:
        TEMPERATURE = "temperature"
        HUMIDITY = "humidity"
        PRESSURE = "pressure"
        ILLUMINANCE = "illuminance"
        PM25 = "pm25"
        PM10 = "pm10"
        PM1 = "pm1"
        CO2 = "carbon_dioxide"
        WIND_SPEED = "wind_speed"
        AQI = "aqi"
        TIMESTAMP = "timestamp"
        ENUM = "enum"
        DISTANCE = "distance"

    class SensorStateClass:
        MEASUREMENT = "measurement"

    class SensorEntity:
        pass

    sensor_mod.SensorDeviceClass = SensorDeviceClass  # type: ignore[attr-defined]
    sensor_mod.SensorStateClass = SensorStateClass  # type: ignore[attr-defined]
    sensor_mod.SensorEntity = SensorEntity  # type: ignore[attr-defined]

    ce = _pkg("homeassistant.config_entries")

    class ConfigEntry:
        def __class_getitem__(cls, _item):
            return cls

    class ConfigFlow:
        def __init_subclass__(cls, **_kwargs):
            pass

    class OptionsFlow:
        pass

    ce.ConfigEntry = ConfigEntry  # type: ignore[attr-defined]
    ce.ConfigFlow = ConfigFlow  # type: ignore[attr-defined]
    ce.ConfigFlowResult = dict  # type: ignore[attr-defined]
    ce.OptionsFlow = OptionsFlow  # type: ignore[attr-defined]

    core = _pkg("homeassistant.core")
    core.Event = object  # type: ignore[attr-defined]
    core.HomeAssistant = object  # type: ignore[attr-defined]
    core.callback = lambda fn: fn  # type: ignore[attr-defined]

    exc = _pkg("homeassistant.exceptions")
    exc.HomeAssistantError = Exception  # type: ignore[attr-defined]

    helpers = _pkg("homeassistant.helpers")
    helpers.device_registry = _pkg("homeassistant.helpers.device_registry")  # type: ignore[attr-defined]
    helpers.device_registry.DeviceInfo = dict  # type: ignore[attr-defined]
    helpers.entity_registry = _pkg("homeassistant.helpers.entity_registry")  # type: ignore[attr-defined]
    sel = _pkg("homeassistant.helpers.selector")
    sel.SelectOptionDict = dict  # type: ignore[attr-defined]

    class EntitySelectorConfig(dict):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)

    class EntitySelector:
        def __init__(self, config):
            self.config = config

    class TextSelectorType:
        PASSWORD = "password"

    class TextSelectorConfig(dict):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)

    class TextSelector:
        def __init__(self, config):
            self.config = config

    sel.EntitySelectorConfig = EntitySelectorConfig  # type: ignore[attr-defined]
    sel.EntitySelector = EntitySelector  # type: ignore[attr-defined]
    sel.TextSelectorType = TextSelectorType  # type: ignore[attr-defined]
    sel.TextSelectorConfig = TextSelectorConfig  # type: ignore[attr-defined]
    sel.TextSelector = TextSelector  # type: ignore[attr-defined]
    helpers.selector = sel  # type: ignore[attr-defined]
    _pkg("homeassistant.helpers.aiohttp_client").async_get_clientsession = lambda _h: None  # type: ignore[attr-defined]
    _pkg("homeassistant.helpers.entity_platform").AddConfigEntryEntitiesCallback = object  # type: ignore[attr-defined]
    event_mod = _pkg("homeassistant.helpers.event")
    event_mod.async_call_later = lambda *a: None  # type: ignore[attr-defined]
    event_mod.async_track_state_change_event = lambda *a: None  # type: ignore[attr-defined]

    uc = _pkg("homeassistant.helpers.update_coordinator")

    class _GenericBase:
        def __class_getitem__(cls, _item):
            return cls

        def __init__(self, coordinator: object = None) -> None:
            self.coordinator = coordinator

    uc.DataUpdateCoordinator = _GenericBase  # type: ignore[attr-defined]
    uc.CoordinatorEntity = _GenericBase  # type: ignore[attr-defined]
    uc.UpdateFailed = Exception  # type: ignore[attr-defined]

    util = _pkg("homeassistant.util")
    util.dt = _pkg("homeassistant.util.dt")  # type: ignore[attr-defined]


_install_ha_stubs()
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from datetime import datetime, timezone  # noqa: E402
from custom_components.opensensemap_advanced import (  # noqa: E402
    OpenSenseMapPushManager,
    aqi,
    units,
)
from custom_components.opensensemap_advanced.config_flow import (  # noqa: E402
    PUSH_TEST_MENU_FAILED,
    PUSH_TEST_MENU_INITIAL,
    PUSH_TEST_MENU_OK,
    OpenSenseMapConfigFlow,
    OpenSenseMapOptionsFlowHandler,
    _build_push_preview,
    _extract_station_id,
    _format_nearby_options,
    _haversine_km,
    _push_entity_selector,
)
from custom_components.opensensemap_advanced.coordinator import (  # noqa: E402
    OpenSenseMapSensorData,
    OpenSenseMapStationData,
)
from custom_components.opensensemap_advanced.sensor import (  # noqa: E402
    OpenSenseMapCreatedAtSensor,
    OpenSenseMapDescriptionSensor,
    OpenSenseMapElevationSensor,
    OpenSenseMapExposureSensor,
    OpenSenseMapLastMeasurementSensor,
    OpenSenseMapLastUpdateSensor,
    OpenSenseMapStationStatusSensor,
    _determine_device_class_and_unit,
)


class TestAqi(unittest.TestCase):
    """Tests for local AQI computation and PM matching."""

    def test_us_epa_pm25_good(self) -> None:
        res = aqi.compute_aqi(9.0, None, "US_EPA")
        self.assertIsNotNone(res)
        assert res is not None
        self.assertAlmostEqual(res.value or 0.0, 50.0)
        self.assertEqual(res.label, "Good")

    def test_eu_eaqi_returns_numeric_band_1_to_6(self) -> None:
        res_good = aqi.compute_aqi(4.0, 8.0, "EU_EAQI")
        self.assertIsNotNone(res_good)
        assert res_good is not None
        self.assertEqual(res_good.value, 1.0)
        self.assertEqual(res_good.label, "Very Good")

        res_worst = aqi.compute_aqi(4.0, 100.0, "EU_EAQI")
        self.assertIsNotNone(res_worst)
        assert res_worst is not None
        self.assertEqual(res_worst.value, 5.0)
        self.assertEqual(res_worst.label, "Very Poor")

    def test_find_pm_values_ignores_other_ugm3_sensors(self) -> None:
        readings = [
            ("NO2", "µg/m³", 42.0),
            ("O3", "µg/m³", 60.0),
            ("PM1", "µg/m³", 5.0),
            ("Absolute Humidity", "g/m³", 10.0),
        ]
        self.assertEqual(aqi.find_pm_values(readings), (None, None))
        self.assertFalse(aqi.has_pm_sensor(t for t, _, _ in readings))

    def test_find_pm_values_matches_pm25_and_pm10_and_skips_nonfinite(self) -> None:
        readings = [
            ("PM2.5", "µg/m³", float("nan")),
            ("PM10", "µg/m³", 25.0),
        ]
        self.assertEqual(aqi.find_pm_values(readings), (None, 25.0))
        self.assertTrue(aqi.has_pm_sensor(t for t, _, _ in readings))

    def test_negative_pm_unavailable(self) -> None:
        self.assertIsNone(aqi.compute_aqi(-1.0, -5.0, "US_EPA"))
        self.assertFalse(math.isnan(aqi.compute_aqi(12.0, 20.0, "UK_DAQI").value or 0.0))


class TestStationIdExtraction(unittest.TestCase):
    """Tests for station ID / URL extraction and validation."""

    VALID_ID = "5cd9440aff898b001a3ba6c0"

    def test_raw_id(self) -> None:
        self.assertEqual(_extract_station_id(f"  {self.VALID_ID}  "), self.VALID_ID)

    def test_https_urls(self) -> None:
        self.assertEqual(
            _extract_station_id(f"https://opensensemap.org/explore/{self.VALID_ID}"),
            self.VALID_ID,
        )
        self.assertEqual(
            _extract_station_id(
                f"https://www.opensensemap.org/explore/{self.VALID_ID}/?foo=bar#top"
            ),
            self.VALID_ID,
        )

    def test_schemeless_url(self) -> None:
        self.assertEqual(
            _extract_station_id(f"opensensemap.org/explore/{self.VALID_ID}"),
            self.VALID_ID,
        )

    def test_alphanumeric_v2_id(self) -> None:
        v2_id = "ku0glf23suz0qvvg8md1vtr1"
        self.assertEqual(_extract_station_id(v2_id), v2_id)

    def test_invalid_inputs_rejected(self) -> None:
        for bad in ("", "not-an-id", "../etc/passwd", "12345", "invalid-chars-!@#$%^&*()"):
            self.assertIsNone(_extract_station_id(bad), f"Expected None for {bad!r}")


class TestNearbyDiscovery(unittest.TestCase):
    """Tests for geolocation-based nearby station discovery."""

    def test_haversine_km_accuracy(self) -> None:
        # Münster city center to Rudolf Carree (~1.4 km)
        dist = _haversine_km(51.9607, 7.6261, 51.961882, 7.645843)
        self.assertAlmostEqual(dist, 1.36, delta=0.1)

    def test_format_nearby_options_sorted_by_distance(self) -> None:
        ref_now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
        recent_ts = "2026-12-09T10:00:00.000Z"
        stale_ts = "2022-03-30T11:25:43.951Z"
        boxes = [
            {"id": "far000000000000000000001", "name": "Far Box", "exposure": "outdoor", "latitude": 52.05, "longitude": 7.70, "updatedAt": recent_ts},
            {"id": "near00000000000000000001", "name": "Near Box", "exposure": "outdoor", "latitude": 51.961, "longitude": 7.63, "updatedAt": recent_ts},
            {"id": "near00000000000000000001", "name": "Near Box", "exposure": "outdoor", "latitude": 51.961, "longitude": 7.63, "updatedAt": recent_ts},
            {"id": "dead00000000000000000001", "name": "Abandoned Box", "exposure": "outdoor", "latitude": 51.9607, "longitude": 7.6261, "updatedAt": stale_ts},
            {"id": "skip00000000000000000001", "name": "Already Added", "exposure": "outdoor", "latitude": 51.9607, "longitude": 7.6261, "updatedAt": recent_ts},
            {"id": "bad000000000000000000001", "name": "", "exposure": "outdoor", "latitude": 51.96, "longitude": 7.62, "updatedAt": recent_ts},
        ]
        opts = _format_nearby_options(
            boxes,
            51.9607,
            7.6261,
            exclude_ids={"skip00000000000000000001"},
            now=ref_now,
        )
        self.assertEqual(len(opts), 2)
        self.assertEqual(opts[0]["value"], "near00000000000000000001")
        self.assertIn("Near Box", opts[0]["label"])
        self.assertIn("outdoor", opts[0]["label"])
        self.assertEqual(opts[1]["value"], "far000000000000000000001")


class TestDeviceClassAndUnitNormalization(unittest.TestCase):
    """Tests for HA-safe device class and unit mapping."""

    def test_normalizes_units_for_device_classes(self) -> None:
        self.assertEqual(
            _determine_device_class_and_unit("Temperatur", "c"), ("temperature", "°C")
        )
        self.assertEqual(
            _determine_device_class_and_unit("Helligkeit", "lux"), ("illuminance", "lx")
        )
        self.assertEqual(
            _determine_device_class_and_unit("Wind", "kts"), ("wind_speed", "kn")
        )
        # Greek mu (U+03BC) and ASCII "ug/m3" both normalize to U+00B5 µg/m³
        self.assertEqual(
            _determine_device_class_and_unit("PM2.5", "μg/m³"), ("pm25", "µg/m³")
        )
        self.assertEqual(
            _determine_device_class_and_unit("PM10", "ug/m3"), ("pm10", "µg/m³")
        )

    def test_unknown_unit_never_forces_incompatible_device_class(self) -> None:
        self.assertEqual(
            _determine_device_class_and_unit("Temperatur", "custom"), (None, "custom")
        )
        self.assertEqual(
            _determine_device_class_and_unit("Temperatur", ""), (None, None)
        )


class TestTimestampDiagnosticSensors(unittest.TestCase):
    """Tests for Last measurement and Last successful update sensors."""

    def test_last_measurement_returns_newest_timestamp(self) -> None:
        older = datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc)
        newer = datetime(2026, 12, 10, 11, 30, tzinfo=timezone.utc)
        station = OpenSenseMapStationData(
            name="KesselWetter",
            station_id="5cd9440aff898b001a3ba6c0",
            exposure="outdoor",
            model="custom",
            coordinates=None,
            sensors={
                "s1": OpenSenseMapSensorData("s1", "Temp", "°C", "", 12.0, older),
                "s2": OpenSenseMapSensorData("s2", "PM2.5", "µg/m³", "", 5.0, newer),
                "s3": OpenSenseMapSensorData("s3", "Empty", "", "", None, None),
            },
        )
        coord = types.SimpleNamespace(
            station_id=station.station_id,
            data=station,
            last_update_success_time=newer,
        )
        lm_sensor = OpenSenseMapLastMeasurementSensor(coord)  # type: ignore[arg-type]
        self.assertEqual(lm_sensor.native_value, newer)
        self.assertNotEqual(
            getattr(lm_sensor, "_attr_entity_registry_enabled_default", True), False
        )

        lu_sensor = OpenSenseMapLastUpdateSensor(coord)  # type: ignore[arg-type]
        self.assertEqual(lu_sensor.native_value, newer)
        self.assertFalse(lu_sensor._attr_entity_registry_enabled_default)

    def test_station_status_and_device_info(self) -> None:
        created = datetime(2022, 3, 30, 11, 25, tzinfo=timezone.utc)
        station = OpenSenseMapStationData(
            name="Berlin Steglitz",
            station_id="5cd9440aff898b001a3ba6c0",
            exposure="outdoor",
            model="luftdaten_sds011_dht22",
            coordinates=[13.321467, 52.46034],
            sensors={"s1": OpenSenseMapSensorData("s1", "Temp", "°C", "", 12.0, created)},
            status="active",
            elevation=48.5,
            grouptag=["berlin"],
            created_at=created,
        )
        coord = types.SimpleNamespace(
            station_id=station.station_id,
            data=station,
            last_update_success_time=created,
        )
        status_sensor = OpenSenseMapStationStatusSensor(coord)  # type: ignore[arg-type]
        self.assertEqual(status_sensor.native_value, "active")
        attrs = status_sensor.extra_state_attributes
        self.assertEqual(attrs["station_id"], station.station_id)
        self.assertEqual(attrs["exposure"], "outdoor")
        self.assertEqual(attrs["latitude"], 52.46034)
        self.assertEqual(attrs["longitude"], 13.321467)
        self.assertEqual(attrs["elevation"], 48.5)
        self.assertEqual(attrs["grouptag"], ["berlin"])
        self.assertEqual(attrs["sensor_count"], 1)
        self.assertEqual(status_sensor.device_info["serial_number"], station.station_id)

        self.assertEqual(OpenSenseMapExposureSensor(coord).native_value, "outdoor")  # type: ignore[arg-type]
        self.assertEqual(OpenSenseMapCreatedAtSensor(coord).native_value, created)  # type: ignore[arg-type]
        self.assertEqual(OpenSenseMapElevationSensor(coord).native_value, 48.5)  # type: ignore[arg-type]

        station.description = "A" * 300
        desc_sensor = OpenSenseMapDescriptionSensor(coord)  # type: ignore[arg-type]
        self.assertEqual(len(desc_sensor.native_value or ""), 255)
        self.assertEqual(desc_sensor.extra_state_attributes["full_description"], "A" * 300)


class TestManifestAndTranslations(unittest.TestCase):
    """Metadata and i18n consistency checks."""

    def test_manifest_key_order_and_required_fields(self) -> None:
        manifest = json.loads((COMPONENT / "manifest.json").read_text(encoding="utf-8"))
        keys = list(manifest.keys())
        expected = ["domain", "name"] + sorted(k for k in keys if k not in ("domain", "name"))
        self.assertEqual(keys, expected)
        for req in ("domain", "name", "version", "documentation", "issue_tracker"):
            self.assertIn(req, manifest)
        self.assertNotIn("quality_scale", manifest)

    def test_translations_match_strings_json(self) -> None:
        def leaf_keys(obj: dict, prefix: str = "") -> set[str]:
            out: set[str] = set()
            for k, v in obj.items():
                path = f"{prefix}.{k}" if prefix else k
                if isinstance(v, dict):
                    out |= leaf_keys(v, path)
                else:
                    out.add(path)
            return out

        base = json.loads((COMPONENT / "strings.json").read_text(encoding="utf-8"))
        base_keys = leaf_keys(base)
        placeholder_re = re.compile(r"\{[a-zA-Z0-9_]+\}")

        def leaf_placeholders(obj: dict, prefix: str = "") -> dict[str, set[str]]:
            out: dict[str, set[str]] = {}
            for k, v in obj.items():
                path = f"{prefix}.{k}" if prefix else k
                if isinstance(v, dict):
                    out.update(leaf_placeholders(v, path))
                elif isinstance(v, str):
                    out[path] = set(placeholder_re.findall(v))
            return out

        self.assertEqual(
            set(base["config"]["step"]["push_test"]["menu_options"]),
            set(PUSH_TEST_MENU_INITIAL),
        )
        self.assertEqual(
            set(base["config"]["step"]["push_test_ok"]["menu_options"]),
            set(PUSH_TEST_MENU_OK),
        )
        self.assertEqual(
            set(base["config"]["step"]["push_test_failed"]["menu_options"]),
            set(PUSH_TEST_MENU_FAILED),
        )
        self.assertEqual(
            set(base["options"]["step"]["push_test"]["menu_options"]),
            set(PUSH_TEST_MENU_INITIAL),
        )
        self.assertEqual(
            set(base["options"]["step"]["push_test_ok"]["menu_options"]),
            set(PUSH_TEST_MENU_OK),
        )
        self.assertEqual(
            set(base["options"]["step"]["push_test_failed"]["menu_options"]),
            set(PUSH_TEST_MENU_FAILED),
        )

        base_placeholders = leaf_placeholders(base)
        for trans_path in sorted(glob.glob(str(COMPONENT / "translations" / "*.json"))):
            raw = Path(trans_path).read_text(encoding="utf-8")
            self.assertNotIn("http://", raw, f"Hardcoded URL in {trans_path}")
            self.assertNotIn("https://", raw, f"Hardcoded URL in {trans_path}")
            trans = json.loads(raw)
            self.assertEqual(leaf_keys(trans), base_keys, f"Key mismatch in {trans_path}")
            self.assertEqual(
                leaf_placeholders(trans),
                base_placeholders,
                f"Placeholder mismatch in {trans_path}",
            )


class TestPushUnitConversion(unittest.TestCase):
    """Tests for push-mode unit conversion and mismatch detection."""

    def test_pressure_conversions(self) -> None:
        res = units.convert_measurement(1013.25, "hPa", "Pa")
        self.assertEqual(res.status, "converted")
        self.assertAlmostEqual(res.value, 101325.0)

        res = units.convert_measurement(101325.0, "Pa", "hPa")
        self.assertEqual(res.status, "converted")
        self.assertAlmostEqual(res.value, 1013.25)

        res = units.convert_measurement(1013.25, "hPa", "mbar")
        self.assertEqual(res.status, "unchanged")
        self.assertAlmostEqual(res.value, 1013.25)

        res = units.convert_measurement(29.92, "inHg", "hPa")
        self.assertEqual(res.status, "converted")
        self.assertAlmostEqual(res.value, 1013.207489, places=3)

    def test_temperature_conversions(self) -> None:
        res = units.convert_measurement(68.0, "°F", "°C")
        self.assertEqual(res.status, "converted")
        self.assertAlmostEqual(res.value, 20.0)

        res = units.convert_measurement(20.0, "°C", "°F")
        self.assertEqual(res.status, "converted")
        self.assertAlmostEqual(res.value, 68.0)

        res = units.convert_measurement(293.15, "K", "°C")
        self.assertEqual(res.status, "converted")
        self.assertAlmostEqual(res.value, 20.0)

        res = units.convert_measurement(21.5, "°C", "c")
        self.assertEqual(res.status, "unchanged")
        self.assertAlmostEqual(res.value, 21.5)

    def test_speed_length_and_other_conversions(self) -> None:
        self.assertAlmostEqual(
            units.convert_measurement(36.0, "km/h", "m/s").value, 10.0
        )
        self.assertAlmostEqual(
            units.convert_measurement(1.0, "in", "mm").value, 25.4
        )
        self.assertAlmostEqual(
            units.convert_measurement(1.0, "in/h", "mm/h").value, 25.4
        )
        self.assertAlmostEqual(
            units.convert_measurement(3300.0, "mV", "V").value, 3.3
        )
        self.assertAlmostEqual(
            units.convert_measurement(100.0, "µW/cm²", "W/m²").value, 1.0
        )
        self.assertEqual(
            units.convert_measurement(12.0, "μg/m³", "ug/m3").status, "unchanged"
        )
        self.assertEqual(
            units.convert_measurement(500.0, "lx", "lux").status, "unchanged"
        )

    def test_missing_and_incompatible_units(self) -> None:
        self.assertEqual(units.convert_measurement(42.0, None, "hPa").status, "unchanged")
        self.assertEqual(units.convert_measurement(42.0, "hPa", "").status, "unchanged")

        bad = units.convert_measurement(1013.0, "°C", "hPa")
        self.assertEqual(bad.status, "incompatible")
        self.assertEqual(bad.value, 1013.0)

        rate_vs_total = units.convert_measurement(2.5, "mm/h", "mm")
        self.assertEqual(rate_vs_total.status, "incompatible")
        self.assertEqual(rate_vs_total.value, 2.5)


class TestPushSelectorAndWizard(unittest.TestCase):
    """Tests for push entity selector (no device_class filter) and wizard progress."""

    def test_push_entity_selector_allows_all_sensors(self) -> None:
        sel = _push_entity_selector()
        self.assertEqual(sel.config, {"domain": "sensor"})
        self.assertNotIn("device_class", sel.config)

    def test_config_flow_push_wizard_progress_and_units(self) -> None:
        flow = OpenSenseMapConfigFlow()
        flow.hass = types.SimpleNamespace(
            states=types.SimpleNamespace(
                get=lambda eid: {
                    "sensor.ws90_pressure": types.SimpleNamespace(
                        state="1013.25",
                        attributes=types.MappingProxyType({"unit_of_measurement": "hPa"}),
                    ),
                    "sensor.ws90_temp": types.SimpleNamespace(
                        state="21.5",
                        attributes=types.MappingProxyType({"unit_of_measurement": "°C"}),
                    ),
                }.get(eid)
            )
        )  # type: ignore[assignment]
        flow.station_id = "5cd9440aff898b001a3ba6c0"
        flow.station_name = "Test Box"
        flow.pull_enabled = False
        flow.push_enabled = True
        flow.api_key = "secret"
        flow.station_sensors = [
            {"_id": "s_pres", "title": "Luftdruck", "sensorType": "WS90", "unit": "Pa"},
            {"_id": "s_temp", "title": "Temperatur", "sensorType": "WS90", "unit": "°C"},
        ]

        shown: list[dict] = []
        menus: list[dict] = []
        created: list[dict] = []
        flow.async_show_form = lambda **kw: (shown.append(kw), kw)[1]  # type: ignore[method-assign]
        flow.async_show_menu = lambda **kw: (menus.append(kw), kw)[1]  # type: ignore[method-assign]
        flow.async_create_entry = lambda **kw: (created.append(kw), kw)[1]  # type: ignore[method-assign]

        async def _run() -> None:
            await flow.async_step_push_config()
            await flow.async_step_push_config({"entity_id": "sensor.ws90_pressure"})
            await flow.async_step_push_config({"entity_id": "sensor.ws90_temp"})
            await flow.async_step_push_continue()

        asyncio.run(_run())

        self.assertEqual(len(shown), 2)
        self.assertEqual(shown[0]["description_placeholders"]["sensor_index"], "1")
        self.assertEqual(shown[0]["description_placeholders"]["sensor_total"], "2")
        self.assertEqual(shown[1]["description_placeholders"]["sensor_index"], "2")
        self.assertEqual(shown[1]["description_placeholders"]["sensor_total"], "2")
        for form in shown:
            selector_obj = next(iter(form["data_schema"].values()))
            self.assertEqual(selector_obj.config, {"domain": "sensor"})

        self.assertEqual(len(menus), 1)
        self.assertEqual(menus[0]["step_id"], "push_test")
        self.assertIn("101325.0 Pa", menus[0]["description_placeholders"]["mapping_summary"])

        self.assertEqual(len(created), 1)
        opts = created[0]["options"]
        self.assertEqual(
            json.loads(opts["push_mappings_json"]),
            {"sensor.ws90_pressure": "s_pres", "sensor.ws90_temp": "s_temp"},
        )
        self.assertEqual(
            json.loads(opts["push_sensor_units_json"]),
            {"s_pres": "Pa", "s_temp": "°C"},
        )

    def test_options_flow_push_wizard_progress_and_units(self) -> None:
        flow = OpenSenseMapOptionsFlowHandler()
        flow.hass = types.SimpleNamespace(
            states=types.SimpleNamespace(get=lambda _eid: None)
        )  # type: ignore[assignment]
        flow.config_entry = types.SimpleNamespace(  # type: ignore[assignment]
            data={"station_id": "5cd9440aff898b001a3ba6c0"},
            options={"push_mappings_json": json.dumps({"sensor.ws90_pressure": "s_pres"})},
        )
        flow.new_options = {"api_key": "secret"}
        flow.station_sensors = [
            {"_id": "s_pres", "title": "Air Pressure", "sensorType": "WS90", "unit": "hPa"},
        ]

        shown: list[dict] = []
        menus: list[dict] = []
        created: list[dict] = []
        flow.async_show_form = lambda **kw: (shown.append(kw), kw)[1]  # type: ignore[method-assign]
        flow.async_show_menu = lambda **kw: (menus.append(kw), kw)[1]  # type: ignore[method-assign]
        flow.async_create_entry = lambda **kw: (created.append(kw), kw)[1]  # type: ignore[method-assign]

        async def _run() -> None:
            await flow.async_step_push_config()
            await flow.async_step_push_config({"entity_id": "sensor.ws90_pressure"})
            await flow.async_step_push_continue()

        asyncio.run(_run())

        self.assertEqual(len(shown), 1)
        self.assertEqual(shown[0]["description_placeholders"]["sensor_index"], "1")
        self.assertEqual(shown[0]["description_placeholders"]["sensor_total"], "1")
        selector_obj = next(iter(shown[0]["data_schema"].values()))
        self.assertEqual(selector_obj.config, {"domain": "sensor"})
        self.assertEqual(len(menus), 1)
        self.assertEqual(menus[0]["step_id"], "push_test")
        self.assertEqual(
            json.loads(created[0]["data"]["push_sensor_units_json"]),
            {"s_pres": "hPa"},
        )

    def test_push_test_send_remap_and_edit_api_key(self) -> None:
        states_map = {
            "sensor.ws90_pressure": types.SimpleNamespace(
                state="1013.25",
                attributes=types.MappingProxyType({"unit_of_measurement": "hPa"}),
            ),
            "sensor.ws90_rain": types.SimpleNamespace(
                state="2.5",
                attributes=types.MappingProxyType({"unit_of_measurement": "mm/h"}),
            ),
            "sensor.ws90_hum": types.SimpleNamespace(
                state="unavailable",
                attributes=types.MappingProxyType({"unit_of_measurement": "%"}),
            ),
        }
        hass = types.SimpleNamespace(
            states=types.SimpleNamespace(get=lambda eid: states_map.get(eid))
        )
        sensors = [
            {"_id": "s_pres", "title": "Luftdruck", "sensorType": "WS90", "unit": "Pa"},
            {"_id": "s_rain", "title": "Rain", "sensorType": "WS90", "unit": "mm"},
            {"_id": "s_hum", "title": "Humidity", "sensorType": "WS90", "unit": "%"},
        ]
        mappings = {
            "sensor.ws90_pressure": "s_pres",
            "sensor.ws90_rain": "s_rain",
            "sensor.ws90_hum": "s_hum",
        }
        units_map = {"s_pres": "Pa", "s_rain": "mm", "s_hum": "%"}

        payload, summary = _build_push_preview(hass, sensors, mappings, units_map)  # type: ignore[arg-type]
        self.assertEqual(payload, {"s_pres": 101325.0, "s_rain": 2.5})
        self.assertIn("1013.25 hPa → **101325.0 Pa**", summary)
        self.assertIn("⚠️ 2.5 mm/h ≠ mm", summary)
        self.assertIn("— (unavailable)", summary)

        flow = OpenSenseMapConfigFlow()
        flow.hass = hass  # type: ignore[assignment]
        flow.station_id = "5cd9440aff898b001a3ba6c0"
        flow.station_name = "Test Box"
        flow.pull_enabled = False
        flow.push_enabled = True
        flow.api_key = "wrong-key"
        flow.station_sensors = sensors
        flow.push_mappings = dict(mappings)
        flow.push_sensor_units = dict(units_map)

        forms: list[dict] = []
        menus: list[dict] = []
        created: list[dict] = []
        flow.async_show_form = lambda **kw: (forms.append(kw), kw)[1]  # type: ignore[method-assign]
        flow.async_show_menu = lambda **kw: (menus.append(kw), kw)[1]  # type: ignore[method-assign]
        flow.async_create_entry = lambda **kw: (created.append(kw), kw)[1]  # type: ignore[method-assign]

        async def _run() -> None:
            # Failed test push (HTTP 401)
            with patch(
                "custom_components.opensensemap_advanced.config_flow._async_send_test_push",
                return_value=(False, "HTTP 401 (API key / unauthorized)"),
            ):
                await flow.async_step_push_test_send()

            # Edit API key keeps mappings intact and returns to push_test
            await flow.async_step_push_edit_api_key()
            await flow.async_step_push_edit_api_key({"api_key": "good-key"})

            # Successful test push
            with patch(
                "custom_components.opensensemap_advanced.config_flow._async_send_test_push",
                return_value=(True, None),
            ):
                await flow.async_step_push_test_send()

            # Remap preserves previous selections as prefill
            await flow.async_step_push_remap()

        asyncio.run(_run())

        self.assertEqual(menus[0]["step_id"], "push_test_failed")
        self.assertIn("HTTP 401", menus[0]["description_placeholders"]["error_detail"])
        self.assertEqual(forms[0]["step_id"], "push_edit_api_key")
        self.assertEqual(flow.api_key, "good-key")
        self.assertEqual(menus[1]["step_id"], "push_test")
        self.assertEqual(menus[2]["step_id"], "push_test_ok")
        self.assertEqual(menus[2]["description_placeholders"]["uploaded_count"], "2")
        self.assertEqual(menus[2]["menu_options"][0], "push_continue")
        self.assertEqual(flow._prefill_mappings, mappings)
        self.assertEqual(forms[1]["step_id"], "push_config")

    def test_zero_mappings_skips_push_test(self) -> None:
        flow = OpenSenseMapConfigFlow()
        flow.station_id = "5cd9440aff898b001a3ba6c0"
        flow.station_name = "Test Box"
        flow.pull_enabled = False
        flow.push_enabled = True
        flow.api_key = "secret"
        flow.station_sensors = [
            {"_id": "s_pres", "title": "Luftdruck", "sensorType": "WS90", "unit": "hPa"},
        ]

        menus: list[dict] = []
        created: list[dict] = []
        flow.async_show_form = lambda **kw: kw  # type: ignore[method-assign]
        flow.async_show_menu = lambda **kw: (menus.append(kw), kw)[1]  # type: ignore[method-assign]
        flow.async_create_entry = lambda **kw: (created.append(kw), kw)[1]  # type: ignore[method-assign]

        async def _run() -> None:
            await flow.async_step_push_config()
            await flow.async_step_push_config({})

        asyncio.run(_run())

        self.assertEqual(menus, [])
        self.assertEqual(len(created), 1)


class TestPushManagerInitialPushAndUnits(unittest.TestCase):
    """Tests for initial push seeding, unit conversion, and one-time mismatch warnings."""

    def test_initial_push_converts_units_and_skips_unavailable(self) -> None:
        states_map = {
            "sensor.ws90_pressure": types.SimpleNamespace(
                state="1013.25",
                attributes=types.MappingProxyType({"unit_of_measurement": "hPa"}),
            ),
            "sensor.ws90_temp": types.SimpleNamespace(
                state="unavailable",
                attributes=types.MappingProxyType({"unit_of_measurement": "°C"}),
            ),
            "sensor.bad_unit": types.SimpleNamespace(
                state="12.5",
                attributes=types.MappingProxyType({"unit_of_measurement": "mm/h"}),
            ),
        }
        hass = types.SimpleNamespace(
            states=types.SimpleNamespace(get=lambda eid: states_map.get(eid))
        )
        entry = types.SimpleNamespace(entry_id="entry_1")
        scheduled: list[float] = []

        def fake_call_later(_hass, delay, _cb):
            scheduled.append(delay)
            return lambda: None

        def fake_track(_hass, _eid, _cb):
            return lambda: None

        mgr = OpenSenseMapPushManager(
            hass,  # type: ignore[arg-type]
            entry,  # type: ignore[arg-type]
            "5cd9440aff898b001a3ba6c0",
            "api-key",
            {
                "sensor.ws90_pressure": "s_pres",
                "sensor.ws90_temp": "s_temp",
                "sensor.bad_unit": "s_rain",
            },
            60,
            sensor_units={"s_pres": "Pa", "s_temp": "°C", "s_rain": "mm"},
        )

        with (
            patch(
                "custom_components.opensensemap_advanced.async_call_later",
                side_effect=fake_call_later,
            ),
            patch(
                "custom_components.opensensemap_advanced.async_track_state_change_event",
                side_effect=fake_track,
            ),
            self.assertLogs(
                "custom_components.opensensemap_advanced", level="WARNING"
            ) as cm,
        ):
            mgr.start()
            # Triggering the incompatible sensor again should NOT duplicate the warning
            mgr._buffer_state("sensor.bad_unit", states_map["sensor.bad_unit"])

        self.assertEqual(scheduled, [5.0])
        self.assertAlmostEqual(mgr._buffer["s_pres"], 101325.0)
        self.assertNotIn("s_temp", mgr._buffer)
        self.assertAlmostEqual(mgr._buffer["s_rain"], 12.5)
        mismatch_warnings = [m for m in cm.output if "Unit mismatch" in m]
        self.assertEqual(len(mismatch_warnings), 1)

    def test_start_does_not_schedule_when_no_valid_initial_states(self) -> None:
        hass = types.SimpleNamespace(
            states=types.SimpleNamespace(
                get=lambda _eid: types.SimpleNamespace(state="unknown", attributes={})
            )
        )
        entry = types.SimpleNamespace(entry_id="entry_1")
        scheduled: list[float] = []

        mgr = OpenSenseMapPushManager(
            hass,  # type: ignore[arg-type]
            entry,  # type: ignore[arg-type]
            "5cd9440aff898b001a3ba6c0",
            "api-key",
            {"sensor.ws90_temp": "s_temp"},
            60,
        )
        with (
            patch(
                "custom_components.opensensemap_advanced.async_call_later",
                side_effect=lambda _h, d, _cb: (scheduled.append(d), lambda: None)[1],
            ),
            patch(
                "custom_components.opensensemap_advanced.async_track_state_change_event",
                return_value=lambda: None,
            ),
        ):
            mgr.start()

        self.assertEqual(scheduled, [])
        self.assertEqual(mgr._buffer, {})


if __name__ == "__main__":
    unittest.main()
