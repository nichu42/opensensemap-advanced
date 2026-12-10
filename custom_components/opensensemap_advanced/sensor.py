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

"""Sensor platform for the openSenseMap Advanced integration."""

from __future__ import annotations

from datetime import datetime
from typing import Any, override

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import (
    CONCENTRATION_MICROGRAMS_PER_CUBIC_METER,
    CONCENTRATION_PARTS_PER_MILLION,
    LIGHT_LUX,
    PERCENTAGE,
    EntityCategory,
    UnitOfLength,
    UnitOfPressure,
    UnitOfSpeed,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .aqi import AQI_SYSTEMS, has_pm_sensor
from .const import CONF_AQI_ENABLED, CONF_STATION_ID, DEFAULT_AQI_ENABLED, DOMAIN
from .coordinator import OpenSenseMapConfigEntry, OpenSenseMapCoordinator


def _determine_device_class_and_unit(
    title: str, unit: str
) -> tuple[SensorDeviceClass | None, str | None]:
    """Map sensor titles/units to Home Assistant device classes and valid canonical units.

    Only returns a SensorDeviceClass when the unit can be normalized to a unit
    accepted by Home Assistant for that device class, preventing ValueError
    crashes on unusual station unit strings.
    """
    title_lower = title.lower()
    raw_unit = unit.strip()
    unit_lower = raw_unit.lower()

    # Temperature mapping
    if unit_lower in ("°c", "c", "degc", "celsius"):
        return SensorDeviceClass.TEMPERATURE, UnitOfTemperature.CELSIUS
    if unit_lower in ("°f", "f", "degf", "fahrenheit"):
        return SensorDeviceClass.TEMPERATURE, UnitOfTemperature.FAHRENHEIT
    if unit_lower in ("k", "kelvin") and (
        "temp" in title_lower or unit_lower == "kelvin"
    ):
        return SensorDeviceClass.TEMPERATURE, UnitOfTemperature.KELVIN

    # Humidity mapping
    if unit_lower in ("%", "percent", "% rh", "%rh") and (
        "humidity" in title_lower
        or "feuchte" in title_lower
        or "feuchtigkeit" in title_lower
    ):
        return SensorDeviceClass.HUMIDITY, PERCENTAGE

    # Atmospheric Pressure mapping
    pressure_units = {
        "hpa": UnitOfPressure.HPA,
        "pa": UnitOfPressure.PA,
        "kpa": UnitOfPressure.KPA,
        "bar": UnitOfPressure.BAR,
        "mbar": UnitOfPressure.MBAR,
        "psi": UnitOfPressure.PSI,
    }
    if unit_lower in pressure_units:
        return SensorDeviceClass.PRESSURE, pressure_units[unit_lower]

    # Illuminance mapping
    if unit_lower in ("lx", "lux"):
        return SensorDeviceClass.ILLUMINANCE, LIGHT_LUX

    # Particulate Matter mapping (handles both U+00B5 micro sign and U+03BC Greek mu)
    if unit_lower in ("µg/m³", "μg/m³", "ug/m³", "µg/m3", "μg/m3", "ug/m3"):
        if (
            "pm2.5" in title_lower
            or "pm25" in title_lower
            or "pm2_5" in title_lower
            or "pm 2.5" in title_lower
        ):
            return SensorDeviceClass.PM25, CONCENTRATION_MICROGRAMS_PER_CUBIC_METER
        if "pm10" in title_lower or "pm 10" in title_lower:
            return SensorDeviceClass.PM10, CONCENTRATION_MICROGRAMS_PER_CUBIC_METER
        if "pm1" in title_lower or "pm 1" in title_lower:
            return SensorDeviceClass.PM1, CONCENTRATION_MICROGRAMS_PER_CUBIC_METER

    # Carbon Dioxide mapping
    if unit_lower == "ppm" and "co2" in title_lower:
        return SensorDeviceClass.CO2, CONCENTRATION_PARTS_PER_MILLION

    # Wind Speed mapping
    wind_units = {
        "m/s": UnitOfSpeed.METERS_PER_SECOND,
        "km/h": UnitOfSpeed.KILOMETERS_PER_HOUR,
        "kmh": UnitOfSpeed.KILOMETERS_PER_HOUR,
        "mph": UnitOfSpeed.MILES_PER_HOUR,
        "kts": UnitOfSpeed.KNOTS,
        "kn": UnitOfSpeed.KNOTS,
        "kt": UnitOfSpeed.KNOTS,
        "knots": UnitOfSpeed.KNOTS,
    }
    if unit_lower in wind_units:
        return SensorDeviceClass.WIND_SPEED, wind_units[unit_lower]

    return None, raw_unit or None


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OpenSenseMapConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up openSenseMap sensors dynamically from a config entry."""
    # Check if pulling is enabled for this entry
    if not entry.options.get("pull_enabled", entry.data.get("pull_enabled", True)):
        return

    coordinator = entry.runtime_data.coordinator
    if not coordinator or not coordinator.data:
        return

    # Add entities for all sensors configured on the station
    entities: list[SensorEntity] = [
        OpenSenseMapSensor(coordinator, sensor_id)
        for sensor_id in coordinator.data.sensors
    ]

    # Add the locally computed Air Quality Index sensor when enabled and PM sensors exist
    aqi_enabled = entry.options.get(
        CONF_AQI_ENABLED,
        entry.data.get(CONF_AQI_ENABLED, DEFAULT_AQI_ENABLED),
    )
    station_has_pm = has_pm_sensor(
        sensor.title for sensor in coordinator.data.sensors.values()
    )
    if aqi_enabled and (coordinator.data.aqi is not None or station_has_pm):
        entities.append(OpenSenseMapAqiSensor(coordinator))
    elif not aqi_enabled:
        # Clean up previously created AQI entity if the user disabled it in options
        entity_reg = er.async_get(hass)
        aqi_unique_id = f"opensensemap_aqi_{entry.data[CONF_STATION_ID]}"
        if existing_entity_id := entity_reg.async_get_entity_id(
            "sensor", DOMAIN, aqi_unique_id
        ):
            entity_reg.async_remove(existing_entity_id)

    # Add diagnostic sensors (all fed from coordinator.data, zero extra API calls):
    # - Station status (enabled by default; exposes all station metadata as attributes)
    # - Exposure, Created, Elevation, Description (only created when present on the station)
    # - Last measurement (enabled by default; updates only when the station publishes new data)
    # - Last successful update (disabled by default; for troubleshooting polling/connectivity)
    entities.append(OpenSenseMapStationStatusSensor(coordinator))
    if coordinator.data.exposure:
        entities.append(OpenSenseMapExposureSensor(coordinator))
    if coordinator.data.created_at is not None:
        entities.append(OpenSenseMapCreatedAtSensor(coordinator))
    if coordinator.data.elevation is not None:
        entities.append(OpenSenseMapElevationSensor(coordinator))
    if coordinator.data.description:
        entities.append(OpenSenseMapDescriptionSensor(coordinator))
    entities.append(OpenSenseMapLastMeasurementSensor(coordinator))
    entities.append(OpenSenseMapLastUpdateSensor(coordinator))

    async_add_entities(entities)


def _station_device_info(coordinator: OpenSenseMapCoordinator) -> DeviceInfo:
    """Build shared DeviceInfo for all entities belonging to a station."""
    return DeviceInfo(
        identifiers={(DOMAIN, coordinator.station_id)},
        name=coordinator.data.name,
        model=coordinator.data.model,
        manufacturer="openSenseMap",
        serial_number=coordinator.station_id,
        configuration_url=f"https://opensensemap.org/explore/{coordinator.station_id}",
    )


class OpenSenseMapSensor(CoordinatorEntity[OpenSenseMapCoordinator], SensorEntity):
    """Sensor entity representing a single dynamic measurement from an openSenseMap station."""

    _attr_attribution = "Data provided by openSenseMap"
    _attr_has_entity_name = True

    def __init__(self, coordinator: OpenSenseMapCoordinator, sensor_id: str) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self.sensor_id = sensor_id

        # Use the station ID and sensor ID to generate a unique ID
        self._attr_unique_id = f"opensensemap_sensor_{sensor_id}"

        # Populate static attributes from the initial fetch configurations
        sensor_config = coordinator.data.sensors[sensor_id]
        self._attr_name = sensor_config.title
        device_class, normalized_unit = _determine_device_class_and_unit(
            sensor_config.title, sensor_config.unit
        )
        self._attr_device_class = device_class
        self._attr_native_unit_of_measurement = normalized_unit
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    @override
    def native_value(self) -> float | None:
        """Return the current sensor value."""
        # Safeguard if sensor list dynamically changes or is empty
        if self.sensor_id not in self.coordinator.data.sensors:
            return None
        return self.coordinator.data.sensors[self.sensor_id].value

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional info about the sensor."""
        if self.sensor_id not in self.coordinator.data.sensors:
            return {}
        sensor_config = self.coordinator.data.sensors[self.sensor_id]
        return {
            "sensor_id": self.sensor_id,
            "sensor_type": sensor_config.sensor_type,
            "last_measurement": sensor_config.created_at,
            "last_successful_update": self.coordinator.last_update_success_time,
        }

    @property
    @override
    def device_info(self) -> DeviceInfo:
        """Return device details linking all sensors to a single station device."""
        return _station_device_info(self.coordinator)


class OpenSenseMapAqiSensor(CoordinatorEntity[OpenSenseMapCoordinator], SensorEntity):
    """Virtual sensor for the locally computed Air Quality Index (InstantCast)."""

    _attr_attribution = "AQI computed locally from openSenseMap PM readings"
    _attr_has_entity_name = True
    _attr_translation_key = "aqi"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: OpenSenseMapCoordinator) -> None:
        """Initialize the AQI sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"opensensemap_aqi_{coordinator.station_id}"
        device_class = getattr(SensorDeviceClass, "AQI", None)
        if device_class is not None:
            self._attr_device_class = device_class

    @property
    @override
    def native_value(self) -> int | None:
        """Return the numeric AQI (None for qualitative EU EAQI bands)."""
        aqi = self.coordinator.data.aqi
        if aqi is None or aqi.value is None:
            return None
        return int(aqi.value + 0.5)

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return AQI band details."""
        aqi = self.coordinator.data.aqi
        if aqi is None:
            return {}
        return {
            "aqi_label": aqi.label,
            "aqi_system": AQI_SYSTEMS.get(aqi.system, aqi.system),
            "aqi_color": aqi.color_hex,
            "pm25_value": aqi.pm25_value,
            "pm10_value": aqi.pm10_value,
            "last_successful_update": self.coordinator.last_update_success_time,
        }

    @property
    @override
    def device_info(self) -> DeviceInfo:
        """Return device details linking the AQI sensor to the station device."""
        return _station_device_info(self.coordinator)


class OpenSenseMapStationStatusSensor(
    CoordinatorEntity[OpenSenseMapCoordinator], SensorEntity
):
    """Diagnostic sensor exposing station status and metadata attributes."""

    _attr_attribution = "Data provided by openSenseMap"
    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "station_status"

    def __init__(self, coordinator: OpenSenseMapCoordinator) -> None:
        """Initialize the station status diagnostic sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"opensensemap_station_status_{coordinator.station_id}"

    @property
    @override
    def native_value(self) -> str | None:
        """Return the station status reported by openSenseMap (e.g. active/inactive)."""
        return self.coordinator.data.status

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return all available station-level metadata."""
        data = self.coordinator.data
        attrs: dict[str, Any] = {
            "station_id": data.station_id,
            "sensor_count": len(data.sensors),
        }
        if data.exposure:
            attrs["exposure"] = data.exposure
        if data.model:
            attrs["model"] = data.model
        if isinstance(data.coordinates, list) and len(data.coordinates) >= 2:
            attrs["longitude"] = data.coordinates[0]
            attrs["latitude"] = data.coordinates[1]
        if data.elevation is not None:
            attrs["elevation"] = data.elevation
        if data.grouptag:
            attrs["grouptag"] = data.grouptag
        if data.description:
            attrs["description"] = data.description
        if data.website:
            attrs["website"] = data.website
        if data.created_at is not None:
            attrs["created_at"] = data.created_at
        return attrs

    @property
    @override
    def device_info(self) -> DeviceInfo:
        """Return device details linking the sensor to the station device."""
        return _station_device_info(self.coordinator)


class OpenSenseMapExposureSensor(
    CoordinatorEntity[OpenSenseMapCoordinator], SensorEntity
):
    """Diagnostic sensor showing station exposure (outdoor/indoor/mobile)."""

    _attr_attribution = "Data provided by openSenseMap"
    _attr_has_entity_name = True
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["indoor", "outdoor", "mobile", "unknown"]
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "exposure"

    def __init__(self, coordinator: OpenSenseMapCoordinator) -> None:
        """Initialize the exposure diagnostic sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"opensensemap_exposure_{coordinator.station_id}"

    @property
    @override
    def native_value(self) -> str | None:
        """Return the station exposure value."""
        val = (self.coordinator.data.exposure or "").lower().strip()
        return val if val in self._attr_options else ("unknown" if val else None)

    @property
    @override
    def device_info(self) -> DeviceInfo:
        """Return device details linking the sensor to the station device."""
        return _station_device_info(self.coordinator)


class OpenSenseMapCreatedAtSensor(
    CoordinatorEntity[OpenSenseMapCoordinator], SensorEntity
):
    """Diagnostic sensor showing when the senseBox was registered on openSenseMap."""

    _attr_attribution = "Data provided by openSenseMap"
    _attr_has_entity_name = True
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "created_at"

    def __init__(self, coordinator: OpenSenseMapCoordinator) -> None:
        """Initialize the creation timestamp diagnostic sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"opensensemap_created_at_{coordinator.station_id}"

    @property
    @override
    def native_value(self) -> datetime | None:
        """Return the station creation timestamp."""
        return self.coordinator.data.created_at

    @property
    @override
    def device_info(self) -> DeviceInfo:
        """Return device details linking the sensor to the station device."""
        return _station_device_info(self.coordinator)


class OpenSenseMapElevationSensor(
    CoordinatorEntity[OpenSenseMapCoordinator], SensorEntity
):
    """Diagnostic sensor showing station elevation in metres."""

    _attr_attribution = "Data provided by openSenseMap"
    _attr_has_entity_name = True
    _attr_device_class = SensorDeviceClass.DISTANCE
    _attr_native_unit_of_measurement = UnitOfLength.METERS
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "elevation"

    def __init__(self, coordinator: OpenSenseMapCoordinator) -> None:
        """Initialize the elevation diagnostic sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"opensensemap_elevation_{coordinator.station_id}"

    @property
    @override
    def native_value(self) -> float | None:
        """Return the station elevation in metres."""
        return self.coordinator.data.elevation

    @property
    @override
    def device_info(self) -> DeviceInfo:
        """Return device details linking the sensor to the station device."""
        return _station_device_info(self.coordinator)


class OpenSenseMapDescriptionSensor(
    CoordinatorEntity[OpenSenseMapCoordinator], SensorEntity
):
    """Diagnostic sensor showing the station's description from openSenseMap."""

    _attr_attribution = "Data provided by openSenseMap"
    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "description"

    def __init__(self, coordinator: OpenSenseMapCoordinator) -> None:
        """Initialize the description diagnostic sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"opensensemap_description_{coordinator.station_id}"

    @property
    @override
    def native_value(self) -> str | None:
        """Return the station description (truncated to HA's 255-char state limit)."""
        desc = self.coordinator.data.description
        if not desc:
            return None
        cleaned = " ".join(desc.split())
        if len(cleaned) <= 255:
            return cleaned
        return f"{cleaned[:252]}..."

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Include the untruncated description when longer than 255 characters."""
        desc = self.coordinator.data.description
        if desc and len(" ".join(desc.split())) > 255:
            return {"full_description": desc}
        return {}

    @property
    @override
    def device_info(self) -> DeviceInfo:
        """Return device details linking the sensor to the station device."""
        return _station_device_info(self.coordinator)


class OpenSenseMapLastMeasurementSensor(
    CoordinatorEntity[OpenSenseMapCoordinator], SensorEntity
):
    """Timestamp of the most recent measurement published by the senseBox."""

    _attr_attribution = "Data provided by openSenseMap"
    _attr_has_entity_name = True
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "last_measurement"

    def __init__(self, coordinator: OpenSenseMapCoordinator) -> None:
        """Initialize the last measurement timestamp sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"opensensemap_last_measurement_{coordinator.station_id}"

    @property
    @override
    def native_value(self) -> datetime | None:
        """Return the newest measurement timestamp across all station sensors."""
        return max(
            (
                sensor.created_at
                for sensor in self.coordinator.data.sensors.values()
                if sensor.created_at is not None
            ),
            default=None,
        )

    @property
    @override
    def device_info(self) -> DeviceInfo:
        """Return device details linking the sensor to the station device."""
        return _station_device_info(self.coordinator)


class OpenSenseMapLastUpdateSensor(
    CoordinatorEntity[OpenSenseMapCoordinator], SensorEntity
):
    """Timestamp of the last successful poll from openSenseMap (disabled by default)."""

    _attr_attribution = "Data provided by openSenseMap"
    _attr_has_entity_name = True
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_translation_key = "last_successful_update"

    def __init__(self, coordinator: OpenSenseMapCoordinator) -> None:
        """Initialize the last successful update diagnostic sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = (
            f"opensensemap_last_successful_update_{coordinator.station_id}"
        )

    @property
    @override
    def native_value(self) -> datetime | None:
        """Return the last successful coordinator update timestamp."""
        return self.coordinator.last_update_success_time

    @property
    @override
    def device_info(self) -> DeviceInfo:
        """Return device details linking the sensor to the station device."""
        return _station_device_info(self.coordinator)
