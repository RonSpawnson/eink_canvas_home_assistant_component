"""Data update coordinator for BLOOMIN8 E-Ink Canvas.

This coordinator manages device info snapshots WITHOUT periodic polling.
The Canvas is a battery-powered device that sleeps for hours/days — any HTTP
request resets its idle timer and prevents sleep, causing severe battery drain.

Instead of polling, we use a push-based model:
- Services (upload, show_next, clear_screen, etc.) push fresh data after actions.
- Refresh Info requests a snapshot and can wake the device.
- Entities show the last known value when the device is offline.

Callers may push fresh snapshots via async_set_updated_data() or trigger a
one-off refresh via async_request_refresh().

Data is persisted to disk so that after a Home Assistant restart, the last
known device state is immediately available (even if the device is asleep).
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .api_client import EinkCanvasApiClient, keep_awake_during_sync
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 2
STORAGE_KEY_PREFIX = f"{DOMAIN}.coordinator_cache"
_PLAYLIST_CACHE_TTL = 24 * 60 * 60


class EinkCanvasDeviceInfoCoordinator(DataUpdateCoordinator[dict[str, Any] | None]):
    """Coordinator that manages device info snapshots (no polling).

    Supports persistent caching: last known device data survives HA restarts.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        *,
        api_client: EinkCanvasApiClient,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name="BLOOMIN8 E-Ink Canvas",
            config_entry=entry,
            update_interval=None,  # No polling — push-only
            always_update=True,  # Contact status can change even when the snapshot is identical.
        )
        self._api = api_client
        self._store: Store[dict[str, Any]] = Store(
            hass,
            STORAGE_VERSION,
            f"{STORAGE_KEY_PREFIX}.{entry.entry_id}",
        )
        self._last_successful_update: datetime | None = None
        self._playlists: dict[str, dict[str, Any]] | None = None
        self._playlist_details: dict[str, dict[str, Any]] = {}
        self._playlists_last_attempt = 0.0
        self._playlists_updated_at = 0.0
        self._playlist_lock = asyncio.Lock()

        self.last_contact_success = False
        self._next_wake = 0
        self._cancel_wake: Callable[[], None] | None = None

    def _schedule_wake(self, epoch: int) -> None:
        if self._shutdown_requested or (epoch == self._next_wake and self._cancel_wake):
            return
        if self._cancel_wake:
            self._cancel_wake()
            self._cancel_wake = None
        self._next_wake = 0
        if epoch <= dt_util.utcnow().timestamp():
            return

        async def refresh_after_wake(now: datetime) -> None:
            self._cancel_wake = None
            self._next_wake = 0
            await self.async_refresh()

        # Give Wi-Fi time to reconnect after the frame's own scheduled wake.
        self._next_wake = epoch
        self._cancel_wake = async_track_point_in_utc_time(
            self.hass, refresh_after_wake, datetime.fromtimestamp(epoch, UTC) + timedelta(seconds=5)
        )

    async def async_shutdown(self) -> None:
        if self._cancel_wake:
            self._cancel_wake()
            self._cancel_wake = None
        await super().async_shutdown()

    @property
    def last_successful_update(self) -> datetime | None:
        """Return the datetime of the last successful device info fetch."""
        return self._last_successful_update

    async def async_load_cached_data(self) -> None:
        """Load previously cached data from disk (call once during setup)."""
        cached = await self._store.async_load()
        if cached is not None:
            self.logger.debug("Restored cached device info from disk")
            self._schedule_wake(cached.pop("_next_pull_wake", 0))
            playlist_cache = cached.pop("_playlist_cache", {})
            self._playlists = playlist_cache.get("summaries")
            self._playlist_details = playlist_cache.get("details", {})
            self._playlists_last_attempt = playlist_cache.get("last_attempt", 0.0)
            self._playlists_updated_at = playlist_cache.get("updated_at", 0.0)
            # Extract and restore the timestamp if present.
            if "_last_update_iso" in cached:
                try:
                    self._last_successful_update = dt_util.parse_datetime(
                        cached.pop("_last_update_iso")
                    )
                except (ValueError, TypeError):
                    pass
            # Populate coordinator data without marking it as a *fresh* fetch.
            # Using self.async_set_updated_data() would overwrite the restored
            # timestamp with utcnow() and would immediately re-save the cache.
            super().async_set_updated_data(cached)

    def _cache_contents(self) -> dict:
        cached = {
            **(self.data or {}),
            "_next_pull_wake": self._next_wake,
            "_playlist_cache": {
                "summaries": self._playlists,
                "details": self._playlist_details,
                "updated_at": self._playlists_updated_at,
                "last_attempt": self._playlists_last_attempt,
            },
        }
        if self._last_successful_update is not None:
            cached["_last_update_iso"] = self._last_successful_update.isoformat()
        return cached

    async def async_list_playlists(
        self, *, use_cache: bool = False, wake: bool = True
    ) -> list[dict[str, Any]] | None:
        async with self._playlist_lock:
            if use_cache and self._playlists is not None:
                return list(self._playlists.values())
            playlists = await self._api.get_playlists(wake=wake)
            if playlists is None:
                return None
            previous = self._playlists
            self._playlists = {playlist["name"]: playlist for playlist in playlists}
            # Keep image order for playlists whose modification time did not change.
            self._playlist_details = {
                name: detail
                for name, detail in self._playlist_details.items()
                if name in self._playlists
                and (
                    previous is None
                    or (
                        self._playlists[name].get("time") is not None
                        and self._playlists[name] == previous.get(name)
                    )
                )
            }
            self._playlists_updated_at = time.time()
            self._store.async_delay_save(self._cache_contents, 1)
            return playlists

    @property
    def playlists_cached(self) -> bool:
        return self._playlists is not None and self._playlists.keys() <= self._playlist_details.keys()

    def cached_playlists(self) -> list[dict[str, Any]]:
        cached = self._playlists or {}
        return [
            *cached.values(),
            *({"name": name} for name in self._playlist_details if name not in cached),
        ]

    def cached_playlist(self, name: str) -> dict[str, Any] | None:
        return self._playlist_details.get(name)

    async def async_refresh_playlists(self) -> None:
        async with self._playlist_lock:
            playlists = await self._api.get_playlists(wake=False)
            if playlists is None:
                raise HomeAssistantError("Could not read the frame's playlists.")
            details = {}
            async with keep_awake_during_sync(self._api):
                for item in playlists:
                    name = item["name"]
                    definition = await self._api.get_playlist(name, wake=False)
                    if definition is None:
                        raise HomeAssistantError(f"Could not read playlist {name}.")
                    details[name] = definition
            self._playlists = {item["name"]: item for item in playlists}
            self._playlist_details = details
            self._playlists_updated_at = time.time()
            self._store.async_delay_save(self._cache_contents, 1)

    async def async_get_playlist(
        self, name: str, *, use_cache: bool = False
    ) -> dict[str, Any] | None:
        async with self._playlist_lock:
            if use_cache and name in self._playlist_details:
                return self._playlist_details[name]
            playlist = await self._api.get_playlist(name)
            if playlist is not None:
                self._playlist_details[name] = playlist
                self._store.async_delay_save(self._cache_contents, 1)
            return playlist

    async def async_put_playlist(self, playlist: dict[str, Any]) -> bool:
        async with self._playlist_lock:
            return await self._async_write_playlist(playlist)

    async def _async_write_playlist(self, playlist: dict[str, Any]) -> bool:
        if not await self._api.put_playlist(playlist):
            return False
        name = playlist["name"]
        if self._playlists is not None:
            self._playlists[name] = {"name": name}
        self._playlist_details[name] = playlist
        self._store.async_delay_save(self._cache_contents, 1)
        return True

    async def async_add_photo_to_playlist(self, name: str, path: str, at: str | None) -> bool:
        async with self._playlist_lock:
            playlist = self.cached_playlist(name)
            if playlist is None:
                raise HomeAssistantError("Refresh the library to load this playlist.")
            items = playlist["list"]
            if not all(isinstance(item, dict) for item in items):
                raise HomeAssistantError("The frame reported an invalid playlist.")
            if any(item.get("name") == path for item in items):
                return False
            if playlist.get("type", "duration") == "time":
                if not at:
                    raise HomeAssistantError("Choose a time for this photo.")
                item = {"name": path, "time": at}
            else:
                durations = {row.get("duration") for row in items}
                duration = durations.pop() if len(durations) == 1 else None
                item = {"name": path, "duration": duration if isinstance(duration, int) else 3 * 3600}
            if not await self._async_write_playlist({**playlist, "name": name, "list": [*items, item]}):
                raise HomeAssistantError("The frame could not save the playlist.")
            return True

    async def async_play_from_photo(self, name: str, index: int, path: str) -> None:
        async with self._playlist_lock:
            playlist = await self._api.get_playlist(name)
            if playlist is None:
                raise HomeAssistantError("Could not read the playlist from the frame.")
            paths = [item.get("name") if isinstance(item, dict) else None for item in playlist.get("list", [])]
            if not 0 <= index < len(paths) or paths[index] != path:
                raise HomeAssistantError("The playlist changed. Refresh the library and select the photo again.")

            # Firmware 0.3.1 starts at list[0] even when /show includes an image path.
            for position in range(index + 1):
                if position == 0:
                    accepted = await self._api.show_playlist(name)
                else:
                    accepted = await self._api.show_next()
                if not accepted:
                    break

            info = await self._api.get_device_info(wake=False)
            if info:
                self.async_set_updated_data(info)
            if not accepted:
                raise HomeAssistantError(f"The frame could not play photo {position + 1}.")
            if (
                not info
                or info.get("play_type") not in (2, "2")
                or info.get("playlist") != name
                or info.get("image") != path
            ):
                raise HomeAssistantError(f"The frame did not confirm photo {index + 1}. Playback may have changed.")

    async def async_delete_playlist(self, name: str) -> bool:
        async with self._playlist_lock:
            if not await self._api.delete_playlist(name):
                return False
            if self._playlists is not None:
                self._playlists.pop(name, None)
            self._playlist_details.pop(name, None)
            self._store.async_delay_save(self._cache_contents, 1)
            return True

    def async_set_updated_data(self, data: dict[str, Any]) -> None:
        self.last_contact_success = True
        self._last_successful_update = dt_util.utcnow()
        super().async_set_updated_data(data)
        self._store.async_delay_save(self._cache_contents, 1)

    async def _read_frame(self, *, wake: bool, refresh_playlists: bool = True) -> dict[str, Any] | None:
        data = await self._api.get_device_info(wake=wake)
        self.last_contact_success = data is not None
        if data is not None:
            self._last_successful_update = dt_util.utcnow()
            when = await self._api.get_next_pull_wake()
            if when is not None:
                self._schedule_wake(when)
            if (
                refresh_playlists
                and time.time() - max(self._playlists_last_attempt, self._playlists_updated_at) >= _PLAYLIST_CACHE_TTL
                and not self._playlist_lock.locked()
            ):
                self._playlists_last_attempt = time.time()
                self._store.async_delay_save(self._cache_contents, 1)
                if self.playlists_cached:
                    try:
                        await self.async_refresh_playlists()
                    except HomeAssistantError as err:
                        self.logger.debug("Could not refresh cached playlists: %s", err)
                else:
                    await self.async_list_playlists(wake=False)
        return data

    async def async_refresh_frame(self, *, refresh_playlists: bool = True) -> dict[str, Any] | None:
        """Fetch and publish a user-requested snapshot, waking the frame if needed."""
        data = await self._read_frame(wake=True, refresh_playlists=refresh_playlists)
        if data is not None:
            self.async_set_updated_data(data)
        else:
            self.async_update_listeners()
        return data

    async def _async_update_data(self) -> dict[str, Any] | None:
        data = await self._read_frame(wake=False)
        if data is None:
            return self.data
        self._store.async_delay_save(self._cache_contents, 1)
        return data
