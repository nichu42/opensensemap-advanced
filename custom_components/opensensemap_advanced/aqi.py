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

"""Local Air Quality Index calculation, ported from BoxViewer.

Computes an InstantCast AQI (single latest measurement through standard
breakpoints) from the station's PM2.5/PM10 readings. No extra API calls:
only the particulate matter values already fetched for pull mode are used.

Supported systems (same six as BoxViewer, same breakpoints and colors):
US EPA (default), UK DAQI, EU EAQI (qualitative bands, no numeric index),
Canada AQHI (PM2.5 only), India AQI, China AQI.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Iterable

DEFAULT_AQI_SYSTEM = "US_EPA"

AQI_SYSTEMS: dict[str, str] = {
    "US_EPA": "US EPA AQI",
    "UK_DAQI": "UK DAQI",
    "EU_EAQI": "European EAQI",
    "CANADA_AQHI": "Canada AQHI",
    "INDIA_AQI": "India AQI",
    "CHINA_AQI": "China AQI",
}

AQI_SYSTEM_CODES: list[str] = list(AQI_SYSTEMS)


@dataclass
class AqiResult:
    """Result of an AQI calculation."""

    value: float | None  # Numeric index score (None for qualitative EU EAQI)
    label: str  # e.g. "Good", "Moderate"
    color_hex: str  # e.g. "#00E400"
    available: bool = True


def _kround(value: float) -> int:
    """Round half up (matches Kotlin roundToInt used in BoxViewer)."""
    return int(math.floor(value + 0.5))


def _round1(value: float) -> float:
    """Round to one decimal place, half up."""
    return _kround(value * 10.0) / 10.0


def _interpolate(
    concentration: float,
    conc_low: float,
    conc_high: float,
    index_low: float,
    index_high: float,
) -> float:
    """Linear interpolation between two breakpoints."""
    return ((index_high - index_low) / (conc_high - conc_low)) * (
        concentration - conc_low
    ) + index_low


def severity_level(label: str) -> int:
    """Severity rank for a band label (used to pick the worst EU EAQI band)."""
    return {
        "Very Good": 1,
        "Good": 2,
        "Satisfactory": 2,
        "Low Risk (1)": 2,
        "Low Risk (2)": 2,
        "Low Risk (3)": 2,
        "Fair": 3,
        "Moderate": 3,
        "Moderate Risk (4)": 3,
        "Moderate Risk (5)": 3,
        "Moderate Risk (6)": 3,
        "Moderately Polluted": 3,
        "Poor": 4,
        "Unhealthy for Sensitive Groups": 4,
        "High Risk (7)": 4,
        "High Risk (8)": 4,
        "High Risk (9)": 4,
        "High Risk (10)": 4,
        "Very Poor": 5,
        "Unhealthy": 5,
        "Very Unhealthy": 5,
        "Heavily Polluted": 5,
        "Very High Risk (10+)": 5,
        "Extremely Poor": 6,
        "Hazardous": 6,
        "Severe": 6,
        "Severely Polluted": 6,
    }.get(label, 0)


def calculate_instant(
    value: float | None, pm_type: str, system: str
) -> AqiResult:
    """Translate a single PM measurement into an AQI (InstantCast)."""
    if value is None or value < 0.0:
        return AqiResult(None, "N/A", "#64748B", available=False)
    if system not in AQI_SYSTEMS:
        system = DEFAULT_AQI_SYSTEM

    clean_pm = pm_type.lower().strip()
    is_pm25 = "2.5" in clean_pm or "25" in clean_pm
    is_pm10 = not is_pm25 and ("10" in clean_pm or "pm10" in clean_pm)
    if not is_pm25 and not is_pm10:
        return AqiResult(None, "N/A", "#64748B", available=False)

    if system == "US_EPA":
        return _us_epa(value, is_pm25)
    if system == "UK_DAQI":
        return _uk_daqi(value, is_pm25)
    if system == "EU_EAQI":
        return _eu_eaqi(value, is_pm25)
    if system == "CANADA_AQHI":
        return _canada_aqhi(value, is_pm25)
    if system == "INDIA_AQI":
        return _india_aqi(value, is_pm25)
    return _china_aqi(value, is_pm25)


def has_pm_sensor(titles: Iterable[str]) -> bool:
    """Return True if any sensor title corresponds to PM2.5 or PM10."""
    for title in titles:
        title_lower = title.lower()
        if (
            "pm10" in title_lower
            or "pm 10" in title_lower
            or "pm2.5" in title_lower
            or "pm25" in title_lower
            or "pm2_5" in title_lower
            or "pm 2.5" in title_lower
        ):
            return True
    return False


def find_pm_values(
    readings: Iterable[tuple[str, str, float | None]],
) -> tuple[float | None, float | None]:
    """Pick PM2.5/PM10 values from (title, unit, value) sensor readings.

    Matches sensors explicitly titled for PM2.5 or PM10 so other µg/m³
    pollutants (PM1, NO2, O3, SO2, etc.) are never mistaken for PM2.5.
    """
    pm25: float | None = None
    pm10: float | None = None
    for title, _unit, reading_value in readings:
        title_lower = title.lower()
        if reading_value is None or not math.isfinite(reading_value):
            continue
        if "pm10" in title_lower or "pm 10" in title_lower:
            if pm10 is None:
                pm10 = reading_value
        elif (
            "pm2.5" in title_lower
            or "pm25" in title_lower
            or "pm2_5" in title_lower
            or "pm 2.5" in title_lower
        ):
            if pm25 is None:
                pm25 = reading_value
    return pm25, pm10


def compute_aqi(
    pm25: float | None, pm10: float | None, system: str
) -> AqiResult | None:
    """Compute the worst-case AQI from PM2.5/PM10 values.

    Returns None when neither pollutant yields an available index.
    """
    if system not in AQI_SYSTEMS:
        system = DEFAULT_AQI_SYSTEM
    result25 = (
        calculate_instant(pm25, "pm2.5", system) if pm25 is not None else None
    )
    result10 = (
        calculate_instant(pm10, "pm10", system) if pm10 is not None else None
    )
    available25 = result25 is not None and result25.available
    available10 = result10 is not None and result10.available
    if available25 and available10:
        assert result25 is not None and result10 is not None
        if system == "EU_EAQI":
            if severity_level(result25.label) >= severity_level(result10.label):
                return result25
            return result10
        value25 = result25.value or 0.0
        value10 = result10.value or 0.0
        return result25 if value25 >= value10 else result10
    if available25:
        return result25
    if available10:
        return result10
    return None


def _us_epa(value: float, is_pm25: bool) -> AqiResult:
    if is_pm25:
        concentration = _round1(value)
        if concentration <= 9.0:
            return AqiResult(_interpolate(concentration, 0.0, 9.0, 0.0, 50.0), "Good", "#00E400")
        if concentration <= 35.4:
            return AqiResult(_interpolate(concentration, 9.1, 35.4, 51.0, 100.0), "Moderate", "#FFFF00")
        if concentration <= 55.4:
            return AqiResult(_interpolate(concentration, 35.5, 55.4, 101.0, 150.0), "Unhealthy for Sensitive Groups", "#FF7E00")
        if concentration <= 125.4:
            return AqiResult(_interpolate(concentration, 55.5, 125.4, 151.0, 200.0), "Unhealthy", "#FF0000")
        if concentration <= 225.4:
            return AqiResult(_interpolate(concentration, 125.5, 225.4, 201.0, 300.0), "Very Unhealthy", "#8F3F97")
        return AqiResult(_interpolate(concentration, 225.5, 325.4, 301.0, 500.0), "Hazardous", "#7E0023")
    concentration = float(_kround(value))
    if concentration <= 54.0:
        return AqiResult(_interpolate(concentration, 0.0, 54.0, 0.0, 50.0), "Good", "#00E400")
    if concentration <= 154.0:
        return AqiResult(_interpolate(concentration, 55.0, 154.0, 51.0, 100.0), "Moderate", "#FFFF00")
    if concentration <= 254.0:
        return AqiResult(_interpolate(concentration, 155.0, 254.0, 101.0, 150.0), "Unhealthy for Sensitive Groups", "#FF7E00")
    if concentration <= 354.0:
        return AqiResult(_interpolate(concentration, 255.0, 354.0, 151.0, 200.0), "Unhealthy", "#FF0000")
    if concentration <= 424.0:
        return AqiResult(_interpolate(concentration, 355.0, 424.0, 201.0, 300.0), "Very Unhealthy", "#8F3F97")
    return AqiResult(_interpolate(concentration, 425.0, 504.0, 301.0, 500.0), "Hazardous", "#7E0023")


def _uk_daqi(value: float, is_pm25: bool) -> AqiResult:
    concentration = _kround(value)
    if is_pm25:
        if concentration <= 11:
            return AqiResult(1.0, "Low (Level 1)", "#008000")
        if concentration <= 23:
            return AqiResult(2.0, "Low (Level 2)", "#008000")
        if concentration <= 35:
            return AqiResult(3.0, "Low (Level 3)", "#008000")
        if concentration <= 41:
            return AqiResult(4.0, "Moderate (Level 4)", "#FFFF00")
        if concentration <= 47:
            return AqiResult(5.0, "Moderate (Level 5)", "#FFFF00")
        if concentration <= 53:
            return AqiResult(6.0, "Moderate (Level 6)", "#FFFF00")
        if concentration <= 58:
            return AqiResult(7.0, "High (Level 7)", "#FF0000")
        if concentration <= 64:
            return AqiResult(8.0, "High (Level 8)", "#FF0000")
        if concentration <= 70:
            return AqiResult(9.0, "High (Level 9)", "#FF0000")
        return AqiResult(10.0, "Very High (Level 10)", "#800080")
    if concentration <= 16:
        return AqiResult(1.0, "Low (Level 1)", "#008000")
    if concentration <= 33:
        return AqiResult(2.0, "Low (Level 2)", "#008000")
    if concentration <= 50:
        return AqiResult(3.0, "Low (Level 3)", "#008000")
    if concentration <= 58:
        return AqiResult(4.0, "Moderate (Level 4)", "#FFFF00")
    if concentration <= 66:
        return AqiResult(5.0, "Moderate (Level 5)", "#FFFF00")
    if concentration <= 75:
        return AqiResult(6.0, "Moderate (Level 6)", "#FFFF00")
    if concentration <= 83:
        return AqiResult(7.0, "High (Level 7)", "#FF0000")
    if concentration <= 91:
        return AqiResult(8.0, "High (Level 8)", "#FF0000")
    if concentration <= 100:
        return AqiResult(9.0, "High (Level 9)", "#FF0000")
    return AqiResult(10.0, "Very High (Level 10)", "#800080")


def _eu_eaqi(value: float, is_pm25: bool) -> AqiResult:
    """European Air Quality Index (EEA bands 1–6: Very Good to Extremely Poor)."""
    concentration = _kround(value)
    if is_pm25:
        if concentration <= 5:
            return AqiResult(1.0, "Very Good", "#5AAA5F")
        if concentration <= 15:
            return AqiResult(2.0, "Good", "#A7D25C")
        if concentration <= 30:
            return AqiResult(3.0, "Moderate", "#ECD347")
        if concentration <= 50:
            return AqiResult(4.0, "Poor", "#EF9A3C")
        if concentration <= 140:
            return AqiResult(5.0, "Very Poor", "#E8665E")
        return AqiResult(6.0, "Extremely Poor", "#B765A2")
    if concentration <= 9:
        return AqiResult(1.0, "Very Good", "#5AAA5F")
    if concentration <= 27:
        return AqiResult(2.0, "Good", "#A7D25C")
    if concentration <= 54:
        return AqiResult(3.0, "Moderate", "#ECD347")
    if concentration <= 90:
        return AqiResult(4.0, "Poor", "#EF9A3C")
    if concentration <= 140:
        return AqiResult(5.0, "Very Poor", "#E8665E")
    return AqiResult(6.0, "Extremely Poor", "#B765A2")


def _canada_aqhi(value: float, is_pm25: bool) -> AqiResult:
    if not is_pm25:
        return AqiResult(None, "N/A", "#64748B", available=False)
    concentration = _kround(value)
    if concentration <= 10:
        return AqiResult(1.0, "Low Risk (1)", "#00E5FF")
    if concentration <= 20:
        return AqiResult(2.0, "Low Risk (2)", "#00E5FF")
    if concentration <= 30:
        return AqiResult(3.0, "Low Risk (3)", "#00E5FF")
    if concentration <= 40:
        return AqiResult(4.0, "Moderate Risk (4)", "#FBC02D")
    if concentration <= 50:
        return AqiResult(5.0, "Moderate Risk (5)", "#FBC02D")
    if concentration <= 60:
        return AqiResult(6.0, "Moderate Risk (6)", "#FBC02D")
    if concentration <= 70:
        return AqiResult(7.0, "High Risk (7)", "#E53935")
    if concentration <= 80:
        return AqiResult(8.0, "High Risk (8)", "#E53935")
    if concentration <= 90:
        return AqiResult(9.0, "High Risk (9)", "#E53935")
    if concentration <= 100:
        return AqiResult(10.0, "High Risk (10)", "#E53935")
    return AqiResult(11.0, "Very High Risk (10+)", "#8E24AA")


def _india_aqi(value: float, is_pm25: bool) -> AqiResult:
    concentration = float(_kround(value))
    if is_pm25:
        if concentration <= 30.0:
            return AqiResult(_interpolate(concentration, 0.0, 30.0, 0.0, 50.0), "Good", "#4CAF50")
        if concentration <= 60.0:
            return AqiResult(_interpolate(concentration, 31.0, 60.0, 51.0, 100.0), "Satisfactory", "#8BC34A")
        if concentration <= 90.0:
            return AqiResult(_interpolate(concentration, 61.0, 90.0, 101.0, 200.0), "Moderately Polluted", "#FFEB3B")
        if concentration <= 120.0:
            return AqiResult(_interpolate(concentration, 91.0, 120.0, 201.0, 300.0), "Poor", "#FF9800")
        if concentration <= 250.0:
            return AqiResult(_interpolate(concentration, 121.0, 250.0, 301.0, 400.0), "Very Poor", "#F44336")
        return AqiResult(_interpolate(concentration, 251.0, 350.0, 401.0, 500.0), "Severe", "#B71C1C")
    if concentration <= 50.0:
        return AqiResult(_interpolate(concentration, 0.0, 50.0, 0.0, 50.0), "Good", "#4CAF50")
    if concentration <= 100.0:
        return AqiResult(_interpolate(concentration, 51.0, 100.0, 51.0, 100.0), "Satisfactory", "#8BC34A")
    if concentration <= 250.0:
        return AqiResult(_interpolate(concentration, 101.0, 250.0, 101.0, 200.0), "Moderately Polluted", "#FFEB3B")
    if concentration <= 350.0:
        return AqiResult(_interpolate(concentration, 251.0, 350.0, 201.0, 300.0), "Poor", "#FF9800")
    if concentration <= 430.0:
        return AqiResult(_interpolate(concentration, 351.0, 430.0, 301.0, 400.0), "Very Poor", "#F44336")
    return AqiResult(_interpolate(concentration, 431.0, 510.0, 401.0, 500.0), "Severe", "#B71C1C")


def _china_aqi(value: float, is_pm25: bool) -> AqiResult:
    if is_pm25:
        concentration = _round1(value)
        if concentration <= 35.0:
            return AqiResult(_interpolate(concentration, 0.0, 35.0, 0.0, 50.0), "Excellent", "#00E400")
        if concentration <= 75.0:
            return AqiResult(_interpolate(concentration, 35.1, 75.0, 51.0, 100.0), "Good", "#FFFF00")
        if concentration <= 115.0:
            return AqiResult(_interpolate(concentration, 75.1, 115.0, 101.0, 150.0), "Lightly Polluted", "#FF7E00")
        if concentration <= 150.0:
            return AqiResult(_interpolate(concentration, 115.1, 150.0, 151.0, 200.0), "Moderately Polluted", "#FF0000")
        if concentration <= 250.0:
            return AqiResult(_interpolate(concentration, 150.1, 250.0, 201.0, 300.0), "Heavily Polluted", "#8F3F97")
        return AqiResult(_interpolate(concentration, 250.1, 500.0, 301.0, 500.0), "Severely Polluted", "#7E0023")
    concentration = float(_kround(value))
    if concentration <= 50.0:
        return AqiResult(_interpolate(concentration, 0.0, 50.0, 0.0, 50.0), "Excellent", "#00E400")
    if concentration <= 150.0:
        return AqiResult(_interpolate(concentration, 50.1, 150.0, 51.0, 100.0), "Good", "#FFFF00")
    if concentration <= 250.0:
        return AqiResult(_interpolate(concentration, 150.1, 250.0, 101.0, 150.0), "Lightly Polluted", "#FF7E00")
    if concentration <= 350.0:
        return AqiResult(_interpolate(concentration, 250.1, 350.0, 151.0, 200.0), "Moderately Polluted", "#FF0000")
    if concentration <= 420.0:
        return AqiResult(_interpolate(concentration, 350.1, 420.0, 201.0, 300.0), "Heavily Polluted", "#8F3F97")
    return AqiResult(_interpolate(concentration, 420.1, 600.0, 301.0, 500.0), "Severely Polluted", "#7E0023")
