from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock

from homeassistant.exceptions import HomeAssistantError

from custom_components.bloomin8_eink_canvas import diagnostics


class DiagnosticsTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.entry = Mock(entry_id="one")
        self.api = AsyncMock()
        self.library = Mock(synced=True, galleries={"old": {}}, async_gallery_counts=AsyncMock(return_value={"Trips": 3}))
        self.info = {"image": "/gallerys/Trips/a.jpg", "playlist": "Trips", "play_type": 2, "sta_ssid": "private network"}
        self.coord = Mock(data=self.info, async_refresh_frame=AsyncMock(return_value=self.info), async_refresh_playlists=AsyncMock())
        self.coord.cached_playlists.return_value = [{"name": "Trips"}, {"name": "Morning"}]
        self.coord.cached_playlist.side_effect = {
            "Trips": {"type": "duration", "list": [{"duration": 3600}, {"duration": 7200}]},
            "Morning": {"type": "time", "list": [{"time": "08:30:00"}], "time_offset": 3600},
        }.get
        self.api.async_log_files.return_value = ["2026-11-29.log"]
        self.hass = Mock(data={diagnostics.DOMAIN: {"one": Mock(coordinator=self.coord, library=self.library, api_client=self.api)}})

    async def test_live_device_diagnostics(self):
        report = await diagnostics.async_get_device_diagnostics(self.hass, self.entry, Mock())
        self.coord.async_refresh_frame.assert_awaited_once_with(refresh_playlists=False)
        self.assertEqual(report["device_info_source"], "live")
        self.assertEqual(report["galleries"]["photo_count"], 3)
        self.assertEqual(report["playlists"]["count"], 2)
        duration, scheduled = report["playlists"]["items"]
        self.assertEqual((duration["item_count"], duration["item_durations_seconds"], duration["average_duration_seconds"]), (2, [3600, 7200], 5400))
        self.assertEqual(scheduled["times"], ["08:30:00"])
        self.assertEqual(report["playback"]["active_playlist"], "Trips")
        self.assertEqual(report["playback"]["active_photo"], self.info["image"])
        self.assertEqual(report["log_files"], ["2026-11-29.log"])
        self.assertNotIn("private network", str(report))

    async def test_partial_and_unreachable_frame_use_labeled_cache(self):
        self.library.async_gallery_counts.side_effect = HomeAssistantError()
        self.coord.async_refresh_playlists.side_effect = HomeAssistantError()
        self.api.async_log_files.side_effect = TimeoutError()
        report = await diagnostics.async_get_config_entry_diagnostics(self.hass, self.entry)
        self.assertEqual(report["device_info_source"], "live")
        self.assertEqual(report["playlists"]["source"], "cached")
        self.assertEqual(report["galleries"]["source"], "cached")
        self.assertIsNone(report["log_files"])

        self.coord.async_refresh_frame.return_value = None
        self.coord.data["play_type"] = 0
        report = await diagnostics.async_get_config_entry_diagnostics(self.hass, self.entry)
        self.assertEqual(report["device_info_source"], "cached")
        self.assertIsNone(report["playback"]["active_playlist"])
        self.library.async_gallery_counts.assert_awaited_once()
        self.coord.async_refresh_playlists.assert_awaited_once()
        self.api.async_log_files.assert_awaited_once()
