"""Home Assistant panel for the frame's local media library."""

import json
from pathlib import Path

import aiohttp
from aiohttp import web
from aiohttp.web_request import FileField
import voluptuous as vol

from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import KEY_HASS, HomeAssistantView, StaticPathConfig, require_admin
from homeassistant.components.media_player import MediaPlayerEntity
from homeassistant.components.media_player.const import DATA_COMPONENT
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util.hass_dict import HassKey

from . import RuntimeData, _sanitize_filename, _portrait_resolution, _to_jpeg_bytes
from .api_client import LOG_FILENAME
from .const import (
    CONF_CONTAIN_COLOR,
    CONF_FILL_MODE,
    CONF_ORIENTATION,
    DEFAULT_CONTAIN_COLOR,
    DEFAULT_FILL_MODE,
    DEFAULT_ORIENTATION,
    DOMAIN,
    FILL_MODE_COVER,
)
from .library import PREVIEW_MEDIA_TYPE, FrameLibrary, is_path_segment

_PANEL_PATH = "bloomin8"
_ASSET_URL = f"/{DOMAIN}_panel"
_MODULE_URL: HassKey[str] = HassKey(f"{DOMAIN}.panel_module_url")
_ENTRY = {vol.Required("entry_id"): str}
_NAME = vol.All(str, vol.Strip, vol.Length(min=1))


def _segment(value: str) -> str:
    if not is_path_segment(value):
        raise vol.Invalid("Expected a gallery name or image filename")
    return value


def _image_path(value: str) -> str:
    parts = value.split("/")
    if len(parts) != 4 or parts[:2] != ["", "gallerys"]:
        raise vol.Invalid("Expected an image in a gallery on the frame")
    _segment(parts[2])
    _segment(parts[3])
    return value


_IMAGE_PATH = vol.All(str, _image_path)
_GALLERY = vol.All(_NAME, _segment)
_PLAYLIST = vol.Any(
    {
        vol.Required("name"): _NAME,
        vol.Required("type"): "duration",
        vol.Required("list"): [
            {
                vol.Required("name"): _IMAGE_PATH,
                vol.Required("duration"): vol.All(int, vol.Range(min=0)),
            }
        ],
    },
    {
        vol.Required("name"): _NAME,
        vol.Required("type"): "time",
        vol.Optional("time_offset"): int,
        vol.Required("list"): [{vol.Required("name"): _IMAGE_PATH, vol.Required("time"): _NAME}],
    },
)


async def async_setup_panel(hass: HomeAssistant) -> None:
    directory = Path(__file__).parent / "panel"
    revision = await hass.async_add_executor_job(
        lambda: max((directory / asset).stat().st_mtime_ns for asset in ("panel.js", "panel.css"))
    )
    await hass.http.async_register_static_paths(
        [StaticPathConfig(_ASSET_URL, str(directory), cache_headers=False)]
    )
    hass.data[_MODULE_URL] = f"{_ASSET_URL}/panel.js?v={revision}"
    hass.http.register_view(PanelImageUploadView)
    hass.http.register_view(FrameLogsView)
    for command in (_ws_frames, _ws_galleries, _ws_playlists, _ws_refresh, _ws_preview, _ws_update):
        websocket_api.async_register_command(hass, command)


async def async_show_panel(hass: HomeAssistant) -> None:
    if not frontend.async_panel_exists(hass, _PANEL_PATH):
        await panel_custom.async_register_panel(
            hass,
            frontend_url_path=_PANEL_PATH,
            webcomponent_name="bloomin8-library-panel",
            sidebar_title="BLOOMIN8",
            sidebar_icon="mdi:image-multiple-outline",
            module_url=hass.data[_MODULE_URL],
            embed_iframe=True,
            require_admin=True,
        )


@callback
def async_hide_panel(hass: HomeAssistant) -> None:
    frontend.async_remove_panel(hass, _PANEL_PATH, warn_if_unknown=False)


def _frame(hass: HomeAssistant, entry_id: str) -> RuntimeData:
    if (runtime := hass.data.get(DOMAIN, {}).get(entry_id)) is None:
        raise HomeAssistantError("This frame is unavailable. Select a configured frame.")
    return runtime


def _library(runtime: RuntimeData) -> FrameLibrary:
    if runtime.library is None:
        raise HomeAssistantError("The frame's library is unavailable.")
    return runtime.library


def _frame_resolution(runtime: RuntimeData) -> tuple[int, int]:
    return _portrait_resolution(runtime.coordinator.data)


def _image(path: str, player: MediaPlayerEntity | None, library: FrameLibrary) -> dict:
    preview = library.image(path).get("preview")
    return {
        "name": path.rsplit("/", 1)[1],
        "path": path,
        "thumbnail": (
            player.get_browse_image_url(PREVIEW_MEDIA_TYPE, preview, media_image_id=path)
            if player is not None and preview
            else None
        ),
    }


def _media_player(hass: HomeAssistant, entry_id: str) -> MediaPlayerEntity | None:
    component = hass.data.get(DATA_COMPONENT)
    if component is not None:
        registry = er.async_get(hass)
        for entity in er.async_entries_for_config_entry(registry, entry_id):
            if entity.domain == "media_player" and (player := component.get_entity(entity.entity_id)):
                return player
    return None


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/frames"})
@callback
def _ws_frames(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    frames = []
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is ConfigEntryState.LOADED:
            player = _media_player(hass, entry.entry_id)
            runtime = _frame(hass, entry.entry_id)
            width, height = _frame_resolution(runtime)
            frames.append({
                "id": entry.entry_id,
                "name": entry.title,
                "entity_id": player.entity_id if player is not None else None,
                "idle_entity_id": er.async_get(hass).async_get_entity_id(
                    "select", DOMAIN, f"eink_display_{runtime.frame_id}_max_idle"
                ),
                "battery_entity_id": er.async_get(hass).async_get_entity_id(
                    "sensor", DOMAIN, f"eink_display_{runtime.frame_id}_battery"
                ),
                "battery": (runtime.coordinator.data or {}).get("battery"),
                "library_synced": _library(runtime).synced and runtime.coordinator.playlists_cached,
                "screen": {
                    "width": width,
                    "height": height,
                    "orientation": entry.options.get(CONF_ORIENTATION, DEFAULT_ORIENTATION),
                    "fill_mode": entry.options.get(CONF_FILL_MODE, DEFAULT_FILL_MODE),
                    "contain_color": entry.options.get(CONF_CONTAIN_COLOR, DEFAULT_CONTAIN_COLOR),
                },
            })
    connection.send_result(msg["id"], frames)


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/galleries",
        **_ENTRY,
        vol.Optional("name"): _GALLERY,
        vol.Optional("all_images"): bool,
    }
)
@websocket_api.async_response
async def _ws_galleries(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    entry_id = msg["entry_id"]
    library = _library(_frame(hass, entry_id))
    if "name" not in msg and not msg.get("all_images"):
        connection.send_result(msg["id"], [
            {"name": name, "label": library.gallery_title(name)} for name in library.galleries
        ])
        return

    galleries = library.galleries if msg.get("all_images") else [msg["name"]]
    player = _media_player(hass, entry_id)
    connection.send_result(msg["id"], {
        "images": [
            _image(f"/gallerys/{gallery}/{name}", player, library)
            for gallery in galleries
            for name in library.galleries.get(gallery, {})
        ],
    })


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/playlists",
        **_ENTRY,
        vol.Optional("name"): _NAME,
        vol.Optional("photo"): _IMAGE_PATH,
    }
)
@websocket_api.async_response
async def _ws_playlists(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    entry_id = msg["entry_id"]
    runtime = _frame(hass, entry_id)
    coordinator = runtime.coordinator
    library = _library(runtime)
    player = _media_player(hass, entry_id)
    if "name" not in msg:
        playlists = []
        for summary in coordinator.cached_playlists():
            thumbnails = []
            details = coordinator.cached_playlist(summary["name"]) or {}
            if "photo" in msg:
                if details:
                    playlists.append({
                        "name": summary["name"], "type": details.get("type", "duration"),
                        "included": any(isinstance(item, dict) and item.get("name") == msg["photo"] for item in details["list"]),
                    })
                continue
            durations = [
                item["duration"] for item in details.get("list", [])
                if isinstance(item, dict) and isinstance(item.get("duration"), int) and item["duration"] >= 0
            ] if details.get("type", "duration") == "duration" else []
            shortest = min(durations, default=None)
            # A partial list can establish a short interval, but cannot confirm a long one.
            if shortest is not None and shortest >= 3600 and len(durations) != len(details["list"]):
                shortest = None
            if player is not None:
                for item in details.get("list", []):
                    if not isinstance(item, dict) or not isinstance(path := item.get("name"), str):
                        continue
                    if preview := library.image(path).get("preview"):
                        thumbnails.append(player.get_browse_image_url(PREVIEW_MEDIA_TYPE, preview, media_image_id=path))
                        if len(thumbnails) == 7:
                            break
            playlists.append(summary | {"shortest_duration": shortest, "thumbnail": thumbnails[0] if thumbnails else None, "thumbnails": thumbnails})
        connection.send_result(msg["id"], playlists)
        return

    playlist = coordinator.cached_playlist(msg["name"])
    if playlist is None:
        raise HomeAssistantError("Refresh the library to load this playlist.")
    items = []
    for item in playlist["list"]:
        if not isinstance(item, dict):
            continue
        try:
            path = _IMAGE_PATH(item["name"])
        except (KeyError, TypeError, vol.Invalid):
            # Keep entries visible if the frame returns an unsupported path.
            items.append(item)
        else:
            items.append(item | _image(path, player, library) | {"name": path})
    connection.send_result(msg["id"], playlist | {"list": items})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/library/refresh", **_ENTRY, vol.Optional("wake", default=True): bool,
    vol.Optional("initial", default=False): bool,
})
@websocket_api.async_response
async def _ws_refresh(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    runtime = _frame(hass, msg["entry_id"])
    missing_previews = await runtime.async_refresh_library(wake=msg.get("wake", True), initial=msg.get("initial", False))
    connection.send_result(msg["id"], {"missing_previews": missing_previews})


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/library/preview",
        **_ENTRY,
        vol.Required("path"): _IMAGE_PATH,
        vol.Optional("wake", default=True): bool,
    }
)
@websocket_api.async_response
async def _ws_preview(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    entry_id = msg["entry_id"]
    path = msg["path"]
    library = _library(_frame(hass, entry_id))
    player = _media_player(hass, entry_id)
    if player is None or not await library.async_refresh_preview(path, wake=msg.get("wake", True)):
        raise HomeAssistantError("Could not fetch this photo from the frame.")
    connection.send_result(msg["id"], _image(path, player, library))


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/library/update",
        **_ENTRY,
        vol.Required("update"): vol.Any(
            {
                vol.Required("operation"): vol.In(("create_gallery", "delete_gallery")),
                vol.Required("name"): _GALLERY,
            },
            {
                vol.Required("operation"): "rename_gallery",
                vol.Required("name"): _GALLERY,
                vol.Required("label"): _NAME,
            },
            {
                vol.Required("operation"): vol.In(("show_image", "delete_image")),
                vol.Required("path"): _IMAGE_PATH,
            },
            {
                vol.Required("operation"): "delete_images",
                vol.Required("paths"): vol.All([_IMAGE_PATH], vol.Length(min=1)),
            },
            {
                vol.Required("operation"): vol.In(("show_playlist", "delete_playlist")),
                vol.Required("name"): _NAME,
            },
            {
                vol.Required("operation"): "add_photo_to_playlist",
                vol.Required("name"): _NAME,
                vol.Required("path"): _IMAGE_PATH,
                vol.Optional("time"): vol.All(str, vol.Match(r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]$")),
            },
            {vol.Required("operation"): "save_playlist", vol.Required("playlist"): _PLAYLIST},
            {
                vol.Required("operation"): "play_from_photo",
                vol.Required("name"): _NAME,
                vol.Required("index"): vol.All(int, vol.Range(min=0)),
                vol.Required("path"): _IMAGE_PATH,
            },
            {vol.Required("operation"): "next"},
        ),
    }
)
@websocket_api.async_response
async def _ws_update(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    runtime = _frame(hass, msg["entry_id"])
    api = runtime.api_client
    update = msg["update"]
    operation = update["operation"]
    match operation:
        case "create_gallery":
            success = await _library(runtime).async_create_gallery(update["name"])
        case "delete_gallery":
            success = await _library(runtime).async_delete_gallery(update["name"])
        case "rename_gallery":
            success = await _library(runtime).async_rename_gallery(update["name"], update["label"])
        case "delete_image":
            result = await _library(runtime).async_delete_images([update["path"]])
            success = not result["failed"]
        case "delete_images":
            result = await _library(runtime).async_delete_images(update["paths"])
            connection.send_result(msg["id"], result)
            return
        case "show_image":
            success = await api.show_image(update["path"])
        case "add_photo_to_playlist":
            added = await runtime.coordinator.async_add_photo_to_playlist(update["name"], update["path"], update.get("time"))
            connection.send_result(msg["id"], {"added": added})
            return
        case "save_playlist":
            success = await runtime.coordinator.async_put_playlist(update["playlist"])
        case "delete_playlist":
            success = await runtime.coordinator.async_delete_playlist(update["name"])
        case "show_playlist":
            success = await api.show_playlist(update["name"])
        case "play_from_photo":
            await runtime.coordinator.async_play_from_photo(update["name"], update["index"], update["path"])
            connection.send_result(msg["id"])
            return
        case "next":
            success = await api.show_next()
        case _:
            raise HomeAssistantError("Unknown frame operation.")
    if not success:
        if operation == "next":
            raise HomeAssistantError("The frame could not advance to the next image.")
        if operation == "rename_gallery":
            raise HomeAssistantError("This gallery is no longer in the library.")
        raise HomeAssistantError(f"The frame could not {operation.replace('_', ' ')}.")
    if operation in ("show_image", "show_playlist", "next"):
        await runtime.coordinator.async_request_refresh()
    connection.send_result(msg["id"])


class FrameLogsView(HomeAssistantView):
    url = f"/api/{DOMAIN}/{{entry_id}}/logs"
    extra_urls = [f"{url}/{{filename}}"]
    name = f"api:{DOMAIN}:logs"

    @require_admin
    async def get(self, request: web.Request, entry_id: str, filename: str | None = None) -> web.StreamResponse:
        runtime = request.app[KEY_HASS].data.get(DOMAIN, {}).get(entry_id)
        if runtime is None or (filename is not None and not LOG_FILENAME.fullmatch(filename)):
            raise web.HTTPNotFound()
        api = runtime.api_client
        if not await api.async_ensure_awake():
            raise web.HTTPServiceUnavailable(text="Could not reach the frame to read its logs.")

        if filename is None:
            try:
                return web.json_response(await api.async_log_files())
            except (aiohttp.ClientError, TimeoutError, ValueError, HomeAssistantError) as err:
                raise web.HTTPBadGateway(text="Could not list the logs on this frame.") from err

        download = web.StreamResponse(headers={
            "Content-Type": "application/octet-stream",
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        })
        try:
            async with api.async_open_log(filename) as source:
                if source.status == 404:
                    raise web.HTTPNotFound(text="This log is no longer on the frame.")
                if source.status != 200:
                    raise web.HTTPBadGateway(text="The frame could not read this log.")
                await download.prepare(request)
                async for chunk in source.content.iter_chunked(65536):
                    await download.write(chunk)
        except (aiohttp.ClientError, TimeoutError) as err:
            if download.prepared:
                # An incomplete file must not look like a successful download.
                raise
            raise web.HTTPBadGateway(text="Could not download the frame log.") from err
        await download.write_eof()
        return download


class PanelImageUploadView(HomeAssistantView):
    url = f"/api/{DOMAIN}/{{entry_id}}/image"
    name = f"api:{DOMAIN}:panel_image"

    @require_admin
    async def post(self, request: web.Request, entry_id: str) -> web.Response:
        hass = request.app[KEY_HASS]
        entry = hass.config_entries.async_get_entry(entry_id)
        try:
            runtime = _frame(hass, entry_id)
        except HomeAssistantError as err:
            raise web.HTTPNotFound(text=str(err)) from err
        if entry is None:
            raise web.HTTPNotFound(text="This frame is unavailable.")

        form = await request.post()
        image = form.get("image")
        if not isinstance(image, FileField):
            raise web.HTTPBadRequest(text="Choose an image file to upload.")
        raw = await hass.async_add_executor_job(image.file.read)
        if not raw:
            raise web.HTTPBadRequest(text="The selected file was empty. Save a copy to your device and select it again.")
        framing = form.get("framing", "default")
        if framing == "dithered":
            if not is_path_segment(image.filename):
                raise web.HTTPBadRequest(text="Choose a data file with a valid filename.")
            if not await runtime.api_client.upload_dithered_image_data(raw, image.filename):
                raise web.HTTPBadGateway(text="The frame could not accept the pre-dithered data.")
            await runtime.coordinator.async_request_refresh()
            return web.Response(status=204)

        try:
            gallery = _GALLERY(form.get("gallery"))
        except vol.Invalid as err:
            raise web.HTTPBadRequest(text="Choose a gallery.") from err

        if framing not in ("default", "original", FILL_MODE_COVER):
            raise web.HTTPBadRequest(text="Choose a framing option.")
        crop = None
        if framing == FILL_MODE_COVER and "crop" in form:
            try:
                x, y, zoom = json.loads(form["crop"])
                if not (0 <= x <= 1 and 0 <= y <= 1 and 1 <= zoom <= 4):
                    raise ValueError
                crop = (x, y, zoom)
            except (TypeError, ValueError) as err:
                raise web.HTTPBadRequest(text="Choose a valid crop.") from err
        width, height = _frame_resolution(runtime)
        try:
            jpeg = await _to_jpeg_bytes(
                hass,
                entry,
                raw,
                process=framing != "original",
                screen_width=width,
                screen_height=height,
                fill_mode=FILL_MODE_COVER if framing == FILL_MODE_COVER else None,
                apply_exif_orientation=True,
                crop=crop,
            )
        except HomeAssistantError as err:
            raise web.HTTPBadRequest(text=str(err)) from err
        except (OSError, ValueError) as err:
            raise web.HTTPBadRequest(
                text=f"Home Assistant could not process this image ({len(raw):,} bytes). Try a copy saved as JPEG or PNG."
            ) from err
        library = _library(runtime)
        try:
            path = await library.async_upload_image(jpeg, _sanitize_filename(image.filename), gallery)
        except HomeAssistantError as err:
            raise web.HTTPBadGateway(text=str(err)) from err
        if not path:
            raise web.HTTPBadGateway(text="The frame could not upload the image.")
        return self.json(_image(path, _media_player(hass, entry_id), library))
