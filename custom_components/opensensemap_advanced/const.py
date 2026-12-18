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

"""Constants for the openSenseMap Advanced integration."""

from __future__ import annotations

import logging

from .aqi import DEFAULT_AQI_SYSTEM

DOMAIN = "opensensemap_advanced"
LOGGER = logging.getLogger(__name__)
USER_AGENT = "opensensemap-advanced-homeassistant (+https://github.com/nichu42/opensensemap-advanced)"

CONF_STATION_ID = "station_id"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_RETAIN_STATE = "retain_state"
CONF_PUSH_INTERVAL = "push_interval"
CONF_AQI_ENABLED = "aqi_enabled"
CONF_AQI_SYSTEM = "aqi_system"

DEFAULT_SCAN_INTERVAL = 60
DEFAULT_PUSH_INTERVAL = 60
MIN_SCAN_INTERVAL = 30
MIN_PUSH_INTERVAL = 30
DEFAULT_AQI_ENABLED = True
# DEFAULT_AQI_SYSTEM is defined in .aqi (single source) and re-exported here.

# Error messages for translation mapping
ERROR_CANNOT_CONNECT = "cannot_connect"
ERROR_INVALID_STATION = "invalid_station"
ERROR_INVALID_MAPPINGS = "invalid_mappings"
