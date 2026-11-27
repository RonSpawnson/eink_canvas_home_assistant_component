from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock

from custom_components import bloomin8_eink_canvas as integration
from custom_components.bloomin8_eink_canvas import button, select
from custom_components.bloomin8_eink_canvas.const import SERVICE_NAMES
from custom_components.bloomin8_eink_canvas.media_player import EinkDisplayMediaPlayer


class FrameControlTests(IsolatedAsyncioTestCase):
    async def test_buttons_and_next_use_entity_client(self):
        for host in ("first", "second"):
            hass = Mock()
            api = AsyncMock()
            api.get_device_info.return_value = {"name": host}
            coordinator = Mock(async_request_refresh=AsyncMock())
            entry = SimpleNamespace(
                entry_id=host,
                data={"host": host},
                runtime_data=SimpleNamespace(api_client=api, coordinator=coordinator),
            )
            add = Mock()
            await button.async_setup_entry(hass, entry, add)
            buttons = {entity.name: entity for entity in add.call_args.args[0]}
            for name, method in (
                ("Sleep", "sleep"),
                ("Reboot", "reboot"),
                ("Whistle", "whistle"),
                ("Clear Screen", "clear_screen"),
            ):
                await buttons[name].async_press()
                getattr(api, method).assert_awaited_once_with()
            await buttons["Refresh Info"].async_press()
            api.get_device_info.assert_awaited_once_with(wake=True)
            coordinator.async_set_updated_data.assert_called_once_with({"name": host})
            player = EinkDisplayMediaPlayer(coordinator, hass, entry, host, host)
            self.assertTrue(player.has_entity_name)
            self.assertIsNone(player.name)
            await player.async_media_next_track()
            api.show_next.assert_awaited_once_with()
            hass.services.async_call.assert_not_called()

    async def test_dashboard_artwork_leaves_sleeping_frame_asleep(self):
        api = AsyncMock()
        entry = Mock()
        entry.runtime_data.api_client = api
        player = EinkDisplayMediaPlayer(Mock(), Mock(), entry, "host", "Frame")
        path = "/gallerys/default/photo.jpg"
        player._apply_device_info({"image": path}, notify=False)

        api.get_image_bytes.return_value = None
        self.assertIsNone(await player.async_get_media_image())
        api.get_image_bytes.assert_awaited_once_with(path, wake=False)

        api.get_image_bytes.return_value = b"photo"
        artwork = await player.async_get_media_image()
        self.assertEqual(artwork, (b"photo", "image/jpeg"))
        api.get_image_bytes.reset_mock()
        self.assertEqual(await player.async_get_media_image(), artwork)
        api.get_image_bytes.assert_not_awaited()

        player._media_image_cache_fetched_at -= 61
        api.get_image_bytes.return_value = None
        self.assertEqual(await player.async_get_media_image(), artwork)
        api.get_image_bytes.assert_awaited_once_with(path, wake=False)

    async def test_selects_include_their_entity_target(self):
        hass = Mock()
        hass.services.async_call = AsyncMock()
        entry = Mock(data={"host": "first"})
        add = Mock()
        await select.async_setup_entry(hass, entry, add)
        for entity in add.call_args.args[0]:
            entity.entity_id = f"select.{entity.unique_id}"
            await entity.async_select_option(entity.options[-1])
            args = hass.services.async_call.await_args.args
            self.assertEqual(args[1], "update_settings")
            self.assertEqual(args[2]["entity_id"], entity.entity_id)

    def test_registered_actions_match_cleanup(self):
        hass = Mock()
        integration._register_services(hass)
        registered = {call.args[1] for call in hass.services.async_register.call_args_list}
        self.assertEqual(registered, set(SERVICE_NAMES))
        self.assertTrue(
            registered.isdisjoint(
                {
                    "show_next",
                    "sleep",
                    "reboot",
                    "clear_screen",
                    "whistle",
                    "refresh_device_info",
                }
            )
        )
