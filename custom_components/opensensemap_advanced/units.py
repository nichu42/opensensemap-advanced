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

"""Pure-Python unit conversion helpers for Push Mode uploads."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

ConversionStatus = Literal["unchanged", "converted", "incompatible"]


@dataclass(frozen=True)
class UnitConversionResult:
    """Result of attempting to convert a measurement between two units."""

    value: float
    status: ConversionStatus
    source_unit: str | None = None
    target_unit: str | None = None


_TEMPERATURE_UNITS: dict[str, str] = {
    "°c": "C",
    "c": "C",
    "degc": "C",
    "celsius": "C",
    "°f": "F",
    "f": "F",
    "degf": "F",
    "fahrenheit": "F",
    "k": "K",
    "kelvin": "K",
}

# Maps normalized unit key -> (dimension, factor_to_base_unit)
_LINEAR_UNITS: dict[str, tuple[str, float]] = {
    # Pressure (base: Pa)
    "pa": ("pressure", 1.0),
    "hpa": ("pressure", 100.0),
    "mbar": ("pressure", 100.0),
    "kpa": ("pressure", 1000.0),
    "cbar": ("pressure", 1000.0),
    "bar": ("pressure", 100000.0),
    "psi": ("pressure", 6894.757293168361),
    "inhg": ("pressure", 3386.388666666667),
    "mmhg": ("pressure", 133.322387415),
    # Speed / wind speed (base: m/s)
    "m/s": ("speed", 1.0),
    "mps": ("speed", 1.0),
    "km/h": ("speed", 1.0 / 3.6),
    "kmh": ("speed", 1.0 / 3.6),
    "kph": ("speed", 1.0 / 3.6),
    "mph": ("speed", 0.44704),
    "mi/h": ("speed", 0.44704),
    "kn": ("speed", 1852.0 / 3600.0),
    "kt": ("speed", 1852.0 / 3600.0),
    "kts": ("speed", 1852.0 / 3600.0),
    "knots": ("speed", 1852.0 / 3600.0),
    "ft/s": ("speed", 0.3048),
    # Length / precipitation (base: m)
    "mm": ("length", 0.001),
    "cm": ("length", 0.01),
    "m": ("length", 1.0),
    "km": ("length", 1000.0),
    "in": ("length", 0.0254),
    "inch": ("length", 0.0254),
    "inches": ("length", 0.0254),
    "ft": ("length", 0.3048),
    # Precipitation rate (base: mm/h)
    "mm/h": ("precipitation_rate", 1.0),
    "mm/hr": ("precipitation_rate", 1.0),
    "in/h": ("precipitation_rate", 25.4),
    "in/hr": ("precipitation_rate", 25.4),
    # Electric potential (base: V)
    "mv": ("voltage", 0.001),
    "v": ("voltage", 1.0),
    # Mass concentration (base: µg/m³)
    "µg/m3": ("mass_concentration", 1.0),
    "ug/m3": ("mass_concentration", 1.0),
    "mg/m3": ("mass_concentration", 1000.0),
    "g/m3": ("mass_concentration", 1000000.0),
    # Gas ratio (base: ppm)
    "ppm": ("gas_ratio", 1.0),
    "ppb": ("gas_ratio", 0.001),
    # Irradiance (base: W/m²)
    "w/m2": ("irradiance", 1.0),
    "kw/m2": ("irradiance", 1000.0),
    "µw/cm2": ("irradiance", 0.01),
    "uw/cm2": ("irradiance", 0.01),
    "mw/cm2": ("irradiance", 10.0),
    # Equivalent aliases (factor 1.0)
    "lx": ("illuminance", 1.0),
    "lux": ("illuminance", 1.0),
    "%": ("percentage", 1.0),
    "percent": ("percentage", 1.0),
    "%rh": ("percentage", 1.0),
    "°": ("angle", 1.0),
    "deg": ("angle", 1.0),
    "degrees": ("angle", 1.0),
}


def _normalize_unit_key(unit: str | None) -> str:
    """Normalize a unit string for comparison and lookup."""
    if not isinstance(unit, str):
        return ""
    cleaned = unit.strip().lower()
    if not cleaned:
        return ""
    cleaned = (
        cleaned.replace("\u03bc", "\u00b5")  # Greek mu -> micro sign
        .replace("\u00b2", "2")
        .replace("\u00b3", "3")
    )
    cleaned = "".join(cleaned.split())
    return cleaned


def _convert_temperature(value: float, src: str, tgt: str) -> float:
    """Convert temperature between C, F, and K."""
    if src == "F":
        celsius = (value - 32.0) * 5.0 / 9.0
    elif src == "K":
        celsius = value - 273.15
    else:
        celsius = value

    if tgt == "F":
        return celsius * 9.0 / 5.0 + 32.0
    if tgt == "K":
        return celsius + 273.15
    return celsius


def convert_measurement(
    value: float,
    source_unit: str | None,
    target_unit: str | None,
) -> UnitConversionResult:
    """Convert a numeric measurement from source_unit to target_unit when supported.

    Returns status="unchanged" if units are missing or equivalent,
    status="converted" if converted between compatible units, or
    status="incompatible" (with the original value) if units differ and
    cannot be converted automatically.
    """
    src_key = _normalize_unit_key(source_unit)
    tgt_key = _normalize_unit_key(target_unit)

    if not src_key or not tgt_key or src_key == tgt_key:
        return UnitConversionResult(value, "unchanged", source_unit, target_unit)

    src_temp = _TEMPERATURE_UNITS.get(src_key)
    tgt_temp = _TEMPERATURE_UNITS.get(tgt_key)
    if src_temp is not None and tgt_temp is not None:
        if src_temp == tgt_temp:
            return UnitConversionResult(value, "unchanged", source_unit, target_unit)
        converted = round(_convert_temperature(value, src_temp, tgt_temp), 6)
        return UnitConversionResult(converted, "converted", source_unit, target_unit)

    src_linear = _LINEAR_UNITS.get(src_key)
    tgt_linear = _LINEAR_UNITS.get(tgt_key)
    if (
        src_linear is not None
        and tgt_linear is not None
        and src_linear[0] == tgt_linear[0]
    ):
        if src_linear[1] == tgt_linear[1]:
            return UnitConversionResult(value, "unchanged", source_unit, target_unit)
        converted = round(value * (src_linear[1] / tgt_linear[1]), 6)
        return UnitConversionResult(converted, "converted", source_unit, target_unit)

    return UnitConversionResult(value, "incompatible", source_unit, target_unit)
