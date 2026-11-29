import json
from inspect import unwrap
from io import BytesIO
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from aiohttp import ClientSession, web
from aiohttp.test_utils import TestServer
from aiohttp.web_request import FileField
from PIL import Image

from homeassistant.exceptions import HomeAssistantError, Unauthorized

from custom_components.bloomin8_eink_canvas import panel
from custom_components.bloomin8_eink_canvas.api_client import EinkCanvasApiClient


class LibraryPanelTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.api = AsyncMock()
        self.coordinator = Mock(data={"width": 480, "height": 800})
        self.library = Mock()
        self.runtime = panel.RuntimeData("frame", self.api, self.coordinator, library=self.library)
        self.hass = Mock(data={panel.DOMAIN: {"one": self.runtime}})
        self.connection = Mock(user=Mock(is_admin=True))

    async def test_register_admin_iframe_once(self):
        self.hass.http.async_register_static_paths = AsyncMock()
        self.hass.async_add_executor_job = AsyncMock(side_effect=lambda work: work())
        with patch.object(panel.websocket_api, "async_register_command") as register:
            await panel.async_setup_panel(self.hass)
        self.assertEqual(register.call_count, 6)
        self.assertEqual([c.args[0] for c in self.hass.http.register_view.call_args_list], [panel.PanelImageUploadView, panel.FrameLogsView])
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

    def test_frames_reports_library_sync_state(self):
        registry = self.enterContext(patch.object(panel.er, "async_get")).return_value
        registry.async_get_entity_id.side_effect = lambda domain, *_: (
            "select.living_room_idle" if domain == "select" else "sensor.living_room_battery"
        )
        self.coordinator.data["battery"] = 64
        self.hass.config_entries.async_entries.return_value = [
            Mock(entry_id="one", title="Living Room", state=panel.ConfigEntryState.LOADED, options={}),
        ]
        self.library.galleries = {}
        for galleries_synced, playlists_cached in ((False, True), (True, False), (True, True)):
            with self.subTest(galleries_synced=galleries_synced, playlists_cached=playlists_cached):
                self.library.synced = galleries_synced
                self.coordinator.playlists_cached = playlists_cached
                unwrap(panel._ws_frames)(self.hass, self.connection, {"id": 1})
                self.assertEqual(
                    self.connection.send_result.call_args.args,
                    (1, [{
                        "id": "one", "name": "Living Room", "entity_id": None,
                        "idle_entity_id": "select.living_room_idle",
                        "battery_entity_id": "sensor.living_room_battery", "battery": 64,
                        "library_synced": galleries_synced and playlists_cached,
                        "screen": {
                            "width": 480, "height": 800,
                            "orientation": panel.DEFAULT_ORIENTATION,
                            "fill_mode": panel.DEFAULT_FILL_MODE,
                            "contain_color": panel.DEFAULT_CONTAIN_COLOR,
                        },
                    }]),
                )
        self.api.get_galleries.assert_not_called()
        registry.async_get_entity_id.assert_called_with("sensor", panel.DOMAIN, "eink_display_frame_battery")

    async def test_gallery_browses_complete_cache_without_a_frame_request(self):
        self.library.galleries = {"travel": {"photo.jpg": {}, "older.jpg": {}}}
        self.library.image.side_effect = [{"preview": "cached"}, {}]
        player = Mock()
        player.get_browse_image_url.return_value = "/api/preview"
        with patch.object(panel, "_media_player", return_value=player):
            await unwrap(panel._ws_galleries)(
                self.hass, self.connection,
                {"id": 1, "entry_id": "one", "name": "travel"},
            )
        self.api.get_gallery_images.assert_not_awaited()
        player.get_browse_image_url.assert_called_once_with(
            panel.PREVIEW_MEDIA_TYPE, "cached", media_image_id="/gallerys/travel/photo.jpg"
        )
        self.connection.send_result.assert_called_once_with(
            1,
            {
                "images": [
                    {"name": "photo.jpg", "path": "/gallerys/travel/photo.jpg", "thumbnail": "/api/preview"},
                    {"name": "older.jpg", "path": "/gallerys/travel/older.jpg", "thumbnail": None},
                ],
            },
        )

    async def test_playlist_rows_show_up_to_seven_cached_previews_in_order(self):
        self.coordinator.cached_playlists.return_value = [{"name": "Family"}, {"name": "Empty"}]
        paths = [f"/gallerys/travel/{i}.jpg" for i in range(9)]
        self.coordinator.cached_playlist.side_effect = [{"list": [{"name": path, "duration": 60 if path == paths[-1] else 10800} for path in paths]}, None]
        self.library.image.side_effect = lambda path: {} if path == paths[0] else {"preview": path}
        player = Mock()
        player.get_browse_image_url.side_effect = lambda _type, key, **kwargs: f"/api/preview{key}"
        with patch.object(panel, "_media_player", return_value=player):
            await unwrap(panel._ws_playlists)(
                self.hass, self.connection, {"id": 1, "entry_id": "one"},
            )
        expected = [f"/api/preview{path}" for path in paths[1:8]]
        self.connection.send_result.assert_called_once_with(1, [
            {"name": "Family", "shortest_duration": 60, "thumbnail": expected[0], "thumbnails": expected},
            {"name": "Empty", "shortest_duration": None, "thumbnail": None, "thumbnails": []},
        ])
        self.assertEqual(self.library.image.call_count, 8)
        self.assertEqual(self.api.mock_calls, [])

    async def test_playlist_picker_uses_cached_membership_and_appends_at_selected_time(self):
        path = "/gallerys/travel/sunrise.jpg"
        self.coordinator.cached_playlists.return_value = [{"name": "Travel"}, {"name": "Morning"}]
        self.coordinator.cached_playlist.side_effect = [{"list": [{"name": path}]}, {"type": "time", "list": []}]
        with patch.object(panel, "_media_player", return_value=None):
            await unwrap(panel._ws_playlists)(
                self.hass, self.connection, {"id": 1, "entry_id": "one", "photo": path},
            )
        self.connection.send_result.assert_called_once_with(1, [
            {"name": "Travel", "type": "duration", "included": True},
            {"name": "Morning", "type": "time", "included": False},
        ])
        self.assertFalse(self.api.mock_calls)
        self.coordinator.async_add_photo_to_playlist = AsyncMock(return_value=True)
        await unwrap(panel._ws_update)(self.hass, self.connection, {
            "id": 2, "entry_id": "one", "update": {
                "operation": "add_photo_to_playlist", "name": "Morning", "path": path, "time": "08:00:00",
            },
        })
        self.coordinator.async_add_photo_to_playlist.assert_awaited_once_with("Morning", path, "08:00:00")
        self.connection.send_result.assert_called_with(2, {"added": True})

    async def test_preview_retry_returns_the_refreshed_thumbnail(self):
        path = "/gallerys/travel/photo.jpg"
        self.library.async_refresh_preview = AsyncMock(return_value=True)
        self.library.image.return_value = {"preview": "repaired"}
        player = Mock()
        player.get_browse_image_url.return_value = "/api/repaired-preview"
        with patch.object(panel, "_media_player", return_value=player):
            await unwrap(panel._ws_preview)(
                self.hass, self.connection, {"id": 1, "entry_id": "one", "path": path},
            )
        self.library.async_refresh_preview.assert_awaited_once_with(path, wake=True)
        self.connection.send_result.assert_called_once_with(
            1, {"name": "photo.jpg", "path": path, "thumbnail": "/api/repaired-preview"},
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

    async def test_admin_can_list_and_download_individual_frame_logs(self):
        frame = web.Application()
        body = b"frame log line\n" * 8000
        name = "2026-11-29.log"

        async def files(_request):
            return web.json_response([name, "../anything", "2026-11-28.log"])

        async def log(_request):
            return web.Response(body=body)

        frame.router.add_get("/log/list", files)
        frame.router.add_get("/log/" + name, log)
        async with TestServer(frame) as device, ClientSession() as session:
            api = object.__new__(EinkCanvasApiClient)
            api._host = device.make_url("/").authority
            api._session = session
            api.async_ensure_awake = AsyncMock(return_value=True)
            self.runtime.api_client = api
            app = web.Application()
            app[panel.KEY_HASS] = self.hass
            view = panel.FrameLogsView()

            async def handler(request):
                return await unwrap(view.get)(view, request, "one", request.match_info.get("filename"))

            app.router.add_get("/logs", handler)
            app.router.add_get("/logs/{filename}", handler)
            async with TestServer(app) as server:
                async with session.get(server.make_url("/logs")) as response:
                    self.assertEqual(await response.json(), [name, "2026-11-28.log"])
                async with session.get(server.make_url("/logs/" + name)) as response:
                    self.assertIn(name, response.headers["Content-Disposition"])
                    self.assertEqual(await response.read(), body)
                async with session.get(server.make_url("/logs/invalid")) as response:
                    self.assertEqual(response.status, 404)
                self.assertEqual(api.async_ensure_awake.await_count, 2)

    async def test_upload_uses_existing_frame_image_processing(self):
        entry = Mock(entry_id="one", options={panel.CONF_CONTAIN_COLOR: "#000000"})
        self.hass.config_entries.async_get_entry.return_value = entry
        self.hass.async_add_executor_job = AsyncMock(side_effect=lambda work: work())
        self.library.async_upload_image = AsyncMock(return_value="/gallerys/travel/test.jpg")
        for framing, size, edge in (
            (None, (480, 800), 0),
            ("cover", (480, 800), 255),
            ("original", (48, 32), 255),
        ):
            with self.subTest(framing=framing):
                image = BytesIO()
                Image.new("RGB", (48, 32), "white").save(image, "PNG")
                image.seek(0)
                form = {"gallery": "travel", "image": FileField("image", "test.png", image, "image/png", {})}
                if framing is not None:
                    form["framing"] = framing
                request = Mock(app={panel.KEY_HASS: self.hass}, post=AsyncMock(return_value=form))
                path = await unwrap(panel.PanelImageUploadView.post)(panel.PanelImageUploadView(), request, "one")
                self.assertEqual(path.status, 200)
                upload = self.library.async_upload_image.await_args
                self.assertEqual(upload.args[1:], ("test.jpg", "travel"))
                with Image.open(BytesIO(upload.args[0])) as jpeg:
                    self.assertEqual(jpeg.size, size)
                    self.assertEqual(jpeg.getpixel((0, 0)), (edge, edge, edge))

    async def test_frame_data_upload_preserves_bytes_and_reports_rejection(self):
        self.hass.async_add_executor_job = AsyncMock(side_effect=lambda work: work())
        self.coordinator.async_request_refresh = AsyncMock()
        self.api.upload_dithered_image_data.side_effect = [True, False]
        data = b"\xff\x00\x01"
        view = panel.PanelImageUploadView()
        for accepted in (True, False):
            file = FileField("image", "landscape.bin", BytesIO(data), "application/octet-stream", {})
            request = Mock(app={panel.KEY_HASS: self.hass}, post=AsyncMock(return_value={
                "framing": "dithered", "image": file,
            }))
            if accepted:
                response = await unwrap(view.post)(view, request, "one")
                self.assertEqual(response.status, 204)
            else:
                with self.assertRaises(panel.web.HTTPBadGateway):
                    await unwrap(view.post)(view, request, "one")
        self.assertEqual(self.api.upload_dithered_image_data.await_count, 2)
        self.api.upload_dithered_image_data.assert_awaited_with(data, "landscape.bin")
        self.coordinator.async_request_refresh.assert_awaited_once_with()
        self.library.async_upload_image.assert_not_called()

    async def test_upload_reports_empty_and_invalid_files_before_contacting_frame(self):
        self.hass.config_entries.async_get_entry.return_value = Mock(options={})
        self.hass.async_add_executor_job = AsyncMock(side_effect=lambda work: work())
        for raw, message in ((b"", "file was empty"), (b"invalid", "7 bytes")):
            with self.subTest(raw=raw):
                file = FileField("image", "picked.jpg", BytesIO(raw), "image/jpeg", {})
                request = Mock(app={panel.KEY_HASS: self.hass}, post=AsyncMock(return_value={
                    "gallery": "default", "image": file,
                }))
                with self.assertRaises(panel.web.HTTPBadRequest) as raised:
                    await unwrap(panel.PanelImageUploadView.post)(panel.PanelImageUploadView(), request, "one")
                self.assertIn(message, raised.exception.text)
        self.library.async_upload_image.assert_not_called()

    async def test_upload_uses_selected_crop_and_returns_preview(self):
        self.hass.config_entries.async_get_entry.return_value = Mock(options={})
        self.hass.async_add_executor_job = AsyncMock(side_effect=lambda work: work())
        path = "/gallerys/travel/test.jpg"
        self.library.async_upload_image = AsyncMock(return_value=path)
        self.library.image.return_value = {"preview": "cached"}
        player = Mock()
        player.get_browse_image_url.return_value = "/api/preview"

        original = Image.new("RGB", (80, 40), "red")
        original.paste("blue", (40, 0, 80, 40))
        image = BytesIO()
        original.save(image, "PNG")
        image.seek(0)
        form = {
            "gallery": "travel", "image": FileField("image", "test.png", image, "image/png", {}),
            "framing": "cover", "crop": "[0.8, 0.5, 2]",
        }
        request = Mock(app={panel.KEY_HASS: self.hass}, post=AsyncMock(return_value=form))
        with patch.object(panel, "_media_player", return_value=player):
            response = await unwrap(panel.PanelImageUploadView.post)(panel.PanelImageUploadView(), request, "one")
        self.assertEqual(json.loads(response.body), {"name": "test.jpg", "path": path, "thumbnail": "/api/preview"})
        with Image.open(BytesIO(self.library.async_upload_image.await_args.args[0])) as jpeg:
            self.assertEqual(jpeg.size, (480, 800))
            self.assertEqual(jpeg.getextrema(), ((0, 0), (0, 0), (254, 254)))
