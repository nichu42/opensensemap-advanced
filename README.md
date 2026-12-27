# openSenseMap Advanced for Home Assistant

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](https://www.gnu.org/licenses/gpl-3.0)

An advanced, feature-rich custom integration for [openSenseMap](https://opensensemap.org) in Home Assistant. This integration is built entirely from scratch with zero external dependencies, designed for power users who need finer control, reliability, and the ability to upload local sensor data.

<!-- ha-marketplace:exclude-start -->
[![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=nichu42&repository=opensensemap-advanced&category=integration)
<!-- ha-marketplace:exclude-end -->

---

## 🆚 Official Integration vs. openSenseMap Advanced

Home Assistant includes an official [`opensensemap`](https://www.home-assistant.io/integrations/opensensemap) integration for basic monitoring. **openSenseMap Advanced** runs under its own domain (`opensensemap_advanced`) and extends it for power users and station operators:

| Capability | Official `opensensemap` | openSenseMap Advanced |
| :--- | :--- | :--- |
| **Supported sensors** | 9 hardcoded types matched by localized title | **Every sensor** on your senseBox (dynamic discovery) |
| **Multiple sensors of the same type** | Only the first matching sensor per phenomenon | **All sensors** discovered by unique `sensor_id` |
| **Device class & unit normalization** | Fixed for the 9 built-in types | Automatic detection & HA unit normalization for dynamic sensors |
| **Polling interval** | Hardcoded to 10 minutes | **Configurable** in Options UI (default: `60` s) |
| **Outage / timeout handling** | Marks entities `unavailable` (5 s timeout) | Opt-in **offline state caching** (`retain_state`, 10 s timeout) |
| **Upload local HA sensors (Push Mode)** | ❌ Read-only | ✅ **Batched & throttled** REST API exporter with entity dropdowns |
| **Local Air Quality Index (AQI)** | ❌ None | ✅ **InstantCast AQI** with 6 selectable international standards |
| **Station onboarding** | Raw 24-character Station ID only | **Geolocation discovery** (nearest stations dropdown), raw Station ID, or full URL |
| **Per-sensor metadata** | State value only | `sensor_id`, `sensor_type`, `last_measurement`, `last_successful_update` |
| **External Python dependencies** | `opensensemap-api` | **Zero** external dependencies |

---

## ✨ Features

1. **🔍 Dynamic Sensor Discovery (Zero-Configuration)**
   * Automatically discovers and creates Home Assistant sensor entities for **every sensor** configured on your senseBox — including CO2, UV index, noise, soil moisture, battery voltage, and multiple sensors of the same phenomenon (e.g. indoor & outdoor temperature). It uses your custom sensor titles and units directly from openSenseMap.

2. **🏷️ Automatic Device Class & Unit Normalization**
   * Automatically maps dynamically discovered sensors to standard Home Assistant device classes (Temperature, Humidity, Pressure, Wind Speed, Illuminance, PM2.5, PM10, PM1, CO2) and normalizes variant unit strings (`lux` → `lx`, `kts` → `kn`, `ug/m³` / `μg/m³` → `µg/m³`, `c` → `°C`) for reliable graphs, icons, and unit conversions.

3. **⏱️ Customizable Update Intervals & Rich Attributes**
   * Set your own polling frequency (default `60` seconds) directly in the integration's Options UI. All sensors on a station are fetched in a single lightweight HTTP GET request, and each entity exposes `sensor_id`, `sensor_type`, `last_measurement`, and `last_successful_update` attributes.

4. **🛡️ Offline State Caching (Fallback)**
   * Opt-in to retain the last known valid sensor values during temporary openSenseMap API or network outages (including timeouts and HTTP `5xx`/`429` responses), so your dashboards and automations don't drop to `unavailable`.

5. **📤 Sensor Data Upload (Exporter / Push Mode)**
   * Contribute to openSenseMap using any Home Assistant sensor entity (Zigbee, ESPHome, RTL_433, weather stations, templates, filter helpers, etc.) — no senseBox hardware required. Compatible measurement units (such as `hPa` ↔ `Pa`, `°F` ↔ `°C`, or `km/h` ↔ `m/s`) are converted automatically to match each senseBox sensor's unit. Updates are seeded on startup/reload, batched locally, and sent in a single consolidated HTTP POST request with a configurable Minimum Push Interval (default `60` seconds) to be polite to the public API.

6. **🌫️ Local Air Quality Index (AQI) Sensor**
   * Automatically computes an **AQI virtual sensor** from your station's PM2.5/PM10 readings — no extra API calls, calculated locally on every update (InstantCast, worst of both pollutants).
   * *Your Standard, Your Choice:* Six calculation systems ported from [BoxViewer](https://github.com/nichu42/boxviewer): US EPA (default), UK DAQI, European EAQI, Canada AQHI, India AQI, and China AQI. Switch anytime in the Options UI.
   * *Rich Attributes:* Each reading carries the band label (e.g. `Good`, `Moderate`), the official band color, the underlying PM values, and the active standard — ideal for badges, automations, and color-coded dashboard cards.

---

<!-- ha-marketplace:exclude-start -->
## 📦 Installation (Marketplace / HACS)

1. Click the Marketplace badge above, or find **openSenseMap Advanced** in the default store:
   * **Marketplace** (Home Assistant ≥ 2026.11): open **Settings** ➡️ **Marketplace** and search.
   * **HACS** (Home Assistant ≤ 2026.10): open **HACS** and search — no custom repository needed, this integration is part of the default store.
2. Open the **openSenseMap Advanced** repository page and select **Install** (Marketplace) or **Download** (HACS).
3. Restart Home Assistant when the repair prompt asks you to.

---
<!-- ha-marketplace:exclude-end -->

## ⚙️ Configuration

### Optional: Preparing for Push Mode (Data Upload)

If you want to upload local Home Assistant sensor measurements to openSenseMap:
1. Register an account at [opensensemap.org/account/register](https://opensensemap.org/account/register).
2. Go to your dashboard and register a new senseBox.
3. Under the **Hardware** configuration step, select your model. `Manual configuration` is highly recommended for Home Assistant users that want to upload generic/custom Home Assistant sensors (e.g. Zigbee sensors, ESPHome, templated sensors). This option allows you to manually add as many sensors as you want and customize their name, phenomenon type (e.g. *Temperature*, *CO2*, *PM2.5*), and unit (e.g. *°C*, *ppm*, *µg/m³*).
4. Copy your **API Key** from your openSenseMap account profile page.
5. Get your **Station ID (Box ID)** from the URL of your box dashboard (the 24-character hexadecimal ID).

### Add the Integration
1. Go to **Settings** ➡️ **Devices & Services** ➡️ **Add Integration**.
2. Search for **openSenseMap Advanced**.
3. Pick a **nearby station** from the auto-discovered dropdown (based on your Home Assistant home location), or enter a **Station ID (Box ID)** / paste the **full URL of a station's page**.
4. Select the modes you wish to enable:
   * **Pull Mode (Monitor):** Periodically fetch data from openSenseMap.
   * **Push Mode (Exporter):** Upload local entity states to openSenseMap.
5. Follow the wizard steps:
   * If **Push Mode** is enabled: Enter your API Key, map each of your openSenseMap sensors to local Home Assistant entities using the searchable dropdown selectors, and optionally send a live **Test Push** to verify your readings on openSenseMap before finishing.
   * If **Pull Mode** is enabled: Configure your update interval, cached state fallback, and (if the station has PM2.5/PM10 sensors) AQI preferences.

### Options Reference

You can adjust all settings anytime under **Settings** ➡️ **Devices & Services** ➡️ **openSenseMap Advanced** ➡️ **Configure**:

| Option | Default | Range / Values | Description |
| :--- | :--- | :--- | :--- |
| **Enable Pull Mode** | `true` | `true` / `false` | Periodically fetch measurements from openSenseMap and create sensor entities. |
| **Pull Scan Interval** | `60` s | `≥ 30` s (`60+` recommended) | How often to poll openSenseMap for new readings. |
| **Retain last known states** | `false` | `true` / `false` | Keep cached sensor values during temporary network timeouts or HTTP `5xx`/`429` errors instead of marking entities `unavailable`. |
| **Enable Air Quality Index sensor** | `true` | `true` / `false` | Shown only when the station has PM2.5 or PM10 sensors. Computes a local InstantCast AQI sensor. |
| **Air Quality Index standard** | `US EPA AQI` | US EPA, UK DAQI, EU EAQI, Canada AQHI, India AQI, China AQI | Regional scale and band colors used for the local AQI sensor. |
| **Enable Push Mode** | `false` | `true` / `false` | Export local Home Assistant environmental sensor states to openSenseMap. |
| **openSenseMap API Key** | *(empty)* | Password field | Account API key from your openSenseMap profile (required for Push Mode). |
| **Minimum Push Interval** | `60` s | `≥ 30` s (`60+` recommended) | Minimum wait time between consolidated upload batches. |

> **Tip (Diagnostic Entities):** Each station device automatically includes **Station status**, **Last measurement**, and (when present) **Exposure**, **Created**, **Elevation**, and **Description** under *Diagnostic*. For polling/connectivity troubleshooting, you can also enable the disabled-by-default **Last successful update** entity from the device page.

---

## 🛠️ Troubleshooting & Known Limitations

* **API availability:** The public openSenseMap API can occasionally time out or return temporary `5xx` errors. Enable **Retain last known states on network timeout** in the integration options if you prefer cached values over `unavailable` entities during short outages.
* **AQI calculation:** The Air Quality Index sensor uses **InstantCast** (computed locally from the latest PM2.5 and/or PM10 readings) rather than 24-hour rolling averages, and requires at least one PM2.5 or PM10 sensor on the station. For European EAQI, the numeric state is the official EEA band number (`1` = Very Good to `6` = Extremely Poor), with the band label and color in the entity attributes.
* **Push Mode uploads:** Only numeric entity states are uploaded; `unknown` and `unavailable` states are skipped. If an entity's unit cannot be converted to the senseBox sensor's target unit, a one-time warning is logged and the raw value is uploaded as-is. To avoid hammering the public API, keep **Minimum Push Interval** at `60` seconds or higher.

## 🗑️ Removal

1. Go to **Settings** ➡️ **Devices & Services** ➡️ **openSenseMap Advanced**.
2. Click the three-dot menu on each configured station and select **Delete**.
3. Optionally remove the integration from **Settings** ➡️ **Marketplace** (or HACS) and restart Home Assistant.

---

## 🧑‍💻 License

Licensed under the [GNU General Public License v3 (GPLv3)](./LICENSE). Copyright (c) 2026 nichu42 <nichu42@42bit.email> and contributors.

---

## 🌍 Data, Geocoding & Attribution

### openSenseMap API
This app utilizes the open API provided by [openSenseMap](https://opensensemap.org), an open-source platform dedicated to collecting and exploring environmental sensor data from around the globe.

* **What is openSenseMap?** Originally emerged from a research project at the University of Münster (Germany), openSenseMap has grown into one of the largest citizen-operated sensor networks in the world. It provides a free platform for schools, universities, scientists, and citizen enthusiasts to publish real-time environmental measurements—such as air quality, temperature, and humidity—and share them as Open Data.
* **Who operates it?** The platform is operated and maintained by openSenseLab gGmbH, a non-profit organization based in Münster, Germany, dedicated to promoting digital sovereignty, education, and public participation in scientific environmental monitoring.
* **Support Open Data!** openSenseMap is completely free to use and relies heavily on community contributions and donations to keep its servers running and its data accessible to all. If you love the environmental insights provided in this app, please consider supporting their project:
  * **Explore:** [opensensemap.org](https://opensensemap.org)
  * **Build:** [sensebox.de](https://sensebox.de)
  * **Donate:** [Donate via Betterplace](https://www.betterplace.org/en/projects/89947-opensensemap-org-the-free-map-for-environmental-data)

---

## ⚠️ Disclaimers

### Affiliation Disclaimer
This integration is an independent project and is not affiliated with, endorsed by, or connected to openSenseMap (openSenseLab gGmbH).

### Trademark & Logo Usage
The openSenseMap logo and icon used in this integration are property of their respective owners. They are used here under nominative fair use to identify the service this integration connects to.
