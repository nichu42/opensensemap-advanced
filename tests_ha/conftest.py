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

"""Shared pytest fixtures for real Home Assistant Core end-to-end tests."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Allow Home Assistant to load custom_components/opensensemap_advanced."""
    return None


@pytest.fixture(autouse=True)
def mock_bluetooth_adapters() -> None:
    """Override upstream Bluetooth adapter mock (unused by this HTTP-only integration).

    Avoids an upstream habluetooth 10.x vs pytest-homeassistant 2026.12.3
    mismatch on habluetooth.util.recover_adapter.
    """
    return None
