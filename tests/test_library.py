import asyncio
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, call, patch

from PIL import Image

from homeassistant.exceptions import HomeAssistantError

from custom_components.bloomin8_eink_canvas import library


class FrameLibraryTests(IsolatedAsyncioTestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.hass = Mock(
            async_add_executor_job=AsyncMock(side_effect=lambda function, *args: function(*args))
        )
        self.hass.config.path.side_effect = lambda *parts: str(directory.joinpath(*parts))
        self.api = AsyncMock()
        self.store = self.enterContext(patch.object(library, "Store")).return_value
        self.store.async_save = AsyncMock()
        self.store.async_load = AsyncMock()
        self.on_change = Mock()
        self.cache = library.FrameLibrary(self.hass, self.api, "frame", on_change=self.on_change)

    async def test_long_sync_sends_keepalive_and_stops_when_cancelled(self):
        with patch("custom_components.bloomin8_eink_canvas.api_client._SYNC_KEEPALIVE_SECONDS", 0.01):
            pinged = asyncio.Event()
            blocked = asyncio.Event()
            def keep_alive():
                if self.api.whistle.await_count == 3:
                    pinged.set()
                return True

            self.api.whistle.side_effect = keep_alive

            async def read_galleries(*, wake):
                await blocked.wait()
                return []

            self.api.get_galleries.side_effect = read_galleries
            sync = asyncio.create_task(self.cache.async_refresh(wake=False))
            try:
                await asyncio.wait_for(pinged.wait(), 1)
            finally:
                sync.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await sync
            count = self.api.whistle.await_count
            await asyncio.sleep(0.03)
            self.assertEqual(self.api.whistle.await_count, count)
            self.api.async_ensure_awake.assert_not_awaited()

    async def test_refresh_finishes_after_multiple_keepalives(self):
        ready = asyncio.Event()

        def keep_alive():
            if self.api.whistle.await_count >= 3:
                ready.set()
            return True

        async def read_galleries(*, wake):
            await ready.wait()
            return []

        self.api.get_galleries.side_effect = read_galleries
        self.api.whistle.side_effect = keep_alive
        with patch("custom_components.bloomin8_eink_canvas.api_client._SYNC_KEEPALIVE_SECONDS", 0.01):
            self.assertEqual(await asyncio.wait_for(self.cache.async_refresh(), 1), 0)
            count = self.api.whistle.await_count
            await asyncio.sleep(0.03)
            self.assertEqual(self.api.whistle.await_count, count)

    async def test_refresh_follows_all_pages_and_reuses_previews_after_restart(self):
        image = BytesIO()
        Image.new("RGB", (620, 800)).save(image, format="PNG")
        self.api.get_image_bytes.return_value = image.getvalue()
        self.api.get_galleries.return_value = [{"name": "default"}]
        pages = [
            {"data": [{"name": "new.jpg", "size": 500, "time": 2}],
             "more": True, "cursor_next": "new.jpg"},
            {"data": [{"name": "old.jpg", "size": 400, "time": 1}], "more": False},
        ]
        self.api.get_gallery_images.side_effect = pages
        self.assertEqual(await self.cache.async_refresh(), 0)
        self.api.async_ensure_awake.assert_awaited_once()
        self.api.get_gallery_images.assert_has_awaits([
            call("default", 0, 100, full=True, cursor=None, wake=False),
            call("default", 1, 100, full=True, cursor="new.jpg", wake=False),
        ])
        self.api.get_image_bytes.assert_has_awaits([
            call("/gallerys/default/new.jpg", wake=False, check_reachable=False),
            call("/gallerys/default/old.jpg", wake=False, check_reachable=False),
        ])
        self.assertEqual(list(self.cache.galleries["default"]), ["new.jpg", "old.jpg"])

        self.store.async_load.return_value = deepcopy(self.store.async_save.await_args.args[0])
        restored = library.FrameLibrary(self.hass, self.api, "frame")
        await restored.async_load()
        preview = await restored.async_get_preview("/gallerys/default/new.jpg")
        with Image.open(BytesIO(preview)) as jpeg:
            self.assertEqual(jpeg.format, "JPEG")
            self.assertEqual(max(jpeg.size), 480)

        self.api.get_image_bytes.reset_mock()
        self.api.get_gallery_images.side_effect = pages
        self.assertEqual(await restored.async_refresh(), 0)
        self.api.get_image_bytes.assert_not_awaited()

        self.api.get_gallery_images.side_effect = [
            page | {"data": [{"name": row["name"]} for row in page["data"]]} for page in pages
        ]
        self.assertEqual(await restored.async_refresh(), 0)
        self.api.get_image_bytes.assert_not_awaited()

    async def test_gallery_display_name_keeps_paths_and_survives_restart(self):
        path = "/gallerys/default/photo.jpg"
        self.cache.galleries = {"default": {"photo.jpg": {"preview": "cached"}}, "Travel": {}}
        self.assertEqual(self.cache.gallery_title("default"), "Default gallery")
        self.assertTrue(await self.cache.async_rename_gallery("default", "Favorites"))
        self.assertEqual(self.cache.image(path), {"preview": "cached"})
        with self.assertRaisesRegex(HomeAssistantError, "already uses that name"):
            await self.cache.async_rename_gallery("Travel", "favorites")

        self.store.async_load.return_value = deepcopy(self.store.async_save.await_args.args[0])
        restored = library.FrameLibrary(self.hass, self.api, "frame")
        await restored.async_load()
        self.assertEqual(restored.gallery_title("default"), "Favorites")
        self.assertEqual(restored.gallery_title("Travel"), "Travel")
        self.assertEqual(restored.image(path), {"preview": "cached"})
        self.assertEqual(self.api.mock_calls, [])

    async def test_incomplete_refresh_preserves_cached_gallery(self):
        self.cache.galleries = {"default": {"saved.jpg": {}}}
        self.api.get_galleries.return_value = [{"name": "default"}]
        self.api.get_gallery_images.return_value = {
            "data": [{"name": "another.jpg"}], "more": True, "cursor_next": "another.jpg"
        }
        with self.assertRaisesRegex(HomeAssistantError, "finish listing"):
            await self.cache.async_refresh()
        self.assertEqual(self.cache.galleries, {"default": {"saved.jpg": {}}})
        self.store.async_save.assert_not_awaited()

    async def test_index_is_available_before_previews_download(self):
        image = BytesIO()
        Image.new("RGB", (620, 800)).save(image, format="PNG")
        self.api.get_image_bytes.return_value = image.getvalue()
        self.api.get_galleries.return_value = [{"name": "default"}]
        self.api.get_gallery_images.return_value = {
            "data": [{"name": "photo.jpg", "size": 500, "time": 1}], "more": False,
        }
        path = "/gallerys/default/photo.jpg"

        await self.cache.async_refresh(cache_previews=False, wake=False)
        self.assertTrue(self.cache.synced)
        self.assertIsNone(await self.cache.async_get_preview(path))
        self.api.get_image_bytes.assert_not_awaited()
        self.store.async_save.assert_awaited_once()

        await self.cache.async_cache_missing_previews()
        self.assertIsNotNone(await self.cache.async_get_preview(path))
        self.assertEqual(self.on_change.call_count, 2)
        self.api.async_ensure_awake.assert_not_awaited()
        self.api.get_galleries.assert_awaited_once()

    async def test_refresh_preview_repairs_one_cached_photo(self):
        path = "/gallerys/default/photo.jpg"
        self.cache.galleries = {"default": {"photo.jpg": {}, "other.jpg": {}}}
        self.assertFalse(await self.cache.async_refresh_preview("/gallerys/default/deleted.jpg"))
        self.api.async_ensure_awake.assert_not_awaited()

        image = BytesIO()
        Image.new("RGB", (620, 800)).save(image, format="PNG")
        self.api.get_image_bytes.return_value = image.getvalue()
        self.assertTrue(await self.cache.async_refresh_preview(path))
        self.api.get_image_bytes.assert_awaited_once_with(path, wake=False, check_reachable=False)
        self.api.get_galleries.assert_not_awaited()
        self.assertEqual(self.cache.galleries["default"]["other.jpg"], {})
        self.store.async_save.assert_awaited_once()
        with Image.open(BytesIO(await self.cache.async_get_preview(path))) as preview:
            self.assertEqual(max(preview.size), 480)
        self.assertTrue(await self.cache.async_refresh_preview(path))
        self.api.get_image_bytes.assert_awaited_once_with(path, wake=False, check_reachable=False)

    async def test_automatic_library_reads_leave_sleeping_frame_asleep(self):
        path = "/gallerys/default/photo.jpg"
        self.cache.galleries = {"default": {"photo.jpg": {}}}
        self.api.async_is_reachable.return_value = False
        with self.assertRaisesRegex(HomeAssistantError, "asleep or unreachable"):
            await self.cache.async_refresh(cache_previews=False, wake=False)
        await self.cache.async_cache_missing_previews()
        self.assertFalse(await self.cache.async_refresh_preview(path, wake=False))
        self.api.async_ensure_awake.assert_not_awaited()
        self.api.get_galleries.assert_not_awaited()
        self.api.get_image_bytes.assert_not_awaited()

    async def test_batch_delete_removes_only_files_the_frame_deleted(self):
        self.cache.galleries = {"default": {"a.jpg": {}, "b.jpg": {}}}
        self.api.delete_image.side_effect = [True, False]
        paths = ["/gallerys/default/a.jpg", "/gallerys/default/b.jpg"]
        result = await self.cache.async_delete_images(paths)
        self.assertEqual(result, {"deleted": paths[:1], "failed": paths[1:]})
        self.api.async_ensure_awake.assert_awaited_once()
        self.assertEqual(self.cache.galleries, {"default": {"b.jpg": {}}})
        self.store.async_save.assert_awaited_once()
