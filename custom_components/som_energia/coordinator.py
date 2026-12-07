"""The single place the four sensor values are computed."""

from datetime import datetime, timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_utc_time_change
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import utcnow

from custom_components.som_energia.const import DOMAIN
from custom_components.som_energia.price.prices import PriceSnapshot, current_prices

_LOGGER = logging.getLogger(__name__)

UPDATE_INTERVAL = timedelta(minutes=1)

# The coordinator is the entry's runtime data; typing the entry with it is what lets
# mypy check `entry.runtime_data` at every use site instead of returning Any.
SomEnergiaConfigEntry = ConfigEntry["SomEnergiaCoordinator"]


class SomEnergiaCoordinator(DataUpdateCoordinator[PriceSnapshot]):
    """Compute the published values once per tick and hand the same snapshot to all
    four sensors.

    Nothing here is fetched: the values are pure functions of the clock, so an update
    cannot fail for the usual reasons a coordinator exists. What it buys is atomicity —
    with each sensor calling utcnow() for itself, an update landing on a period boundary
    could publish a period of P2 next to a price still computed as P1.
    """

    config_entry: SomEnergiaConfigEntry

    def __init__(self, hass: HomeAssistant, config_entry: SomEnergiaConfigEntry) -> None:
        """Initialize the coordinator with the one-minute cadence the sensors had."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )

    def async_refresh_on_every_hour(self) -> None:
        """Also refresh at the top of every hour, where every value change happens.

        Periods change on the hour in Madrid, and prices and tariff holidays at
        Madrid midnight. Madrid is a whole number of hours off UTC all year, so each
        of those instants is a UTC hour too — hence the UTC tracker, which fires
        right regardless of the host's time zone. The local-time variant would fire
        on the host's hour, which is not Madrid's in a half-hour zone such as India.

        The one-minute interval alone left each change up to 59 s late. It stays as
        the safety net: a missed hourly fire costs at most a minute, not an hour.
        The two never compute twice for one boundary, because every refresh re-arms
        the interval from scratch. Home Assistant re-arms a timer that fires early, so the refresh always reads
        the clock past the boundary.
        """
        self.config_entry.async_on_unload(
            async_track_utc_time_change(
                self.hass, self._async_refresh_at, minute=0, second=0
            )
        )

    async def _async_refresh_at(self, _now: datetime) -> None:
        await self.async_refresh()

    async def _async_update_data(self) -> PriceSnapshot:
        """Read the clock once and derive everything from that single instant."""
        try:
            return await current_prices(utcnow())
        except HomeAssistantError as error:
            # The only way this fails is Europe/Madrid being unresolvable. UpdateFailed
            # is the shape the coordinator understands: one line at error level and the
            # four sensors go unavailable together, rather than an unexpected-exception
            # traceback every minute. During setup it becomes ConfigEntryNotReady, so
            # the entry is retried instead of left half up.
            raise UpdateFailed(error) from error
