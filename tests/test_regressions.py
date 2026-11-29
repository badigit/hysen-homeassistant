from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.components.climate import HVACMode
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant.common import MockConfigEntry

from custom_components.hysen.api import FloureonApiClient, FloureonStatus
from custom_components.hysen.climate import FloureonClimate
from custom_components.hysen.const import CONF_ENTITY_TYPE, ENTITY_TYPE_SWITCH
from custom_components.hysen.coordinator import FloureonDataUpdateCoordinator
from custom_components.hysen.switch import FloureonSwitch

from .conftest import RAW_STATUS


@pytest.mark.parametrize(
    ("mode", "power", "direction"),
    [
        pytest.param(HVACMode.OFF, 0, 1, id="off-preserves-cooling"),
        pytest.param(HVACMode.AUTO, 1, 1, id="auto-preserves-cooling"),
        pytest.param(HVACMode.HEAT, 1, 0, id="heat-selects-heating"),
        pytest.param(HVACMode.COOL, 1, 1, id="cool-selects-cooling"),
    ],
)
async def test_hvac_preserves_fresh_register_flags(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    client: FloureonApiClient,
    device: MagicMock,
    status: FloureonStatus,
    mode: HVACMode,
    power: int,
    direction: int,
) -> None:
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, options={"use_cooling": True})
    coordinator = FloureonDataUpdateCoordinator(hass, entry, client)
    coordinator.data = status
    coordinator.async_request_refresh = AsyncMock()
    entity = FloureonClimate(coordinator)
    entity.async_write_ha_state = MagicMock()
    device.get_full_status.return_value = {
        **RAW_STATUS,
        "remote_lock": 1,
        "heating_cooling": 1,
    }

    await entity.async_set_hvac_mode(mode)

    device.set_power.assert_awaited_once_with(
        power, remote_lock=1, heating_cooling=direction
    )


@pytest.mark.parametrize("raw_layout", [1, 2, 3])
@pytest.mark.parametrize("action", ["async_turn_on", "async_turn_off"])
async def test_switch_keeps_device_schedule_layout(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    client: FloureonApiClient,
    device: MagicMock,
    status: FloureonStatus,
    raw_layout: int,
    action: str,
) -> None:
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        entry, options={CONF_ENTITY_TYPE: ENTITY_TYPE_SWITCH}
    )
    coordinator = FloureonDataUpdateCoordinator(hass, entry, client)
    coordinator.data = status
    coordinator.async_request_refresh = AsyncMock()
    entity = FloureonSwitch(coordinator)
    device.get_full_status.return_value = {**RAW_STATUS, "loop_mode": raw_layout}

    await getattr(entity, action)()

    device.set_mode.assert_awaited_once_with(0, raw_layout - 1, 1)


@pytest.mark.parametrize("raw_layout", [None, 0, 4])
async def test_switch_rejects_invalid_schedule_without_writing(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    client: FloureonApiClient,
    device: MagicMock,
    status: FloureonStatus,
    raw_layout: int | None,
) -> None:
    coordinator = FloureonDataUpdateCoordinator(hass, entry, client)
    coordinator.data = status
    device.get_full_status.return_value = {**RAW_STATUS, "loop_mode": raw_layout}
    entity = FloureonSwitch(coordinator)

    with pytest.raises(HomeAssistantError):
        await entity.async_turn_on()

    device.set_power.assert_not_awaited()
    device.set_mode.assert_not_awaited()


@pytest.mark.parametrize(
    "field",
    [
        "loop_mode",
        "auto_mode",
        "sensor",
        "osv",
        "hysteresis",
        "max_temp",
        "min_temp",
        "room_temp_adjustment",
        "anti_freeze",
        "power_on_memory",
    ],
)
async def test_incomplete_advanced_snapshot_is_not_written(
    client: FloureonApiClient,
    device: MagicMock,
    status: FloureonStatus,
    field: str,
) -> None:
    with pytest.raises(ValueError, match="Incomplete advanced settings"):
        await client.set_advanced(replace(status, **{field: None}))

    device.set_advanced.assert_not_awaited()


async def test_advanced_write_keeps_valid_zero_values(
    client: FloureonApiClient, device: MagicMock, status: FloureonStatus
) -> None:
    current = replace(
        status,
        loop_mode=3,
        auto_mode=0,
        sensor=0,
        room_temp_adjustment=0.0,
        anti_freeze=False,
        power_on_memory=False,
    )

    await client.set_advanced(current, hysteresis=3)

    device.set_advanced.assert_awaited_once_with(0x30, 0, 42, 3, 35, 5, 0.0, 0, 0)


async def test_away_keeps_existing_direction(
    client: FloureonApiClient, device: MagicMock, status: FloureonStatus
) -> None:
    await client.set_preset_temperature(
        replace(status, remote_lock=True, heating_cooling=True), 16, 0, 1
    )

    device.set_power.assert_awaited_once_with(1, remote_lock=1, heating_cooling=1)
