"""Tests for moving a journey board to another pair of places."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.peatus.const import (
    BOARD_JOURNEY,
    BOARD_STOP,
    CONF_BOARD,
    CONF_DESTINATION_ENTITY,
    CONF_DESTINATION_ID,
    CONF_DESTINATION_NAME,
    CONF_MODES,
    CONF_ORIGIN_ENTITY,
    CONF_ORIGIN_NAME,
    CONF_ROUTES,
    CONF_STOP_ID,
    CONF_STOP_NAME,
    DOMAIN,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_SCAN_INTERVAL
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er

from .conftest import make_itinerary, make_leg

ORIGIN = "person.romi"
OLD_WORK = "zone.work_old"
NEW_WORK = "zone.work_new"


def journey_entry(
    origin: str = ORIGIN,
    destination: str = OLD_WORK,
    origin_name: str = "Romi",
    destination_name: str = "Work",
    title: str | None = None,
) -> MockConfigEntry:
    """Build a journey board as the setup flow would have written it."""
    return MockConfigEntry(
        domain=DOMAIN,
        title=title or f"{origin_name} → {destination_name}",
        data={
            CONF_BOARD: BOARD_JOURNEY,
            CONF_ORIGIN_ENTITY: origin,
            CONF_ORIGIN_NAME: origin_name,
            CONF_DESTINATION_ENTITY: destination,
            CONF_DESTINATION_NAME: destination_name,
        },
        options={CONF_MODES: ["bus"], CONF_ROUTES: [], CONF_SCAN_INTERVAL: 5},
        unique_id=f"{BOARD_JOURNEY}:{origin}|{destination}",
    )


def place(hass: HomeAssistant, entity_id: str, name: str) -> None:
    """Put a locatable place into the state machine."""
    hass.states.async_set(
        entity_id, "0", {"friendly_name": name, "latitude": 59.4, "longitude": 24.7}
    )


@pytest.fixture(name="no_setup")
def no_setup_fixture():
    """Skip the real setup when the reconfigured entry reloads."""
    with patch("custom_components.peatus.async_setup_entry", return_value=True):
        yield


async def _reconfigure(hass: HomeAssistant, entry: MockConfigEntry, **ends):
    """Open the reconfigure flow for ``entry`` and answer it with ``ends``."""
    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    return await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_ORIGIN_ENTITY: ends.get("origin", ORIGIN),
            CONF_DESTINATION_ENTITY: ends.get("destination", NEW_WORK),
        },
    )


async def test_reconfigure_offers_the_current_ends(hass: HomeAssistant) -> None:
    """The form opens on the places the board runs between now."""
    entry = journey_entry()
    entry.add_to_hass(hass)

    result = await entry.start_reconfigure_flow(hass)

    suggested = {
        str(key): (key.description or {}).get("suggested_value")
        for key in result["data_schema"].schema
    }
    assert suggested == {
        CONF_ORIGIN_ENTITY: ORIGIN,
        CONF_DESTINATION_ENTITY: OLD_WORK,
    }
    assert result["description_placeholders"] == {"title": "Romi → Work"}


async def test_reconfigure_moves_the_board_to_new_places(
    hass: HomeAssistant, no_setup
) -> None:
    """The new end is stored, named and made part of the board's identity."""
    place(hass, NEW_WORK, "Work (HE)")
    entry = journey_entry()
    entry.add_to_hass(hass)

    result = await _reconfigure(hass, entry)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == {
        CONF_BOARD: BOARD_JOURNEY,
        CONF_ORIGIN_ENTITY: ORIGIN,
        CONF_ORIGIN_NAME: "Romi",
        CONF_DESTINATION_ENTITY: NEW_WORK,
        CONF_DESTINATION_NAME: "Work (HE)",
    }
    assert entry.unique_id == f"{BOARD_JOURNEY}:{ORIGIN}|{NEW_WORK}"
    assert entry.title == "Romi → Work (HE)"
    # The settings are not part of where the journey runs.
    assert entry.options == {
        CONF_MODES: ["bus"],
        CONF_ROUTES: [],
        CONF_SCAN_INTERVAL: 5,
    }


async def test_a_kept_end_keeps_its_name(hass: HomeAssistant, no_setup) -> None:
    """Renaming the entity at an unchanged end does not rename the board."""
    place(hass, ORIGIN, "Romi Agar")
    place(hass, NEW_WORK, "Office")
    entry = journey_entry()
    entry.add_to_hass(hass)

    await _reconfigure(hass, entry)

    assert entry.data[CONF_ORIGIN_NAME] == "Romi"
    assert entry.data[CONF_DESTINATION_NAME] == "Office"


async def test_a_title_of_your_own_is_kept(hass: HomeAssistant, no_setup) -> None:
    """Only the title made from the place names follows the places."""
    place(hass, NEW_WORK, "Office")
    entry = journey_entry(title="Morning commute")
    entry.add_to_hass(hass)

    await _reconfigure(hass, entry)

    assert entry.title == "Morning commute"


async def test_an_unnamed_place_is_named_by_its_entity_id(
    hass: HomeAssistant, no_setup
) -> None:
    """A place not in the state machine yet still gives the board a name."""
    entry = journey_entry()
    entry.add_to_hass(hass)

    await _reconfigure(hass, entry)

    assert entry.data[CONF_DESTINATION_NAME] == NEW_WORK


async def test_reconfigure_without_changes_succeeds(
    hass: HomeAssistant, no_setup
) -> None:
    """Saving the same ends is not mistaken for a clash with the board itself."""
    entry = journey_entry()
    entry.add_to_hass(hass)

    result = await _reconfigure(hass, entry, destination=OLD_WORK)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_DESTINATION_ENTITY] == OLD_WORK


async def test_reconfigure_ends_must_differ(hass: HomeAssistant) -> None:
    """A board cannot be moved to run from a place to itself."""
    entry = journey_entry()
    entry.add_to_hass(hass)

    result = await _reconfigure(hass, entry, destination=ORIGIN)

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_DESTINATION_ENTITY: "same_place"}
    assert entry.data[CONF_DESTINATION_ENTITY] == OLD_WORK


async def test_reconfigure_refuses_a_pair_another_board_has(
    hass: HomeAssistant,
) -> None:
    """Two boards cannot end up planning the same journey."""
    journey_entry(destination=NEW_WORK, destination_name="Office").add_to_hass(hass)
    entry = journey_entry()
    entry.add_to_hass(hass)

    result = await _reconfigure(hass, entry)

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "journey_exists"}
    assert entry.unique_id == f"{BOARD_JOURNEY}:{ORIGIN}|{OLD_WORK}"


async def test_a_stop_board_cannot_be_reconfigured(hass: HomeAssistant) -> None:
    """Moving a departure board to another stop is adding a new one."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Viru (12101-1)",
        data={
            CONF_BOARD: BOARD_STOP,
            CONF_STOP_ID: "estonia:1292",
            CONF_STOP_NAME: "Viru",
            CONF_DESTINATION_ID: None,
        },
        options={CONF_MODES: ["bus"], CONF_ROUTES: [], CONF_SCAN_INTERVAL: 1},
        unique_id="estonia:1292|any",
    )
    entry.add_to_hass(hass)

    result = await entry.start_reconfigure_flow(hass)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_stop_board"


async def test_reconfigure_mends_a_board_whose_place_was_removed(
    hass: HomeAssistant,
) -> None:
    """The case it exists for: a zone is replaced and the board recovers.

    The sensors keep the entity IDs they were registered with, so nothing that
    uses them has to change, while their names follow the new place.
    """
    place(hass, ORIGIN, "Romi")
    entry = journey_entry()
    with patch("custom_components.peatus.coordinator.PeatusApi") as mock:
        client = mock.return_value
        client.async_plan = AsyncMock(return_value=[make_itinerary()])
        client.async_plan_walk = AsyncMock(
            return_value=make_itinerary(
                [make_leg(mode="walk", start=0, duration=600, route=None)]
            )
        )
        client.async_plan_bicycle = AsyncMock(
            return_value=make_itinerary(
                [make_leg(mode="bicycle", start=0, duration=300, route=None)]
            )
        )

        # Set up once while the old zone exists, so the sensors are registered.
        place(hass, OLD_WORK, "Work")
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        registry = er.async_get(hass)
        before = {
            e.unique_id: e.entity_id
            for e in er.async_entries_for_config_entry(registry, entry.entry_id)
        }
        assert "sensor.peatus_romi_work_journey_1" in before.values()

        # The zone is replaced; the board can no longer be planned.
        hass.states.async_remove(OLD_WORK)
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.state is ConfigEntryState.SETUP_RETRY

        place(hass, NEW_WORK, "Work (HE)")
        result = await _reconfigure(hass, entry)
        await hass.async_block_till_done()

    assert result["reason"] == "reconfigure_successful"
    assert entry.state is ConfigEntryState.LOADED
    after = {
        e.unique_id: e.entity_id
        for e in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    assert after == before
    state = hass.states.get("sensor.peatus_romi_work_journey_1")
    assert state is not None
    assert state.attributes["destination_entity_id"] == NEW_WORK
    assert state.attributes["friendly_name"] == "Romi → Work (HE) Journey 1"
