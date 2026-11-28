from inspect import unwrap
from io import BytesIO
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from aiohttp.web_request import FileField
from PIL import Image

from homeassistant.exceptions import HomeAssistantError, Unauthorized

from custom_components.bloomin8_eink_canvas import panel


class LibraryPanelTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.api = AsyncMock()
        self.coordinator = Mock(data={"width": 480, "height": 800})
        self.runtime = panel.RuntimeData("frame", self.api, self.coordinator)
        self.hass = Mock(data={panel.DOMAIN: {"one": self.runtime}})
        self.connection = Mock(user=Mock(is_admin=True))

    async def test_register_admin_iframe_once(self):
        self.hass.http.async_register_static_paths = AsyncMock()
        self.hass.async_add_executor_job = AsyncMock(side_effect=lambda work: work())
        with patch.object(panel.websocket_api, "async_register_command") as register:
            await panel.async_setup_panel(self.hass)
        self.assertEqual(register.call_count, 4)
        self.hass.http.register_view.assert_called_once_with(panel.PanelImageUploadView)
        with (
            patch.object(panel.frontend, "async_panel_exists", side_effect=[False, True]),
            patch.object(panel.panel_custom, "async_register_panel") as show,
        ):
            await panel.async_show_panel(self.hass)
            await panel.async_show_panel(self.hass)
        show.assert_awaited_once()
        self.assertTrue(show.call_args.kwargs["embed_iframe"])
        self.assertTrue(show.call_args.kwargs["require_admin"])
        self.assertNotIn("config_panel_domain", show.call_args.kwargs)

    async def test_gallery_page_uses_cursor_and_returns_only_image_paths(self):
        self.api.get_gallery_images.return_value = {
            "data": [{"name": "photo.jpg"}, {"name": "../other.jpg"}],
            "cursor_next": "older.jpg",
            "more": True,
        }
        player = Mock()
        player.get_browse_image_url.return_value = "/api/preview"
        with patch.object(panel, "_media_player", return_value=player):
            await unwrap(panel._ws_galleries)(
                self.hass, self.connection,
                {"id": 1, "entry_id": "one", "name": "travel", "offset": 24, "cursor": "first.jpg"},
            )
        self.api.get_gallery_images.assert_awaited_once_with(
            "travel", 24, 24, full=True, cursor="first.jpg"
        )
        self.connection.send_result.assert_called_once_with(
            1,
            {
                "images": [{"name": "photo.jpg", "path": "/gallerys/travel/photo.jpg", "thumbnail": "/api/preview"}],
                "next_page": {"cursor": "older.jpg", "offset": 26},
            },
        )

    async def test_playlist_save_targets_one_frame_and_reports_failure(self):
        other_api = AsyncMock()
        self.hass.data[panel.DOMAIN]["two"] = panel.RuntimeData("other", other_api, Mock())
        self.coordinator.async_put_playlist = AsyncMock(side_effect=[True, False])
        playlist = {
            "name": "Family",
            "type": "time",
            "time_offset": 3600,
            "list": [{"name": "/gallerys/travel/photo.jpg", "time": "08:30:00"}],
        }
        message = panel._ws_update._ws_schema(
            {
                "id": 1, "type": f"{panel.DOMAIN}/library/update", "entry_id": "one",
                "update": {"operation": "save_playlist", "playlist": playlist},
            }
        )
        self.connection.user.is_admin = False
        with self.assertRaises(Unauthorized):
            panel._ws_update(self.hass, self.connection, message)
        self.coordinator.async_put_playlist.assert_not_awaited()

        handler = unwrap(panel._ws_update)
        await handler(self.hass, self.connection, message)
        self.coordinator.async_put_playlist.assert_awaited_once_with(playlist)
        self.connection.send_result.assert_called_once_with(1)
        with self.assertRaisesRegex(HomeAssistantError, "could not save playlist"):
            await handler(self.hass, self.connection, message)
        other_api.put_playlist.assert_not_called()

    async def test_upload_uses_existing_frame_image_processing(self):
        entry = Mock(entry_id="one", options={})
        self.hass.config_entries.async_get_entry.return_value = entry
        self.hass.async_add_executor_job = AsyncMock(side_effect=lambda work: work())
        self.api.upload_image.return_value = "/gallerys/travel/test.jpg"
        image = BytesIO()
        Image.new("RGB", (32, 48)).save(image, "PNG")
        image.seek(0)
        request = Mock(
            app={panel.KEY_HASS: self.hass},
            post=AsyncMock(return_value={"gallery": "travel", "image": FileField(
                "image", "test.png", image, "image/png", {},
            )}),
        )
        path = await unwrap(panel.PanelImageUploadView.post)(panel.PanelImageUploadView(), request, "one")
        self.assertEqual(path.status, 200)
        upload = self.api.upload_image.await_args
        self.assertEqual(upload.args[1], "test.jpg")
        self.assertEqual(upload.kwargs, {"gallery": "travel", "show_now": False})
        with Image.open(BytesIO(upload.args[0])) as jpeg:
            self.assertEqual(jpeg.size, (480, 800))
