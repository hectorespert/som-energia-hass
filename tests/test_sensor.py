from datetime import datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er, icon
from homeassistant.util import utcnow
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.som_energia import DOMAIN
from custom_components.som_energia.coordinator import UPDATE_INTERVAL
from custom_components.som_energia.price.prices import current_prices

SENSORS = [
    "sensor.som_energia_electricity_price",
    "sensor.som_energia_generation_kwh_price",
    "sensor.som_energia_export_compensation",
    "sensor.som_energia_tariff_period",
]


async def test_sensors(hass):
    assert hass is not None

    entry = MockConfigEntry(
        domain=DOMAIN,
    )
    assert entry is not None
    entry.add_to_hass(hass)

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    # All four entities now share a `device_info`, so `_attr_has_entity_name`
    # prefixes the friendly name with the device name ("Som Energia") and a
    # new install's entity_id is derived from "som_energia " + the translated
    # name, slugified — measured against the default (English) test locale.
    state = hass.states.get("sensor.som_energia_generation_kwh_price")
    assert state
    assert float(state.state) > 0.0
    assert state.name == "Som Energia Generation kWh price"
    assert state.attributes["unit_of_measurement"] == "€/kWh"

    state = hass.states.get("sensor.som_energia_tariff_period")
    assert state
    assert state.state in ["P1", "P2", "P3"]
    assert state.name == "Som Energia Tariff period"
    assert state.attributes["device_class"] == "enum"
    assert state.attributes["options"] == ["P1", "P2", "P3"]

    state = hass.states.get("sensor.som_energia_export_compensation")
    assert state
    assert float(state.state) > 0.0
    assert state.name == "Som Energia Export compensation"
    assert state.attributes["unit_of_measurement"] == "€/kWh"

    state = hass.states.get("sensor.som_energia_electricity_price")
    assert state
    assert float(state.state) > 0.0
    assert state.name == "Som Energia Electricity price"
    assert state.attributes["unit_of_measurement"] == "€/kWh"


async def test_sensor_names_are_translated_to_spanish(hass):
    """translation_key resolves through translations/es.json, not just en.json."""
    hass.config.language = "es"

    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("sensor.som_energia_precio_de_la_electricidad")
    assert state
    assert state.name == "Som Energia Precio de la electricidad"

    state = hass.states.get("sensor.som_energia_precio_generation_kwh")
    assert state
    assert state.name == "Som Energia Precio Generation kWh"

    state = hass.states.get("sensor.som_energia_compensacion_de_excedentes")
    assert state
    assert state.name == "Som Energia Compensación de excedentes"

    state = hass.states.get("sensor.som_energia_periodo_tarifario")
    assert state
    assert state.name == "Som Energia Periodo tarifario"


async def test_sensor_names_are_translated_to_catalan(hass):
    """translation_key resolves through translations/ca.json too."""
    hass.config.language = "ca"

    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("sensor.som_energia_preu_de_l_electricitat")
    assert state
    assert state.name == "Som Energia Preu de l'electricitat"

    state = hass.states.get("sensor.som_energia_preu_generation_kwh")
    assert state
    assert state.name == "Som Energia Preu Generation kWh"

    state = hass.states.get("sensor.som_energia_compensacio_d_excedents")
    assert state
    assert state.name == "Som Energia Compensació d'excedents"

    state = hass.states.get("sensor.som_energia_periode_tarifari")
    assert state
    assert state.name == "Som Energia Període tarifari"


async def test_icons_come_from_icons_json(hass):
    """Icons live in icons.json, keyed by translation_key like the names. An
    `icon=` left in the entity description would win over the file, and it
    shows up as an `icon` attribute on the state."""
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    for entity_id in SENSORS:
        assert "icon" not in hass.states.get(entity_id).attributes

    registry = er.async_get(hass)
    translation_keys = {
        entry_.translation_key
        for entry_ in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    icons = (await icon.async_get_icons(hass, "entity", [DOMAIN]))[DOMAIN]["sensor"]
    assert set(icons) == translation_keys


async def test_unique_ids_are_unchanged(hass):
    """The unique_id values must never change: they are what ties an existing
    installation's entity registry entry (and its user-chosen entity_id,
    dashboards, automations, long-term statistics, ...) to the entity."""
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    registry = er.async_get(hass)
    unique_ids = {
        entry_.unique_id
        for entry_ in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    assert unique_ids == {
        "som_energia_electricity_price",
        "som_energia_generation_kwh_electricity_price",
        "som_energia_electricity_compensation",
        "som_energia_electricity_period",
    }


async def test_entities_are_grouped_under_one_device(hass):
    """All four sensors declare the same `device_info`, so a `hub` integration
    stops producing four ungrouped entities and instead shows one "Som
    Energia" device with the four sensors underneath it."""
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    device_registry = dr.async_get(hass)
    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, entry.entry_id), entry.entry_id
    )
    assert device is not None
    assert device.name == "Som Energia"
    assert device.manufacturer == "Som Energia"
    assert device.model is None
    assert device.configuration_url is None
    assert device.entry_type == dr.DeviceEntryType.SERVICE

    entity_registry = er.async_get(hass)
    entities = er.async_entries_for_config_entry(entity_registry, entry.entry_id)
    assert len(entities) == 4
    assert all(entity.device_id == device.id for entity in entities)


async def test_existing_entity_ids_survive_setup_and_reload(hass):
    """An existing installation's entity registry already maps these
    unique_ids to the pre-translation_key entity_ids. Home Assistant looks
    entities up by unique_id, not by the object_id it would otherwise
    generate from the (now translated) name, so upgrading must not rename
    any entity_id a real installation already has."""
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)

    registry = er.async_get(hass)
    legacy_entity_ids = {
        "som_energia_electricity_price": "sensor.som_energia_electricity_price",
        "som_energia_generation_kwh_electricity_price":
            "sensor.som_energia_generation_kwh_electricity_price",
        "som_energia_electricity_compensation": "sensor.som_energia_electricity_compensation",
        "som_energia_electricity_period": "sensor.som_energia_electricity_period",
    }
    for unique_id, entity_id in legacy_entity_ids.items():
        registry.async_get_or_create(
            "sensor",
            DOMAIN,
            unique_id,
            suggested_object_id=entity_id.split(".", 1)[1],
            config_entry=entry,
        )

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    for entity_id in legacy_entity_ids.values():
        assert hass.states.get(entity_id) is not None

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    for entity_id in legacy_entity_ids.values():
        assert hass.states.get(entity_id) is not None


async def test_renaming_the_compensation_sensor_keeps_its_entity_id(hass):
    """The English name went from "Surplus compensation" to "Export
    compensation". An installation that registered the old entity_id keeps it
    and its automations; only the friendly name follows the new translation."""
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)

    registry = er.async_get(hass)
    registry.async_get_or_create(
        "sensor",
        DOMAIN,
        "som_energia_electricity_compensation",
        suggested_object_id="som_energia_surplus_compensation",
        config_entry=entry,
    )

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("sensor.som_energia_surplus_compensation")
    assert state
    assert state.name == "Som Energia Export compensation"
    assert hass.states.get("sensor.som_energia_export_compensation") is None


async def test_renaming_the_generation_kwh_sensor_keeps_its_spanish_entity_id(hass):
    """The Spanish name went from "Precio Generación kWh" to "Precio
    Generation kWh", the product's own name. An installation that registered
    the old entity_id keeps it; only the friendly name follows the new text."""
    hass.config.language = "es"

    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)

    registry = er.async_get(hass)
    registry.async_get_or_create(
        "sensor",
        DOMAIN,
        "som_energia_generation_kwh_electricity_price",
        suggested_object_id="som_energia_precio_generacion_kwh",
        config_entry=entry,
    )

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("sensor.som_energia_precio_generacion_kwh")
    assert state
    assert state.name == "Som Energia Precio Generation kWh"
    assert hass.states.get("sensor.som_energia_precio_generation_kwh") is None


async def _setup_entry(hass) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _tick(hass) -> None:
    """Advance past the coordinator's interval and let the refresh run.

    The scheduled refresh is a background task, and a plain async_block_till_done()
    returns before it has finished — the assertions would then read the state of the
    previous tick.
    """
    async_fire_time_changed(hass, utcnow() + UPDATE_INTERVAL + timedelta(seconds=1))
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_one_tick_computes_the_values_once_for_the_four_sensors(hass):
    """The four sensors follow the coordinator instead of polling; a tick is a single
    computation, where it used to be four."""
    await _setup_entry(hass)

    computations = 0

    async def counting_current_prices(current_datetime):
        nonlocal computations
        computations += 1
        return await current_prices(current_datetime)

    with patch(
        "custom_components.som_energia.coordinator.current_prices",
        new=counting_current_prices,
    ):
        await _tick(hass)

    assert computations == 1
    for entity_id in SENSORS:
        assert hass.states.get(entity_id).state not in (None, STATE_UNAVAILABLE)


async def test_a_period_boundary_cannot_split_the_sensors(hass):
    """This is what the coordinator buys. Each sensor used to call utcnow() for itself,
    so an update landing on 08:00 — the end of valle on a working Monday — could
    publish a period of P2 next to a price still computed as P1. One reading of the
    clock feeds all four, so the four always describe the same instant."""
    await _setup_entry(hass)

    # 2026-01-05 is a Monday and no tariff holiday: P3 until 08:00, P2 from it.
    boundary = datetime(2026, 1, 5, 8, 0, 0, tzinfo=ZoneInfo("Europe/Madrid"))
    clock_reads = 0

    def clock_crossing_the_boundary():
        """Every read lands a second later, so a second caller sees the other side."""
        nonlocal clock_reads
        clock_reads += 1
        return boundary + timedelta(seconds=clock_reads - 1) - timedelta(microseconds=1)

    with patch(
        "custom_components.som_energia.coordinator.utcnow",
        new=clock_crossing_the_boundary,
    ):
        await _tick(hass)

    assert clock_reads == 1
    assert hass.states.get("sensor.som_energia_tariff_period").state == "P3"
    # The valle prices of the 2026-01-01 row, not the llano ones (0.153 / 0.135).
    assert float(hass.states.get("sensor.som_energia_electricity_price").state) == 0.125
    assert float(hass.states.get("sensor.som_energia_generation_kwh_price").state) == 0.110


async def test_a_failed_update_takes_the_four_sensors_down_together(hass, caplog):
    """Availability is shared now: the sensors are unavailable exactly when the last
    computation failed, instead of each holding whatever it last managed to compute."""
    await _setup_entry(hass)

    async def unresolvable_time_zone(current_datetime):
        raise HomeAssistantError("Time zone Europe/Madrid is not available")

    with patch(
        "custom_components.som_energia.coordinator.current_prices",
        new=unresolvable_time_zone,
    ):
        await _tick(hass)

    for entity_id in SENSORS:
        assert hass.states.get(entity_id).state == STATE_UNAVAILABLE
    # UpdateFailed, so one line at error level; an unhandled exception would log a
    # traceback every single minute.
    assert "Unexpected error fetching" not in caplog.text
    assert "Time zone Europe/Madrid is not available" in caplog.text


async def test_a_failed_first_refresh_retries_the_entry(hass):
    """The first refresh is what parses prices.csv. If it fails the entry must be
    retried, not left loaded with four unavailable sensors."""
    async def unresolvable_time_zone(current_datetime):
        raise HomeAssistantError("Time zone Europe/Madrid is not available")

    with patch(
        "custom_components.som_energia.coordinator.current_prices",
        new=unresolvable_time_zone,
    ):
        entry = await _setup_entry(hass)

    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_the_period_changes_on_the_hour_not_up_to_a_minute_later(hass, freezer):
    """The one-minute interval alone published each change up to 59 s late. The
    hourly refresh lands within a second of the boundary, before the interval is
    due again."""
    # 2026-01-05 is a Monday and no tariff holiday: valle ends at 08:00 in Madrid,
    # which is 07:00 UTC in winter.
    freezer.move_to("2026-01-05 06:59:58+00:00")
    entry = await _setup_entry(hass)
    assert hass.states.get("sensor.som_energia_tariff_period").state == "P3"

    computations = 0

    async def counting_current_prices(current_datetime):
        nonlocal computations
        computations += 1
        return await current_prices(current_datetime)

    with patch(
        "custom_components.som_energia.coordinator.current_prices",
        new=counting_current_prices,
    ):
        freezer.move_to("2026-01-05 07:00:01+00:00")
        async_fire_time_changed(hass, utcnow())
        await hass.async_block_till_done(wait_background_tasks=True)

    # One computation, so it was the hourly refresh: the interval is not due yet.
    # Any refresh also re-arms the interval from scratch, which is why a minute tick
    # landing right after the hour does not compute a second time.
    assert computations == 1
    assert hass.states.get("sensor.som_energia_tariff_period").state == "P2"
    assert float(hass.states.get("sensor.som_energia_electricity_price").state) == 0.153

    # Unloading the entry cancels the hourly refresh with everything else.
    assert await hass.config_entries.async_unload(entry.entry_id)
    with patch(
        "custom_components.som_energia.coordinator.current_prices",
        new=counting_current_prices,
    ):
        freezer.move_to("2026-01-05 08:00:01+00:00")
        async_fire_time_changed(hass, utcnow())
        await hass.async_block_till_done(wait_background_tasks=True)

    assert computations == 1
