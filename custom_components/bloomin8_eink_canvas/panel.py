"""Home Assistant panel for the frame's local media library."""

from pathlib import Path

from aiohttp import web
from aiohttp.web_request import FileField
import voluptuous as vol

from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import KEY_HASS, HomeAssistantView, StaticPathConfig, require_admin
from homeassistant.components.media_player import MediaPlayerEntity
from homeassistant.components.media_player.const import DATA_COMPONENT, MediaType
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util.hass_dict import HassKey

from . import RuntimeData, _get_screen_resolution, _sanitize_filename, _to_jpeg_bytes
from .const import DOMAIN

_PANEL_PATH = "bloomin8"
_ASSET_URL = f"/{DOMAIN}_panel"
_MODULE_URL: HassKey[str] = HassKey(f"{DOMAIN}.panel_module_url")
_ENTRY = {vol.Required("entry_id"): str}
_NAME = vol.All(str, vol.Strip, vol.Length(min=1))


def _segment(value: str) -> str:
    if (
        not isinstance(value, str)
        or not value
        or value in (".", "..")
        or any(char in value for char in "/\\%?#\x00")
    ):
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
    for command in (_ws_frames, _ws_galleries, _ws_playlists, _ws_update):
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


def _image(path: str, player: MediaPlayerEntity | None) -> dict:
    return {
        "name": path.rsplit("/", 1)[1],
        "path": path,
        "thumbnail": (
            player.get_browse_image_url(MediaType.IMAGE, path, media_image_id=path)
            if player is not None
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
            frames.append({
                "id": entry.entry_id,
                "name": entry.title,
                "entity_id": player.entity_id if player is not None else None,
            })
    connection.send_result(msg["id"], frames)


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/galleries",
        **_ENTRY,
        vol.Optional("name"): _GALLERY,
        vol.Optional("offset", default=0): vol.All(int, vol.Range(min=0)),
        vol.Optional("cursor"): str,
    }
)
@websocket_api.async_response
async def _ws_galleries(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    entry_id = msg["entry_id"]
    api = _frame(hass, entry_id).api_client
    if "name" not in msg:
        galleries = await api.get_galleries()
        if galleries is None:
            raise HomeAssistantError("Could not load galleries from the frame.")
        connection.send_result(msg["id"], galleries)
        return

    gallery, offset, cursor = msg["name"], msg["offset"], msg.get("cursor")
    page = await api.get_gallery_images(gallery, offset, 24, full=True, cursor=cursor)
    if page is None:
        raise HomeAssistantError("Could not load images from this gallery.")
    player = _media_player(hass, entry_id)
    images = []
    for item in page["data"]:
        try:
            name = _segment(item["name"])
        except (KeyError, TypeError, vol.Invalid):
            continue
        images.append(_image(f"/gallerys/{gallery}/{name}", player))

    next_page = None
    next_offset = offset + len(page["data"])
    if next_cursor := page.get("cursor_next"):
        if page.get("more") and next_cursor != cursor:
            next_page = {"cursor": next_cursor, "offset": next_offset}
    elif page["data"] and next_offset < (page.get("total") or 0):
        next_page = {"offset": next_offset}
    connection.send_result(msg["id"], {"images": images, "next_page": next_page})


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/playlists",
        **_ENTRY,
        vol.Optional("name"): _NAME,
        vol.Optional("refresh", default=False): bool,
    }
)
@websocket_api.async_response
async def _ws_playlists(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    entry_id = msg["entry_id"]
    coordinator = _frame(hass, entry_id).coordinator
    if "name" not in msg:
        playlists = await coordinator.async_list_playlists(use_cache=not msg["refresh"])
        if playlists is None:
            raise HomeAssistantError("Could not load playlists from the frame.")
        connection.send_result(msg["id"], playlists)
        return

    playlist = await coordinator.async_get_playlist(msg["name"], use_cache=not msg["refresh"])
    if playlist is None:
        raise HomeAssistantError("Could not load this playlist from the frame.")
    player = _media_player(hass, entry_id)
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
            items.append(item | _image(path, player) | {"name": path})
    connection.send_result(msg["id"], playlist | {"list": items})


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
                vol.Required("operation"): vol.In(("show_image", "delete_image")),
                vol.Required("path"): _IMAGE_PATH,
            },
            {
                vol.Required("operation"): vol.In(("show_playlist", "delete_playlist")),
                vol.Required("name"): _NAME,
            },
            {vol.Required("operation"): "save_playlist", vol.Required("playlist"): _PLAYLIST},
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
            success = await api.create_gallery(update["name"])
        case "delete_gallery":
            success = await api.delete_gallery(update["name"])
        case "delete_image":
            _, _, gallery, filename = update["path"].split("/")
            success = await api.delete_image(filename, gallery=gallery)
        case "show_image":
            success = await api.show_image(update["path"])
        case "save_playlist":
            success = await runtime.coordinator.async_put_playlist(update["playlist"])
        case "delete_playlist":
            success = await runtime.coordinator.async_delete_playlist(update["name"])
        case "show_playlist":
            success = await api.show_playlist(update["name"])
        case "next":
            success = await api.show_next()
        case _:
            raise HomeAssistantError("Unknown frame operation.")
    if not success:
        if operation == "next":
            raise HomeAssistantError("The frame could not advance to the next image.")
        raise HomeAssistantError(f"The frame could not {operation.replace('_', ' ')}.")
    if operation in ("show_image", "show_playlist", "next"):
        await runtime.coordinator.async_request_refresh()
    connection.send_result(msg["id"])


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
        try:
            gallery = _GALLERY(form.get("gallery"))
        except vol.Invalid as err:
            raise web.HTTPBadRequest(text="Choose a gallery.") from err

        raw = await hass.async_add_executor_job(image.file.read)
        width, height = await _get_screen_resolution(hass, entry)
        try:
            jpeg = await _to_jpeg_bytes(
                hass, entry, raw, process=True, screen_width=width, screen_height=height
            )
        except (OSError, ValueError) as err:
            raise web.HTTPBadRequest(text="Could not read this image file.") from err
        path = await runtime.api_client.upload_image(
            jpeg, _sanitize_filename(image.filename), gallery=gallery, show_now=False
        )
        if not path:
            raise web.HTTPBadGateway(text="The frame could not upload the image.")
        return self.json({"path": path})
