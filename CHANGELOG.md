# Changelog

All notable changes to **openSenseMap Advanced** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

---

## [1.1.0] - 2026-12-27

### Added
- **Live Test Push verification step (#6):** After mapping sensors in Push Mode (both initial setup and Options flow), an interactive menu shows a live preview of current entity values and unit conversions, lets you send a one-click live test upload with a direct link to verify your station on `opensensemap.org`, edit the API key without losing mappings, or re-map sensors with your previous choices pre-filled.
- **Wizard progress indicator (#6):** Shows `Sensor X of Y` progress during Push Mode sensor mapping across all 10 supported languages.
- **Automatic Push Mode unit conversion (#5):** Added pure-Python `units.py` to automatically convert compatible measurement units before uploading (`Pa`/`hPa`/`mbar`/`kPa`/`bar`/`psi`/`inHg`/`mmHg`, `°C`/`°F`/`K`, `m/s`/`km/h`/`mph`/`kn`/`ft/s`, `mm`/`cm`/`m`/`km`/`in`/`ft`, `mm/h`/`in/h`, `mV`/`V`, `µg/m³`/`mg/m³`/`g/m³`, `ppm`/`ppb`, `W/m²`/`kW/m²`/`µW/cm²`/`mW/cm²`, plus equivalent aliases like `lx`/`lux` and `%`/`%rh`). Incompatible units log a one-time warning and upload the raw value.
- **Initial push on startup and reload (#5):** Push Mode now seeds an initial consolidated upload 5 seconds after Home Assistant starts or reloads using already-available mapped entities.

---

## [1.0.5] - 2026-12-27

### Fixed
- **Push Mode entity selector (#3, #4):** Removed the overly strict heuristic `device_class` filter from the Push Mode sensor selector in both setup and Options flows, keeping `domain="sensor"` only. Weather stations reporting `atmospheric_pressure` (such as Shelly / Ecowitt WS90) as well as template, filter, and MQTT sensors without a `device_class` are now selectable via Home Assistant's searchable dropdown.
- **Home Assistant 2026.12+ compatibility (#8):** Migrated `coordinator.py` from deprecated `device_registry.async_get_device()` to `async_get_device_by_identifier()` (with backwards-compatible fallback for older Home Assistant versions) and simplified non-200 HTTP error handling.

### Added
- **Real Home Assistant Core E2E test suite (#8):** Added `tests_ha/test_e2e.py` running via `pytest-homeassistant` on every push, PR, and release tag, covering ConfigFlow setup, OptionsFlow, Pull Mode (entities, AQI, diagnostics, `retain_state` outage/recovery), Push Mode, and clean unload.
- **Live openSenseMap round-trip smoke test (#8, #9, #10):** Added `tests_ha/test_live_smoke.py` and `.github/workflows/live-e2e.yaml` verifying real setup, push, and pull against `api.opensensemap.org` on `v*` release tags and manual workflow runs.
- **Changelog:** Added this `CHANGELOG.md` following Keep a Changelog and SemVer.

---

## [1.0.4] - 2026-12-18

### Changed
- **Minimum pull/push interval raised to 30 seconds** (previously 5s) to protect the public openSenseMap API. Existing entries stored below 30s are clamped to 30s at runtime and in the Options dialog; the 60s default is unchanged.
- Updated `README.md` for official **Home Assistant Marketplace / HACS default store** installation (removed custom-repository instructions and `HACS-Custom` badge).

---

## [1.0.3] - 2026-12-10

### Added
- **Inline configuration help (`data_description`)** beneath every input field in both the setup wizard and Options dialog across all 10 supported languages.
- **Options Reference** table and Diagnostic Entities guide in `README.md`.

---

## [1.0.2] - 2026-12-10

### Added
- **Device page diagnostic entities** (zero extra API calls) when reported by the station:
  - **Exposure** (translated `Indoor` / `Outdoor` / `Mobile`)
  - **Created** (station registration timestamp)
  - **Elevation** (`m`)
  - **Description** (truncated to Home Assistant's 255-character state limit, with full text in attributes when longer)

### Changed
- **Active-only nearby station discovery:** Filters out abandoned/inactive senseBoxes whose `updatedAt` is older than 30 days (manual Station IDs and URLs still work for any station).
- Clarified Push Mode wording across all 10 translations and `README.md`.

---

## [1.0.1] - 2026-12-10

### Added
- **Device page diagnostics** (zero extra API calls):
  - **Station status** diagnostic sensor exposing full station metadata (`station_id`, `exposure`, `model`, `latitude`, `longitude`, `elevation`, `grouptag`, `description`, `website`, `created_at`, `sensor_count`), plus `serial_number` and automatic name/model sync in `DeviceInfo`.
  - **Last measurement** diagnostic timestamp sensor (enabled by default; updates only when the station publishes new data).
  - **Last successful update** diagnostic timestamp sensor restored as disabled by default for troubleshooting.

### Changed
- **Improved nearby station discovery:** Queries `limit=20` with a progressive 5 km → 25 km radius so the closest stations are never cut off by openSenseMap's default unsorted response, and excludes already-configured stations from the dropdown.
- **Conditional AQI options:** Hides AQI configuration fields in both setup and Options flows when the selected station has no PM2.5 or PM10 sensors.

---

## [1.0.0] - 2026-12-10

First stable release prepared for the **Home Assistant Marketplace** (minimum Home Assistant version: `2025.3.0`).

### Added
- **Geolocation station discovery:** Automatically discovers nearby openSenseMap stations from Home Assistant's home coordinates in a distance-sorted dropdown, while still accepting raw 24-character Station IDs (legacy hex and v2 alphanumeric) or full `opensensemap.org` URLs.
- **Local Air Quality Index (AQI) sensor:** Computes InstantCast AQI locally from PM2.5/PM10 readings with 6 selectable standards (US EPA, UK DAQI, European EAQI 1–6, Canada AQHI, India AQI, China AQI) and rich attributes (`aqi_label`, `aqi_color`, `aqi_system`, `pm25_value`, `pm10_value`).
- **Home Assistant Marketplace readiness:** Added official `manifest.json` categories, local `brand/` assets, Marketplace README exclusion markers, Hassfest and HACS validation workflows, daily API shape canary, and bug report issue template.
- Zero-dependency stdlib unit test suite (`tests/test_integration.py`).

### Fixed
- **Canonical unit normalization:** Sensor units are normalized to Home Assistant constants (`°C`, `lx`, `kn`, `µg/m³`, etc.) before assigning a `SensorDeviceClass`, preventing `ValueError` crashes on non-standard station units.
- **Safer Options flow:** Connection errors when loading station sensors now surface `cannot_connect` instead of wiping saved Push Mode mappings; API keys use password-masked inputs; Pull and Push can no longer both be disabled.
- **URL & Station ID validation:** Properly parses `www.opensensemap.org` and scheme-less URLs (#2).
- **Outage resilience:** `retain_state` covers HTTP `5xx`/`429` and JSON decode errors in addition to timeouts, and logbook entries fire only on failure/recovery transitions.
- Synced all 10 translations using `description_placeholders` for Hassfest compliance.

---

## [0.11] - 2026-07-12

### Added
- Custom logbook entries for API outages and recoveries.

### Changed
- Parsed `last_measurement` `createdAt` timestamps into timezone-aware `datetime` objects.
- Removed the dedicated per-poll timestamp sensor to prevent Activity Log flooding.
- Updated repository hosting details and `FUNDING.yml`.

---

## [0.10] - 2026-06-30

### Added
- Initial release of the zero-dependency **openSenseMap Advanced** custom integration.
- **Pull Mode (Monitor):** Dynamic discovery of all sensors on a senseBox by unique `sensor_id`, configurable polling interval (default `60` s), and opt-in `retain_state` outage caching.
- **Push Mode (Exporter):** Dynamic entity mapping wizard in ConfigFlow/OptionsFlow with batched, interval-throttled REST uploads (`POST /boxes/:boxId/data`).
- Full translations in 10 languages (`en`, `de`, `fr`, `es`, `it`, `hu`, `bg`, `pl`, `cs`, `nl`) using Home Assistant's informal address style.
- Python 3.14+ compatibility (`from __future__ import annotations`).

[Unreleased]: https://github.com/nichu42/opensensemap-advanced/compare/v1.1.0...HEAD
[1.1.0]: https://github.com/nichu42/opensensemap-advanced/compare/v1.0.5...v1.1.0
[1.0.5]: https://github.com/nichu42/opensensemap-advanced/compare/v1.0.4...v1.0.5
[1.0.4]: https://github.com/nichu42/opensensemap-advanced/compare/v1.0.3...v1.0.4
[1.0.3]: https://github.com/nichu42/opensensemap-advanced/compare/v1.0.2...v1.0.3
[1.0.2]: https://github.com/nichu42/opensensemap-advanced/compare/v1.0.1...v1.0.2
[1.0.1]: https://github.com/nichu42/opensensemap-advanced/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/nichu42/opensensemap-advanced/compare/v0.11...v1.0.0
[0.11]: https://github.com/nichu42/opensensemap-advanced/compare/v0.10...v0.11
[0.10]: https://github.com/nichu42/opensensemap-advanced/releases/tag/v0.10
