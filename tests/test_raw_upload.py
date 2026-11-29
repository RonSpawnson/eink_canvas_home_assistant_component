"""Regression tests for the raw dithered image upload action."""

import asyncio
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import aiohttp
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from custom_components import bloomin8_eink_canvas as integration
from custom_components.bloomin8_eink_canvas import api_client


class RawUploadTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.session = MagicMock()
        with patch.object(api_client, "async_get_clientsession", return_value=self.session):
            self.client = api_client.EinkCanvasApiClient(Mock(), "frame.local")
        self.wake = self.enterContext(
            patch.object(self.client, "async_ensure_awake", return_value=True)
        )
        self.response = Mock(status=200)
        self.session.post.return_value.__aenter__.return_value = self.response

    async def test_failed_wake_skips_upload(self):
        self.wake.return_value = False
        with self.assertRaisesRegex(HomeAssistantError, "asleep or unreachable"):
            await self.client.upload_dithered_image_data(b"raw", "photo.bin")
        self.session.post.assert_not_called()

    async def test_wake_connection_error_skips_upload(self):
        self.wake.side_effect = OSError("private details")
        with self.assertRaisesRegex(HomeAssistantError, "Could not wake"):
            await self.client.upload_dithered_image_data(b"raw", "photo.bin")
        self.session.post.assert_not_called()

    async def test_http_rejection(self):
        self.response.status = 503
        with self.assertRaisesRegex(HomeAssistantError, "HTTP 503"):
            await self.client.upload_dithered_image_data(b"raw", "photo.bin")
        self.session.post.assert_called_once()

    async def test_timeout_is_not_retried(self):
        self.session.post.return_value.__aenter__.side_effect = TimeoutError()
        with self.assertRaisesRegex(HomeAssistantError, "outcome is unknown"):
            await self.client.upload_dithered_image_data(b"raw", "photo.bin")
        self.session.post.assert_called_once()

    async def test_connection_error_is_not_retried(self):
        self.session.post.return_value.__aenter__.side_effect = aiohttp.ClientConnectionError()
        with self.assertRaisesRegex(HomeAssistantError, "connection error"):
            await self.client.upload_dithered_image_data(b"raw", "photo.bin")
        self.session.post.assert_called_once()

    async def test_http_success(self):
        self.assertTrue(await self.client.upload_dithered_image_data(b"raw", "photo.bin"))
        self.wake.assert_awaited_once_with()
        self.session.post.assert_called_once()
        request = self.session.post.call_args
        self.assertEqual(request.args[0], "http://frame.local/image/dataUpload")
        self.assertEqual(request.kwargs["params"], {"filename": "photo.bin"})
        self.assertTrue(request.kwargs["data"].is_multipart)

    def make_action(self, *clients):
        hass = Mock()
        entries = [Mock(entry_id=str(i), title=f"Frame {i}") for i in range(len(clients))]
        hass.config_entries.async_get_entry.side_effect = lambda entry_id: entries[int(entry_id)]
        runtimes = [
            Mock(api_client=client, coordinator=Mock(async_request_refresh=AsyncMock()))
            for client in clients
        ]
        hass.config_entries.async_entries.return_value = entries
        hass.data = {integration.DOMAIN: dict(zip((e.entry_id for e in entries), runtimes))}
        integration._register_services(hass)
        action = next(
            call for call in hass.services.async_register.call_args_list
            if call.args[1] == "upload_dithered_image_data"
        )
        return action.args[2], runtimes, hass

    @staticmethod
    def call(data="cmF3"):
        return Mock(data={"dithered_image_data": data, "filename": "photo.bin"})

    async def test_invalid_base64(self):
        client = AsyncMock()
        handler, _, _ = self.make_action(client)
        for data in ("!!!", "a", "", "   "):
            with self.subTest(data=data):
                with self.assertRaises(ServiceValidationError):
                    await handler(self.call(data))
        client.upload_dithered_image_data.assert_not_awaited()

    async def test_all_targets_attempted_and_failure_reported(self):
        first, second = AsyncMock(), AsyncMock()
        first.upload_dithered_image_data.side_effect = HomeAssistantError("The frame is asleep.")
        second.upload_dithered_image_data.return_value = True
        handler, runtimes, _ = self.make_action(first, second)
        with self.assertRaisesRegex(HomeAssistantError, "1 of 2 frames: Frame 0: The frame is asleep"):
            await handler(self.call())
        for client in (first, second):
            client.upload_dithered_image_data.assert_awaited_once_with(b"raw", "photo.bin")
        runtimes[0].coordinator.async_request_refresh.assert_not_awaited()
        runtimes[1].coordinator.async_request_refresh.assert_awaited_once_with()

    async def test_false_upload_result(self):
        client = AsyncMock()
        client.upload_dithered_image_data.return_value = False
        handler, runtimes, _ = self.make_action(client)
        with self.assertRaisesRegex(HomeAssistantError, "1 of 1 frames"):
            await handler(self.call())
        runtimes[0].coordinator.async_request_refresh.assert_not_awaited()

    async def test_success_with_whitespace_and_best_effort_refresh(self):
        client = AsyncMock()
        client.upload_dithered_image_data.return_value = True
        handler, runtimes, _ = self.make_action(client)
        runtimes[0].coordinator.async_request_refresh.side_effect = TimeoutError()
        await handler(self.call("cm F3\n"))
        client.upload_dithered_image_data.assert_awaited_once_with(b"raw", "photo.bin")
        runtimes[0].coordinator.async_request_refresh.assert_awaited_once_with()

    async def test_cancellation_propagates(self):
        self.session.post.return_value.__aenter__.side_effect = asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            await self.client.upload_dithered_image_data(b"raw", "photo.bin")
        self.session.post.assert_called_once()

    async def test_explicit_targets(self):
        for target_key, registry_module, target in (
            ("entity_id", integration.er, SimpleNamespace(config_entry_id="1")),
            ("device_id", integration.dr, SimpleNamespace(config_entries={"1"})),
        ):
            with self.subTest(target_key=target_key):
                first, second = AsyncMock(), AsyncMock()
                second.upload_dithered_image_data.return_value = True
                handler, runtimes, hass = self.make_action(first, second)
                registry = Mock()
                registry.async_get.return_value = target
                call = self.call()
                call.data[target_key] = ["target"]
                with patch.object(registry_module, "async_get", return_value=registry):
                    await handler(call)
                first.upload_dithered_image_data.assert_not_awaited()
                second.upload_dithered_image_data.assert_awaited_once_with(b"raw", "photo.bin")
                runtimes[0].coordinator.async_request_refresh.assert_not_awaited()
                runtimes[1].coordinator.async_request_refresh.assert_awaited_once_with()
                hass.config_entries.async_get_entry.assert_called_once_with("1")
