"""Diagnostics for a local BLOOMIN8 frame."""

from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceEntry

from . import EinkCanvasConfigEntry
from .const import DOMAIN
from .library import is_path_segment


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: EinkCanvasConfigEntry) -> dict[str, Any]:
    runtime = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if runtime is None:
        return {"status": "Integration entry is not loaded."}

    coordinator = runtime.coordinator
    library = runtime.library
    live = await coordinator.async_refresh_frame(refresh_playlists=False)
    info = live or coordinator.data or {}
    counts = {name: len(images) for name, images in library.galleries.items()} if library and library.synced else None
    gallery_source = "cached" if counts is not None else "unavailable"
    playlist_source = "cached" if coordinator.cached_playlists() or coordinator.playlists_cached else "unavailable"
    logs = None
    if live is not None:
        if library:
            try:
                counts = await library.async_gallery_counts()
                gallery_source = "live"
            except HomeAssistantError:
                pass
        try:
            await coordinator.async_refresh_playlists()
            playlist_source = "live"
        except HomeAssistantError:
            pass
        try:
            logs = await runtime.api_client.async_log_files()
        except (aiohttp.ClientError, TimeoutError, ValueError, HomeAssistantError):
            pass

    playlists = []
    for summary in coordinator.cached_playlists():
        name = summary["name"]
        detail = coordinator.cached_playlist(name)
        row = {"name": name, "item_count": None}
        if detail is not None:
            items = detail["list"]
            row.update(type=detail.get("type", "duration"), item_count=len(items))
            if row["type"] == "time":
                row["times"] = [item.get("time") if isinstance(item, dict) else None for item in items]
                row["time_offset"] = detail.get("time_offset")
            else:
                durations = [item.get("duration") if isinstance(item, dict) else None for item in items]
                row["item_durations_seconds"] = durations
                total = sum(durations) if all(type(v) is int and v >= 0 for v in durations) else None
                row["total_duration_seconds"] = total
                row["average_duration_seconds"] = total / len(items) if total is not None and items else None
        playlists.append(row)

    image = info.get("image")
    if isinstance(image, str) and image.startswith("/") and not image.startswith("//"):
        image = image.partition("?")[0].partition("#")[0]
    elif not is_path_segment(image):
        image = None
    hardware_fields = ("version", "board_model", "screen_model", "width", "height", "battery", "max_idle")
    return {
        "device_info_source": "live" if live is not None else "cached" if info else "unavailable",
        "last_contact": coordinator.last_successful_update,
        "frame": {key: info[key] for key in hardware_fields if key in info},
        "playback": {
            "play_type": info.get("play_type"),
            "active_playlist": (info.get("playlist") or None) if info.get("play_type") in (2, "2") else None,
            "active_photo": image,
            "item_duration_seconds": info.get("play_duration"),
        },
        "galleries": {
            "source": gallery_source,
            "photo_count": sum(counts.values()) if counts is not None else None,
            "photos_per_gallery": counts,
        },
        "playlists": {
            "source": playlist_source,
            "count": len(playlists) if playlist_source != "unavailable" else None,
            "items": playlists,
        },
        "log_files": logs,
    }


async def async_get_device_diagnostics(hass: HomeAssistant, entry: EinkCanvasConfigEntry, device: DeviceEntry) -> dict[str, Any]:
    return await async_get_config_entry_diagnostics(hass, entry)
