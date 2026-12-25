from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import translation
from homeassistant.loader import async_get_integration
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.som_energia import DOMAIN


async def test_form_is_shown_without_user_input(hass):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )

    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] is None


async def test_entry_is_created_on_submit(hass):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    await hass.async_block_till_done()

    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert result["title"] == "Som Energia"
    assert result["data"] == {}

    entries = hass.config_entries.async_entries(DOMAIN)
    assert len(entries) == 1
    assert entries[0].unique_id is None


async def test_only_one_entry_is_allowed(hass):
    # single_config_entry in manifest.json blocks the second flow in the flow
    # manager itself: async_step_user is never reached, so there is no
    # flow_id to configure and no unique_id involved.
    MockConfigEntry(domain=DOMAIN).add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


async def test_pre_existing_unique_id_entry_still_blocks_a_second_one(hass):
    # Regression check for users upgrading from the unique-id hack: an entry
    # saved by the old config flow still carries unique_id="som_energia_unique".
    # single_config_entry blocks on domain occupancy alone, so that stored
    # value is irrelevant to whether a second entry is allowed.
    MockConfigEntry(domain=DOMAIN, unique_id="som_energia_unique").add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"

    entries = hass.config_entries.async_entries(DOMAIN)
    assert len(entries) == 1
    assert entries[0].unique_id == "som_energia_unique"


@pytest.mark.parametrize("language", ["en", "es", "de", "ca"])
async def test_the_single_instance_abort_is_translated(hass, language):
    # Home Assistant looks the abort reason up in the integration's own
    # translations and shows the bare key when it is missing. single_config_entry
    # aborts with single_instance_allowed, not the already_configured the files
    # used to carry, so the reason the flow actually produces must be there.
    translations = await translation.async_get_translations(
        hass, language, "config", [DOMAIN]
    )

    assert f"component.{DOMAIN}.config.abort.single_instance_allowed" in translations


@pytest.mark.parametrize("language", ["en", "es", "de", "ca"])
async def test_the_title_is_the_brand_name_in_every_language(hass, language):
    # Som Energia is a brand, so the title is not translated: every language
    # shows the same name as manifest.json, the device and the config entry.
    manifest = await async_get_integration(hass, DOMAIN)
    translations = await translation.async_get_translations(
        hass, language, "title", [DOMAIN]
    )

    assert translations[f"component.{DOMAIN}.title"] == manifest.name == "Som Energia"
