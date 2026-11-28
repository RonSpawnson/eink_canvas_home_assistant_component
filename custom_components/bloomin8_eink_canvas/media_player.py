"""Support for BLOOMIN8 E-Ink Canvas."""
from __future__ import annotations

import asyncio
import logging
import os
import time
from contextlib import suppress
from io import BytesIO
from typing import Any

from homeassistant.components.media_player import (
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    BrowseMedia,
    MediaClass,
    MediaType,
)
from homeassistant.components import media_source
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.components.media_player.browse_media import async_process_play_media_url
from homeassistant.exceptions import HomeAssistantError

from .thumbnail_utils import BytesLruTtlCache, guess_image_content_type
from .library import PREVIEW_MEDIA_TYPE

from .const import (
    DOMAIN,
    DEFAULT_NAME,
    CONF_ORIENTATION,
    CONF_FILL_MODE,
    CONF_CONTAIN_COLOR,
    ORIENTATION_LANDSCAPE,
    FILL_MODE_CONTAIN,
    FILL_MODE_COVER,
    FILL_MODE_AUTO,
    DEFAULT_ORIENTATION,
    DEFAULT_FILL_MODE,
    DEFAULT_CONTAIN_COLOR,
    CONTAIN_COLORS,
)

_LOGGER = logging.getLogger(__name__)

_CAMERA_MEDIA_PREFIX = "media-source://camera/"

# Media-player cards (and other clients) may refresh images frequently. If they load
# the image directly from the device, each HTTP request can reset the device's idle
# timer and prevent auto-sleep. To avoid that, we serve images via HA's
# media_player proxy and cache the bytes in-memory for a short time.
_MEDIA_IMAGE_CACHE_TTL_SECONDS = 60

# Browse-media thumbnails are usually much smaller than the "currently displayed" image,
# but clients may request many of them in a short time when the user opens a gallery.
# We therefore cache them longer and cap the cache size.
_BROWSE_IMAGE_CACHE_TTL_SECONDS = 30 * 60
_BROWSE_IMAGE_CACHE_MAX_ITEMS = 256


def _gallery_title(name: str) -> str:
    return "Default gallery" if name == "default" else name


def _playlist_media(name: str, children: list[BrowseMedia] | None = None) -> BrowseMedia:
    return BrowseMedia(
        title=name,
        media_class=MediaClass.PLAYLIST,
        media_content_type=MediaType.PLAYLIST,
        media_content_id=f"playlist:{name}",
        can_play=True,
        can_expand=True,
        children=children,
    )


def _media_source_image_filter(item: BrowseMedia) -> bool:
    """Keep images and cameras that can be played as stills.

    Home Assistant's media_source.async_browse_media expects content_filter to be a
    callable. It will always keep expandable items (directories/apps) regardless of
    the filter.
    """
    if (item.media_content_id or "").startswith(_CAMERA_MEDIA_PREFIX):
        return True
    media_type = getattr(item, "media_content_type", None)
    if media_type == MediaType.IMAGE:
        return True
    if isinstance(media_type, str) and media_type.startswith("image/"):
        return True
    return False


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the BLOOMIN8 E-Ink Canvas media player."""
    host = config_entry.data[CONF_HOST]
    name = config_entry.data.get(CONF_NAME, DEFAULT_NAME)

    coordinator = config_entry.runtime_data.coordinator

    # CoordinatorEntity.async_update triggers a coordinator refresh.
    # We already do an initial coordinator refresh during integration setup, so
    # update_before_add=True would cause an immediate extra HTTP fetch.
    async_add_entities([EinkDisplayMediaPlayer(coordinator, hass, config_entry, host, name)], False)


class EinkDisplayMediaPlayer(CoordinatorEntity, MediaPlayerEntity):
    """BLOOMIN8 E-Ink Canvas media player for displaying images."""

    @property
    def supported_features(self) -> MediaPlayerEntityFeature:
        features = MediaPlayerEntityFeature.PLAY_MEDIA | MediaPlayerEntityFeature.BROWSE_MEDIA
        if self.coordinator.data and self.coordinator.data.get("play_type") in (1, 2):
            features |= MediaPlayerEntityFeature.NEXT_TRACK
        return features

    def __init__(
        self,
        coordinator,
        hass: HomeAssistant,
        config_entry: ConfigEntry,
        host: str,
        name: str,
    ) -> None:
        """Initialize the media player."""
        super().__init__(coordinator)
        self.hass = hass
        self._config_entry = config_entry
        self._frame_id = config_entry.runtime_data.frame_id
        self._host = host
        self._device_name = name
        self._attr_name = None
        self._attr_unique_id = f"eink_display_{self._frame_id}_media_player"
        self._attr_state = MediaPlayerState.ON
        self._attr_media_content_type = MediaType.IMAGE
        # Force Home Assistant to proxy the image instead of handing out a direct
        # device URL to clients. This avoids clients repeatedly requesting the
        # device image and keeping the Canvas awake.
        self._attr_media_image_remotely_accessible = False
        self._attr_has_entity_name = True
        self._screen_width = None
        self._screen_height = None
        # Updates are driven by the shared coordinator (if polling enabled) or by
        # action-driven refreshes that push new snapshots into the coordinator.
        self._attr_should_poll = False

        # In-memory cache for the currently displayed image.
        self._media_image_cache_lock = asyncio.Lock()
        self._media_image_cache_path: str | None = None
        self._media_image_cache_bytes: bytes | None = None
        self._media_image_cache_content_type: str | None = None
        self._media_image_cache_fetched_at: float = 0.0

        # In-memory cache for browse-media thumbnails (keyed by device image path).
        self._browse_image_cache_lock = asyncio.Lock()
        self._browse_image_cache: BytesLruTtlCache[str] = BytesLruTtlCache(
            ttl_seconds=_BROWSE_IMAGE_CACHE_TTL_SECONDS,
            max_items=_BROWSE_IMAGE_CACHE_MAX_ITEMS,
        )

    async def async_added_to_hass(self) -> None:
        """Register callbacks when entity is added."""
        await super().async_added_to_hass()

        # Apply cached device info once on startup so the entity is usable
        # immediately after HA restart even if the device is asleep.
        self._handle_coordinator_update()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle coordinator updates (no network I/O)."""
        self._apply_device_info(self.coordinator.data)
        super()._handle_coordinator_update()

    def _apply_device_info(self, device_info: dict | None) -> None:
        """Apply frame state and screen dimensions."""
        if device_info:
            self._attr_state = MediaPlayerState.ON

            # Store screen resolution on first update
            if self._screen_width is None and self._screen_height is None:
                self._screen_width = device_info.get("width", 1200)
                self._screen_height = device_info.get("height", 1600)
                _LOGGER.info(
                    "Detected screen resolution: %dx%d",
                    self._screen_width,
                    self._screen_height,
                )

        else:
            self._attr_state = MediaPlayerState.OFF

    @property
    def device_info(self) -> DeviceInfo:
        """Return device information."""
        return DeviceInfo(
            identifiers={(DOMAIN, self._frame_id)},
            name=self._device_name,
            manufacturer="BLOOMIN8",
            model="E-Ink Canvas",
        )

    @property
    def media_image_url(self) -> str | None:
        """Return the current image URL for display."""
        if self.coordinator.data and self.coordinator.data.get("image"):
            return f"http://{self._host}{self.coordinator.data['image']}"
        return None

    async def async_get_media_image(self) -> tuple[bytes, str] | None:
        """Return bytes for the current media image.

        Home Assistant will serve this through the media_player proxy endpoint.
        We keep a small in-memory cache to avoid hitting the device repeatedly
        if the UI refreshes the image frequently.
        """
        image_path: str | None = None
        if self.coordinator.data:
            image_path = self.coordinator.data.get("image")

        if not image_path:
            return None

        now = time.monotonic()

        async with self._media_image_cache_lock:
            cached_path = self._media_image_cache_path
            cached_bytes = self._media_image_cache_bytes
            cached_type = self._media_image_cache_content_type
            cached_at = self._media_image_cache_fetched_at

            # Fresh cache hit
            if (
                cached_path == image_path
                and cached_bytes is not None
                and cached_type is not None
                and (now - cached_at) < _MEDIA_IMAGE_CACHE_TTL_SECONDS
            ):
                _LOGGER.debug(
                    "Serving cached media image via HA proxy (path=%s, age=%.1fs)",
                    image_path,
                    now - cached_at,
                )
                return (cached_bytes, cached_type)

            runtime_data = self._config_entry.runtime_data
            api_client = runtime_data.api_client

            _LOGGER.debug(
                "Fetching media image from device for HA proxy (path=%s)", image_path
            )
            image_bytes = await api_client.get_image_bytes(image_path, wake=False)

            if not image_bytes:
                # If the device is asleep/offline, returning the last cached
                # image is better than repeatedly trying (which could keep it
                # awake once it wakes).
                if cached_path == image_path and cached_bytes is not None and cached_type is not None:
                    _LOGGER.debug(
                        "Device image fetch failed; serving stale cached image (path=%s)",
                        image_path,
                    )
                    return (cached_bytes, cached_type)
                return None

            # Guess content-type from extension.
            content_type = guess_image_content_type(image_path)

            self._media_image_cache_path = image_path
            self._media_image_cache_bytes = image_bytes
            self._media_image_cache_content_type = content_type
            self._media_image_cache_fetched_at = now

            return (image_bytes, content_type)

    async def async_get_browse_image(
        self,
        media_content_type: str,
        media_content_id: str,
        media_image_id: str | None = None,
    ) -> tuple[bytes | None, str | None] | None:
        """Return bytes for a browse-media thumbnail.

        Home Assistant will serve this through a proxy endpoint.

        Security: never accept URLs here (SSRF). We only accept absolute device
        paths (starting with "/") and we additionally scope to known image
        folders.

        Battery: we never wake the device for thumbnail requests.
        """
        image_path = media_image_id or media_content_id
        if not image_path or not isinstance(image_path, str):
            return None

        if media_content_type == PREVIEW_MEDIA_TYPE:
            library = self._config_entry.runtime_data.library
            preview = await library.async_get_preview(image_path) if library else None
            return (preview, "image/jpeg") if preview else (None, None)

        # Only accept absolute device paths and scope to gallery images.
        # NOTE: We intentionally do not accept URLs.
        if not image_path.startswith("/gallerys/"):
            _LOGGER.debug(
                "Refusing browse image request for unsupported id (type=%s, id=%s)",
                media_content_type,
                image_path,
            )
            return None

        now = time.monotonic()

        async with self._browse_image_cache_lock:
            cached_fresh = self._browse_image_cache.get_fresh(image_path, now=now)
            if cached_fresh is not None:
                _LOGGER.debug(
                    "Serving cached browse image via HA proxy (path=%s, age=%.1fs)",
                    image_path,
                    now - cached_fresh.fetched_at,
                )
                return (cached_fresh.data, cached_fresh.content_type)

            cached_any = self._browse_image_cache.get_any(image_path)

            runtime_data = self._config_entry.runtime_data
            api_client = runtime_data.api_client

            _LOGGER.debug("Fetching browse image from device for HA proxy (path=%s)", image_path)
            image_bytes = await api_client.get_image_bytes(image_path, wake=False)
            if not image_bytes:
                # If we have a stale cache entry, prefer returning it over failing.
                if cached_any is not None:
                    _LOGGER.debug(
                        "Device browse image fetch failed; serving stale cached image (path=%s, age=%.1fs)",
                        image_path,
                        now - cached_any.fetched_at,
                    )
                    return (cached_any.data, cached_any.content_type)
                return None

            content_type = guess_image_content_type(image_path)
            self._browse_image_cache.set(image_path, data=image_bytes, content_type=content_type, now=now)

            return (image_bytes, content_type)

    @property
    def media_title(self) -> str | None:
        """Return the current media title."""
        if not self.coordinator.data or not self.coordinator.data.get("image"):
            return None

        image_path = self.coordinator.data.get("image", "")
        return image_path.split("/")[-1] if "/" in image_path else image_path

    async def async_update(self) -> None:
        """Update entity state from cached coordinator/runtime data (no I/O)."""
        self._apply_device_info(self.coordinator.data)

    async def async_media_next_track(self) -> None:
        """Play next track (show next image)."""
        runtime = self._config_entry.runtime_data
        if not await runtime.api_client.show_next():
            raise HomeAssistantError("Could not advance to the next image")
        await runtime.coordinator.async_request_refresh()

    async def async_play_media(self, media_type: str, media_id: str, **kwargs) -> None:
        """Display an image or start a playlist."""
        runtime_data = self._config_entry.runtime_data
        api_client = runtime_data.api_client

        if media_type == MediaType.PLAYLIST:
            name = media_id.removeprefix("playlist:")
            if not name or not await api_client.show_playlist(name):
                raise HomeAssistantError("Could not start the playlist")
            await runtime_data.coordinator.async_request_refresh()
            return

        if not (
            media_type == MediaType.IMAGE
            or media_type.startswith("image/")
            or media_id.startswith(_CAMERA_MEDIA_PREFIX)
        ):
            raise HomeAssistantError(f"Only images and playlists are supported, got: {media_type}")

        try:
            # Add log
            _LOGGER.debug(f"Playing media: {media_id}")

            # Ensure we have screen resolution
            if self._screen_width is None or self._screen_height is None:
                await runtime_data.coordinator.async_refresh_frame()

            if self._screen_width is None or self._screen_height is None:
                _LOGGER.error("Failed to detect screen resolution")
                return

            # Guard clause: Handle gallery images directly
            if media_id.startswith("/gallerys/"):
                success = await api_client.show_image(media_id)
                if success:
                    _LOGGER.debug(f"Successfully displayed image via /show API: {media_id}")
                else:
                    _LOGGER.error(f"Failed to show image: {media_id}")
                await runtime_data.coordinator.async_refresh_frame()
                return

            # Handle external images - upload and show
            image_data = await self._load_image_data(media_id)
            if not image_data:
                _LOGGER.error(f"Failed to load image: {media_id}")
                raise HomeAssistantError(f"Failed to load image: {media_id}")

            # Process image for e-ink display
            processed_image_data = await self._process_image(image_data)
            if not processed_image_data:
                _LOGGER.error("Failed to process image")
                raise HomeAssistantError("Failed to process image")

            # Generate filename and upload
            filename = f"ha_{int(time.time() * 1000)}.jpg"
            gallery = "default"
            uploaded_path = await api_client.upload_image(processed_image_data, filename, gallery=gallery)
            if not uploaded_path:
                _LOGGER.error(f"Upload failed: {filename}")
                raise HomeAssistantError(f"Upload failed: {filename}")

            _LOGGER.debug(f"Successfully uploaded image: {uploaded_path}")

            if not await api_client.show_image(uploaded_path):
                raise HomeAssistantError("The frame accepted the upload but could not display the image")
            _LOGGER.debug("Successfully displayed uploaded image: %s", uploaded_path)

            # Refresh device info
            await runtime_data.coordinator.async_refresh_frame()

        except Exception as err:
            _LOGGER.error(f"Error playing media: {str(err)}")
            _LOGGER.exception("Error playing media: %s", err)
            if isinstance(err, HomeAssistantError):
                raise
            raise HomeAssistantError(f"Error playing media: {err}") from err

    async def _load_image_data(self, media_id: str) -> bytes | None:
        """Load image data from file or URL."""
        if media_source.is_media_source_id(media_id):
            try:
                snapshot = await media_source.async_get_media_image(self.hass, media_id)
            except HomeAssistantError as err:
                if (
                    not media_id.startswith(_CAMERA_MEDIA_PREFIX)
                    or err.translation_domain != "camera"
                    or err.translation_key != "image_unavailable"
                ):
                    raise
                from homeassistant.components.camera.helper import (  # noqa: PLC0415
                    async_get_stream_image,
                    get_camera_from_entity_id,
                )

                camera = get_camera_from_entity_id(self.hass, media_id.removeprefix(_CAMERA_MEDIA_PREFIX))
                # Some cameras already use the stream for the snapshot request.
                if not camera.use_stream_for_stills:
                    with suppress(TimeoutError):
                        async with asyncio.timeout(10):
                            if frame := await async_get_stream_image(camera):
                                return frame
                raise
            if snapshot is not None:
                return snapshot.content
            item = await media_source.async_resolve_media(self.hass, media_id, self.entity_id)
            if item.path is not None:
                return await self.hass.async_add_executor_job(item.path.read_bytes)
            media_id = async_process_play_media_url(self.hass, item.url)

        # Handle URL
        if not media_id.startswith("/"):
            session = async_get_clientsession(self.hass)
            async with session.get(media_id) as response:
                if response.status != 200:
                    _LOGGER.error("Failed to download image from URL: %s", response.status)
                    return None
                return await response.read()

        # Handle local file
        if not await self.hass.async_add_executor_job(os.path.exists, media_id):
            _LOGGER.error("File does not exist: %s", media_id)
            return None

        def read_file():
            with open(media_id, "rb") as f:
                return f.read()

        return await self.hass.async_add_executor_job(read_file)

    async def _process_image(self, image_data: bytes) -> bytes | None:
        """Process image for e-ink display with orientation and fill mode support."""
        try:
            # Lazy import: Pillow can be heavy and may trigger HA's
            # "blocking import_module" detector during platform setup.
            from PIL import Image  # noqa: PLC0415

            image = Image.open(BytesIO(image_data))
            _LOGGER.debug("Processing image: %s, size: %s", image.format, image.size)

            # Get configuration
            orientation = self._config_entry.options.get(CONF_ORIENTATION, DEFAULT_ORIENTATION)
            fill_mode = self._config_entry.options.get(CONF_FILL_MODE, DEFAULT_FILL_MODE)
            contain_color = self._config_entry.options.get(CONF_CONTAIN_COLOR, DEFAULT_CONTAIN_COLOR)

            _LOGGER.debug(
                "Image processing config - orientation: %s, fill_mode: %s, contain_color: %s",
                orientation, fill_mode, contain_color
            )

            # Convert to RGB if needed
            image = await self.hass.async_add_executor_job(
                self._convert_to_rgb, image
            )

            # Process image with orientation and fill mode
            image = await self.hass.async_add_executor_job(
                self._process_with_orientation,
                image,
                orientation,
                fill_mode,
                contain_color
            )

            # Convert to JPEG
            def save_image():
                img_byte_arr = BytesIO()
                image.save(img_byte_arr, format='JPEG', quality=95)
                return img_byte_arr.getvalue()

            return await self.hass.async_add_executor_job(save_image)

        except Exception as err:
            _LOGGER.exception("Error processing image: %s", err)
            return None

    def _convert_to_rgb(self, image: Any) -> Any:
        """Convert image to RGB format."""
        if image.mode in ('RGBA', 'LA') or (image.mode == 'P' and 'transparency' in image.info):
            from PIL import Image  # noqa: PLC0415

            background = Image.new('RGB', image.size, (255, 255, 255))
            if image.mode == 'P':
                image = image.convert('RGBA')
            background.paste(image, mask=image.split()[-1])
            return background
        elif image.mode != 'RGB':
            return image.convert('RGB')
        return image

    def _hex_to_rgb(self, hex_color: str) -> tuple[int, int, int]:
        """Convert hex color string to RGB tuple."""
        hex_color = hex_color.lstrip('#')
        if len(hex_color) != 6:
            return (255, 255, 255)  # Default to white
        try:
            return (
                int(hex_color[0:2], 16),
                int(hex_color[2:4], 16),
                int(hex_color[4:6], 16),
            )
        except ValueError:
            return (255, 255, 255)

    def _process_with_orientation(
        self,
        image: Any,
        orientation: str,
        fill_mode: str,
        contain_color: str
    ) -> Any:
        """Process image based on orientation and fill mode settings.

        The device API always expects portrait images. For landscape orientation,
        we create a landscape-oriented image then rotate it 90° clockwise.
        """
        # Screen resolution (always portrait from device)
        screen_width = self._screen_width or 1200   # e.g., 1200
        screen_height = self._screen_height or 1600  # e.g., 1600

        # Determine canvas dimensions based on orientation
        canvas_is_landscape = (orientation == ORIENTATION_LANDSCAPE)
        if canvas_is_landscape:
            # For landscape, we work with swapped dimensions first
            target_width = screen_height  # 1600
            target_height = screen_width  # 1200
        else:
            target_width = screen_width   # 1200
            target_height = screen_height  # 1600

        # Determine if image is landscape
        image_is_landscape = image.width > image.height

        # Determine actual fill mode
        if fill_mode == FILL_MODE_AUTO:
            # Same orientation -> cover, different -> contain
            if image_is_landscape == canvas_is_landscape:
                actual_fill_mode = FILL_MODE_COVER
            else:
                actual_fill_mode = FILL_MODE_CONTAIN
        else:
            actual_fill_mode = fill_mode

        _LOGGER.debug(
            "Processing: image %dx%d (%s), canvas %dx%d (%s), fill_mode: %s -> %s",
            image.width, image.height,
            "landscape" if image_is_landscape else "portrait",
            target_width, target_height,
            "landscape" if canvas_is_landscape else "portrait",
            fill_mode, actual_fill_mode
        )

        # Apply fill mode
        if actual_fill_mode == FILL_MODE_COVER:
            processed = self._cover_image(image, target_width, target_height)
        else:  # FILL_MODE_CONTAIN
            # Convert color key (e.g., "white") to hex value (e.g., "#FFFFFF")
            hex_color = CONTAIN_COLORS.get(contain_color, "#FFFFFF")
            bg_color = self._hex_to_rgb(hex_color)
            processed = self._contain_image(image, target_width, target_height, bg_color)

        # If landscape orientation, rotate 90° clockwise to make it portrait for API
        if canvas_is_landscape:
            processed = processed.rotate(-90, expand=True)
            _LOGGER.debug("Rotated image for landscape display: %dx%d", processed.width, processed.height)

        _LOGGER.debug("Final processed image size: %dx%d", processed.width, processed.height)
        return processed

    def _cover_image(
        self,
        image: Any,
        target_width: int,
        target_height: int
    ) -> Any:
        """Scale and crop image to cover the target area (center crop)."""
        from PIL import Image  # noqa: PLC0415

        image_aspect = image.width / image.height
        target_aspect = target_width / target_height

        if image_aspect > target_aspect:
            # Image is wider - fit to height, crop width
            scaled_height = target_height
            scaled_width = int(target_height * image_aspect)
        else:
            # Image is taller - fit to width, crop height
            scaled_width = target_width
            scaled_height = int(target_width / image_aspect)

        # Scale image
        scaled_image = image.resize((scaled_width, scaled_height), Image.Resampling.LANCZOS)

        # Center crop
        x_offset = (scaled_width - target_width) // 2
        y_offset = (scaled_height - target_height) // 2
        return scaled_image.crop((
            x_offset,
            y_offset,
            x_offset + target_width,
            y_offset + target_height
        ))

    def _contain_image(
        self,
        image: Any,
        target_width: int,
        target_height: int,
        bg_color: tuple[int, int, int]
    ) -> Any:
        """Scale image to fit within target area, fill remaining with background color."""
        from PIL import Image  # noqa: PLC0415

        image_aspect = image.width / image.height
        target_aspect = target_width / target_height

        if image_aspect > target_aspect:
            # Image is wider - fit to width
            scaled_width = target_width
            scaled_height = int(target_width / image_aspect)
        else:
            # Image is taller - fit to height
            scaled_height = target_height
            scaled_width = int(target_height * image_aspect)

        # Scale image
        scaled_image = image.resize((scaled_width, scaled_height), Image.Resampling.LANCZOS)

        # Create background and paste centered
        background = Image.new('RGB', (target_width, target_height), bg_color)
        x_offset = (target_width - scaled_width) // 2
        y_offset = (target_height - scaled_height) // 2
        background.paste(scaled_image, (x_offset, y_offset))

        return background

    async def async_browse_media(self, media_content_type: str | None = None, media_content_id: str | None = None) -> BrowseMedia:
        """Browse frame galleries, playlists, and Home Assistant media."""
        media_id = media_content_id or ""
        is_playlist = media_id == "playlists" or media_id.startswith("playlist:")
        try:
            if media_id in ("", "device_galleries") or media_id.startswith("gallery:") or is_playlist:
                runtime = self._config_entry.runtime_data
                if runtime.library is not None and (
                    not runtime.library.synced or (is_playlist and not self.coordinator.playlists_cached)
                ):
                    try:
                        await runtime.async_initialize_library(self.hass, self._config_entry)
                    except HomeAssistantError as err:
                        _LOGGER.warning("Could not initialize frame library: %s", err)
            if media_id in ("", "device_galleries"):
                return self._browse_root()
            elif media_id.startswith("gallery:"):
                return self._browse_gallery_images(media_id.removeprefix("gallery:"))
            elif media_id == "playlists":
                return self._browse_playlists()
            elif is_playlist:
                return self._browse_playlist(media_id.removeprefix("playlist:"))
            elif media_id == "local_media":
                # Show the *media source root* so the user can browse all providers
                # (local media, camera sources, streamers, TTS, ...). Individual
                # providers may still error if not configured, which is handled in
                # the exception path below.
                # Don't apply the filter at the root provider list — some
                # providers validate config eagerly and would emit errors before
                # the user even picks one.
                return await media_source.async_browse_media(
                    self.hass,
                    None,
                )
            else:
                # If possible, keep browsing focused on images to avoid listing
                # irrelevant audio/video items for an e-ink photo frame.
                # NOTE: We intentionally do *not* apply the filter at the root
                # provider list (media_content_id=None), because some providers may
                # validate config eagerly and emit errors even before the user selects
                # a provider.
                return await media_source.async_browse_media(
                    self.hass,
                    media_content_id,
                    content_filter=_media_source_image_filter,
                )
        except Exception as err:
            # This often happens when Home Assistant has no media directory configured.
            # Avoid spamming ERROR logs for an expected setup condition.
            msg = str(err)
            if "Media directory" in msg and "does not exist" in msg:
                _LOGGER.warning(
                    "Media browsing unavailable: %s. Configure a media directory in Home Assistant to use Local Media.",
                    msg,
                )
            else:
                _LOGGER.error("Error browsing media: %s", msg)
            return BrowseMedia(
                title="Error",
                media_class=MediaClass.DIRECTORY,
                media_content_type="directory",
                media_content_id="",
                can_play=False,
                can_expand=False,
                children=[],
            )

    def _browse_root(self) -> BrowseMedia:
        """Browse root level - show device galleries and local media."""
        runtime = self._config_entry.runtime_data
        library = runtime.library
        names = library.galleries if library is not None else ()
        children = [
            BrowseMedia(
                title=_gallery_title(name),
                media_class=MediaClass.DIRECTORY,
                media_content_type="directory",
                media_content_id=f"gallery:{name}",
                can_play=False,
                can_expand=True,
            )
            for name in names
        ]
        children.extend(
            BrowseMedia(
                title=title,
                media_class=MediaClass.DIRECTORY,
                media_content_type="directory",
                media_content_id=media_id,
                can_play=False,
                can_expand=True,
            )
            for title, media_id in (("Playlists", "playlists"), ("Home Assistant Media", "local_media"))
        )
        return BrowseMedia(
            title="Media Browser",
            media_class=MediaClass.DIRECTORY,
            media_content_type="directory",
            media_content_id="",
            can_play=False,
            can_expand=True,
            children=children,
        )

    def _browse_gallery_images(self, gallery_name: str) -> BrowseMedia:
        """Browse images in a specific gallery."""
        runtime_data = self._config_entry.runtime_data
        library = runtime_data.library
        names = library.galleries.get(gallery_name, {}) if library is not None else ()
        children = [
            self._browse_frame_image(f"/gallerys/{gallery_name}/{name}", name) for name in names
        ]
        return BrowseMedia(
            title=_gallery_title(gallery_name),
            media_class=MediaClass.DIRECTORY,
            media_content_type="directory",
            media_content_id=f"gallery:{gallery_name}",
            can_play=False,
            can_expand=True,
            children=children,
        )

    def _browse_playlists(self) -> BrowseMedia:
        playlists = self.coordinator.cached_playlists()
        return BrowseMedia(
            title="Playlists",
            media_class=MediaClass.DIRECTORY,
            media_content_type="directory",
            media_content_id="playlists",
            can_play=False,
            can_expand=True,
            children=[_playlist_media(playlist["name"]) for playlist in playlists],
        )

    def _browse_playlist(self, name: str) -> BrowseMedia:
        playlist = self.coordinator.cached_playlist(name)
        if playlist is None:
            raise HomeAssistantError("Playlist is unavailable in the frame library cache")
        children = []
        for image in playlist["list"]:
            path = image.get("name") if isinstance(image, dict) else None
            if isinstance(path, str) and path.startswith("/gallerys/"):
                children.append(self._browse_frame_image(path, path.rsplit("/", 1)[-1]))
        return _playlist_media(name, children)

    def _browse_frame_image(self, path: str, title: str) -> BrowseMedia:
        # Proxy thumbnails so remote clients can browse through Home Assistant.
        library = self._config_entry.runtime_data.library
        preview = library.image(path).get("preview") if library is not None else None
        thumbnail = (
            self.get_browse_image_url(PREVIEW_MEDIA_TYPE, preview, media_image_id=path)
            if preview else None
        )
        return BrowseMedia(
            title=title,
            media_class=MediaClass.IMAGE,
            media_content_type="image/jpeg",
            media_content_id=path,
            can_play=True,
            can_expand=False,
            thumbnail=thumbnail,
        )
