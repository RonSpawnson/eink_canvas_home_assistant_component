from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, Mock, patch

from custom_components.bloomin8_eink_canvas import update


class FirmwareTests(IsolatedAsyncioTestCase):
    async def test_catalog_filters_hardware_and_sorts_versions_without_waking_frame(self):
        runtime = Mock(frame_id="frame")
        runtime.coordinator.data = {"version": "0.3.1"}
        entity = update.FrameFirmware(Mock(runtime_data=runtime))
        entity.hass = Mock()
        with patch.object(update, "async_get_clientsession") as get_session:
            responses = [MagicMock(), MagicMock()]
            pages = [
                {"items": [{"name": "eink_frame_ota/285/bloomin8_28.5_ota_0.2.4.tar"}], "nextPageToken": "more"},
                {"items": [{"name": name} for name in [
                    "eink_frame_ota/285/bloomin8_285_ota_0.10.0.tar",
                    "eink_frame_ota/285/bloomin8_285_ota_0.3.1.tar",
                    "eink_frame_ota/133/bloomin8_285_ota_9.9.9.tar",
                    "eink_frame_ota/285/bloomin8_285_ota_9.9.9-beta.tar",
                ]]},
            ]
            for response, page in zip(responses, pages, strict=True):
                response.__aenter__.return_value.json = AsyncMock(return_value=page)
                response.__aenter__.return_value.raise_for_status = Mock()
            get_session.return_value.get.side_effect = responses
            await entity.async_update()
        self.assertEqual(entity.installed_version, "0.3.1")
        self.assertEqual(entity.latest_version, "0.10.0")
        self.assertEqual(runtime.api_client.mock_calls, [])
