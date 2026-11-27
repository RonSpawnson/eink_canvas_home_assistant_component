"""Frame setup, wake behavior, and upgrade tests."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from homeassistant.components.bluetooth.match import BluetoothMatcherIndex
from homeassistant.config_entries import ConfigEntry

from custom_components import bloomin8_eink_canvas as integration
from custom_components.bloomin8_eink_canvas import config_flow as flow


MAC = "AA:BB:CC:DD:EE:FF"
HOST = "192.0.2.1"
INFO = {"type": "warptrek", "name": "Kitchen", "bt_mac": "aabbccddeeff", "sn": "123"}


class FrameSetupTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.flow = flow.EinkDisplayConfigFlow()
        self.flow.hass = Mock()
        self.flow.handler = integration.DOMAIN
        self.flow.context = {}
        self.flow.flow_id = "test"
        self.flow.async_set_unique_id = AsyncMock(return_value=None)
        self.flow._abort_if_unique_id_configured = Mock()
        self.flow.hass.config_entries.async_entry_for_domain_unique_id.return_value = None
        self.read = AsyncMock(return_value=INFO)
        self.enterContext(
            patch.object(flow, "EinkCanvasApiClient", return_value=Mock(get_device_info=self.read))
        )
        self.hosts = self.enterContext(
            patch.object(flow, "_async_mdns_http_candidates", return_value=[HOST])
        )
        self.wake = self.enterContext(patch.object(flow, "async_ble_wake"))

    def test_proxy_service_data_discovery(self):
        manifest = json.loads(Path(integration.__file__).with_name("manifest.json").read_text())
        index = BluetoothMatcherIndex()
        for matcher in manifest["bluetooth"]:
            index.add(matcher)
        index.build()

        advertisement = SimpleNamespace(
            name="Living Room",
            connectable=True,
            service_uuids=[],
            service_data={"0000180a-0000-1000-8000-00805f9b34fb": b""},
            manufacturer_data={319: bytes.fromhex("0049d083addd4241545430323830")},
        )
        self.assertTrue(index.match(advertisement))
        self.assertTrue(flow._is_probably_bloomin8(advertisement))

    async def test_manual_retry_and_save(self):
        self.read.side_effect = [None, INFO]
        result = await self.flow.async_step_manual({"host": HOST})
        self.assertEqual(result["errors"], {"base": "cannot_connect"})
        (field,) = result["data_schema"].schema
        self.assertEqual(field.description["suggested_value"], HOST)
        result = await self.flow.async_step_manual({"host": HOST})
        self.assertEqual(result["data"], {"host": HOST, "name": "Kitchen", "mac_address": MAC})
        self.flow.async_set_unique_id.assert_awaited_once_with(MAC, raise_on_progress=False)
        self.wake.assert_not_awaited()

    async def test_bluetooth_wakes_before_single_search(self):
        advertisement = SimpleNamespace(
            address=MAC,
            name="Kitchen",
            service_uuids=[],
            manufacturer_data={319: bytes(6) + b"BATT0280"},
        )
        result = await self.flow.async_step_bluetooth(advertisement)
        self.assertEqual(result["step_id"], "bluetooth_confirm")
        self.read.assert_not_awaited()

        async def browse(hass):
            self.wake.assert_awaited_once_with(hass, MAC)
            return [HOST]

        self.hosts.side_effect = browse
        result = await self.flow.async_step_bluetooth_confirm({})
        self.wake.assert_awaited_once_with(self.flow.hass, MAC)
        self.assertEqual(result["data"]["host"], HOST)
        self.hosts.assert_awaited_once()

    async def test_discovery_timeout_keeps_verified_frames(self):
        self.flow._ble_address = MAC
        self.hosts.return_value = [HOST, "192.0.2.2"]

        async def read(hass, host):
            if host == HOST:
                return flow._DiscoveredCandidate(HOST, "Kitchen", "123", MAC)
            await asyncio.Future()

        with (
            patch.object(flow, "_read_frame", side_effect=read),
            patch.object(flow, "DISCOVERY_TIMEOUT", 0.02),
        ):
            result = await self.flow.async_step_bluetooth_confirm({})
        self.assertEqual(result["title"], "Kitchen")
        self.hosts.assert_awaited_once()

    async def test_add_integration_without_bluetooth_still_finds_frame(self):
        self.flow.hass.config.components = set()
        self.flow._async_current_ids = Mock(return_value=set())
        result = await self.flow.async_step_user()
        self.assertEqual(result["step_id"], "user")
        result = await self.flow.async_step_user({"discovered_device": MAC})
        self.assertEqual(result["data"]["host"], HOST)
        self.hosts.assert_awaited_once()
        self.wake.assert_not_awaited()

    async def test_manual_fallback_rejects_other_frame(self):
        self.flow._ble_address = "11:22:33:44:55:66"
        self.hosts.return_value = []
        result = await self.flow.async_step_bluetooth_confirm({})
        self.assertEqual(result["step_id"], "manual")
        result = await self.flow.async_step_manual({"host": HOST})
        self.assertEqual(result["errors"], {"base": "wrong_device"})

    async def test_options_defaults_and_save(self):
        options = self.flow.async_get_options_flow(Mock())
        options.handler = options.flow_id = "entry"
        options.hass = self.flow.hass
        options.hass.config_entries.async_get_known_entry.return_value.options = {}
        result = await options.async_step_init()
        defaults = result["data_schema"]({})
        self.assertEqual(
            defaults, {"orientation": "portrait", "fill_mode": "auto", "contain_color": "white"}
        )
        selected = {**defaults, "fill_mode": "cover"}
        self.assertEqual((await options.async_step_init(selected))["data"], selected)

    async def test_malformed_device_address(self):
        self.read.return_value = INFO | {"bt_mac": "xxaabbccddeeff"}
        result = await self.flow.async_step_manual({"host": HOST})
        self.assertEqual(result["errors"], {"base": "cannot_connect"})

    async def test_migrate_preferences_and_remove_name_entity(self):
        entry = Mock(
            spec=ConfigEntry,
            entry_id="frame",
            version=1,
            minor_version=1,
            options={},
            data={
                "host": HOST,
                "orientation": "landscape",
                "fill_mode": "cover",
                "contain_color": "black",
                "ble_auto_wake": False,
                "name": "Old name",
            },
        )
        registry = Mock()
        text = SimpleNamespace(domain="text", platform=integration.DOMAIN, entity_id="text.kitchen")
        with (
            patch.object(
                integration, "Store", return_value=Mock(async_load=AsyncMock(return_value=INFO))
            ),
            patch.object(integration.er, "async_get", return_value=registry),
            patch.object(integration.er, "async_entries_for_config_entry", return_value=[text]),
        ):
            self.assertTrue(await integration.async_migrate_entry(self.flow.hass, entry))
        self.flow.hass.config_entries.async_update_entry.assert_called_once_with(
            entry,
            data={"host": HOST, "name": "Kitchen", "mac_address": MAC},
            options={"orientation": "landscape", "fill_mode": "cover", "contain_color": "black"},
            title="Kitchen",
            minor_version=3,
            unique_id=MAC,
        )
        registry.async_remove.assert_called_once_with("text.kitchen")

    async def test_proxy_wake_skips_local_adapter(self):
        from custom_components.bloomin8_eink_canvas import ble_wake

        hass = self.flow.hass
        hass.config.components = {"bluetooth"}
        local = Mock(advertisement=Mock(rssi=-20))
        proxy = Mock(
            advertisement=Mock(rssi=-65), scanner=Mock(spec=flow.bluetooth.BaseHaRemoteScanner)
        )
        connector = Mock()
        proxy.scanner.connector = connector
        client = connector.client.return_value
        client.connect = AsyncMock()
        client.write_gatt_char = AsyncMock()
        client.disconnect = AsyncMock()
        with patch.object(
            flow.bluetooth, "async_scanner_devices_by_address", return_value=[local, proxy]
        ):
            result = await ble_wake.async_ble_wake(hass, MAC)
        self.assertTrue(result.ok)
        local.scanner.connector.client.assert_not_called()
        self.assertEqual(
            [call.args[1] for call in client.write_gatt_char.await_args_list], [b"\x01", b"\x00"]
        )
        client.disconnect.assert_awaited_once()
        with patch.object(flow.bluetooth, "async_scanner_devices_by_address", return_value=[local]):
            self.assertFalse((await ble_wake.async_ble_wake(hass, MAC)).attempted)

    async def test_existing_entry_learns_mac_on_first_update(self):
        hass = self.flow.hass
        hass.data = {}
        entry = SimpleNamespace(entry_id="id", data={"host": HOST}, title="Kitchen")
        coordinator = Mock(data=None, async_load_cached_data=AsyncMock(), async_refresh=AsyncMock())
        hass.config_entries.async_forward_entry_setups = AsyncMock()
        with (
            patch.object(integration, "EinkCanvasApiClient"),
            patch.object(integration, "EinkCanvasDeviceInfoCoordinator", return_value=coordinator),
            patch.object(integration.dr, "async_get"),
            patch.object(integration, "async_dispatcher_send"),
        ):
            await integration.async_setup_entry(hass, entry)
            hass.config_entries.async_update_entry.assert_not_called()
            coordinator.data = INFO
            (listener,) = coordinator.async_add_listener.call_args.args
            listener()
        hass.config_entries.async_update_entry.assert_called_once_with(
            entry, unique_id=MAC, data={"host": HOST, "mac_address": MAC}
        )
        hass.config_entries.async_schedule_reload.assert_called_once_with("id")

    async def test_user_combines_bluetooth_and_zeroconf(self):
        other = "11:22:33:44:55:66"
        self.flow.hass.config.components = {"bluetooth"}
        self.flow._async_current_ids = Mock(return_value=set())

        def advertisement(mac):
            return SimpleNamespace(
                address=mac, name="BLOOMIN8", manufacturer_data={}, service_uuids=[]
            )

        with patch.object(
            flow.bluetooth,
            "async_discovered_service_info",
            return_value=[advertisement(MAC), advertisement(other)],
        ):
            result = await self.flow.async_step_user()
        (field,) = result["data_schema"].schema.values()
        self.assertEqual({opt["value"] for opt in field.config["options"]}, {MAC, other, "manual"})
        self.assertEqual(len(field.config["options"]), 3)
        self.wake.assert_not_awaited()
        self.assertEqual(
            (await self.flow.async_step_user({"discovered_device": "manual"}))["step_id"], "manual"
        )
        self.assertEqual(
            (await self.flow.async_step_user({"discovered_device": MAC}))["data"]["host"], HOST
        )
        self.wake.assert_not_awaited()
        self.read.return_value = INFO | {"bt_mac": other}
        result = await self.flow.async_step_user({"discovered_device": other})
        self.assertEqual(result["data"]["mac_address"], other)
        self.wake.assert_awaited_once_with(self.flow.hass, other)

    async def test_user_goes_to_manual_when_no_new_frames(self):
        self.flow.hass.config.components = set()
        self.flow._async_current_ids = Mock(return_value={MAC})
        result = await self.flow.async_step_user()
        self.assertEqual(result["step_id"], "manual")
        self.assertFalse(result["errors"])
        self.wake.assert_not_awaited()
