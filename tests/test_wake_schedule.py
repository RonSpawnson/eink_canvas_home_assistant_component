from datetime import UTC, datetime
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, Mock, patch

from custom_components.bloomin8_eink_canvas import coordinator as module
from custom_components.bloomin8_eink_canvas.api_client import EinkCanvasApiClient


class WakeScheduleTests(IsolatedAsyncioTestCase):
    async def test_schedule_only_uses_enabled_pull_time(self):
        api = object.__new__(EinkCanvasApiClient)
        api._host = "frame.local"
        api._session = MagicMock()
        reply = Mock(status=200, json=AsyncMock())
        api._session.get.return_value.__aenter__.return_value = reply
        for settings, expected in [
            ({"upstream_on": True, "next_cron_time": 1800000000}, 1800000000),
            ({"upstream_on": False, "next_cron_time": 1800000000}, 0),
            ({"upstream_on": True, "next_cron_time": 0}, 0),
            ({"next_time": 1800000000}, None),
        ]:
            reply.json.return_value = settings
            self.assertEqual(await api.get_next_pull_wake(), expected)
        api._session.get.assert_called_with("http://frame.local/upstream/pull_settings")

    async def test_schedule_replacement_and_sleeping_frame(self):
        coord = object.__new__(module.EinkCanvasDeviceInfoCoordinator)
        coord.hass = Mock()
        coord._api = AsyncMock()
        coord._store = Mock()
        coord._shutdown_requested = False
        coord._next_wake = 0
        coord._cancel_wake = None
        coord._last_successful_update = None
        coord.async_refresh = AsyncMock(side_effect=coord._async_update_data)
        coord.data = {"battery": 28}
        future = int(datetime.now(UTC).timestamp()) + 3600
        coord._api.get_device_info.return_value = coord.data
        coord._api.get_next_pull_wake.return_value = future
        with patch.object(module, "async_track_point_in_utc_time") as timer:
            await coord._async_update_data()
            await coord._async_update_data()
            timer.assert_called_once()
            self.assertEqual(timer.call_args.args[2].timestamp(), future + 5)
            coord._schedule_wake(future + 60)
            timer.return_value.assert_called_once_with()
            coord._api.get_device_info.return_value = None
            await timer.call_args.args[1](datetime.now(UTC))
            coord._api.get_device_info.assert_awaited_with(wake=False)
            self.assertEqual(coord.data, {"battery": 28})
            self.assertFalse(coord.last_contact_success)
            self.assertEqual(timer.call_count, 2)
