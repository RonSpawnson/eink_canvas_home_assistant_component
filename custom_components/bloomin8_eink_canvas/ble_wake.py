"""Wake a frame through a connectable Home Assistant Bluetooth proxy."""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from ipaddress import IPv4Address

from bleak.backends.client import BaseBleakClient
from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant

from .const import (
    BLE_CHAR_UUID,
    BLE_WAKE_PAYLOAD_OFF,
    BLE_WAKE_PAYLOAD_ON,
    BLE_WAKE_PULSE_GAP_SECONDS,
)

_LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class BleWakeResult:
    attempted: bool
    ok: bool
    error: str | None = None
    ip_address: str | None = None


async def _read_ip(client: BaseBleakClient) -> str:
    notify = client.services.get_characteristic("0000fff1-0000-1000-8000-00805f9b34fb")
    command = client.services.get_characteristic("0000fff2-0000-1000-8000-00805f9b34fb")
    if notify is None or command is None:
        raise ValueError("Device information characteristics unavailable")

    address = asyncio.get_running_loop().create_future()
    buffer = bytearray()

    def receive(chunk: bytearray) -> None:
        buffer.extend(chunk)
        while b"\r\n" in buffer and not address.done():
            line, _, rest = buffer.partition(b"\r\n")
            buffer[:] = rest
            try:
                message = json.loads(line)
                if message["msg"] != "greet":
                    continue
                ip = IPv4Address(message["data"]["sip"])
            except (KeyError, ValueError, TypeError):
                continue
            if not ip.is_unspecified:
                address.set_result(str(ip))
        if len(buffer) > 8192:
            buffer.clear()

    await client.start_notify(notify, receive)
    # The frame can answer before Wi-Fi has an address. Ask again on the same connection.
    while not address.done():
        await client.write_gatt_char(command, b'{"cmd":"getInfo"}\r\n', response=False)
        await asyncio.wait({address}, timeout=1)
    return address.result()


async def async_ble_wake(
    hass: HomeAssistant, mac_address: str, *, read_ip: bool = False
) -> BleWakeResult:
    if not mac_address or "bluetooth" not in hass.config.components:
        return BleWakeResult(False, False, "Bluetooth address or integration unavailable")

    paths = bluetooth.async_scanner_devices_by_address(hass, mac_address, connectable=True)
    last_error = None
    for path in sorted(paths, key=lambda path: path.advertisement.rssi, reverse=True):
        if not isinstance(path.scanner, bluetooth.BaseHaRemoteScanner):
            continue
        connector = path.scanner.connector
        if connector is None or not connector.can_connect():
            continue
        client = None
        connected = False
        try:
            client = connector.client(path.ble_device, timeout=6)
            await asyncio.wait_for(client.connect(pair=False), timeout=6)
            connected = True
            char = client.services.get_characteristic(BLE_CHAR_UUID)
            if char is None:
                raise ValueError("Wake characteristic unavailable")
            await client.write_gatt_char(char, BLE_WAKE_PAYLOAD_ON, response=False)
            try:
                await asyncio.sleep(BLE_WAKE_PULSE_GAP_SECONDS)
            finally:
                await client.write_gatt_char(char, BLE_WAKE_PAYLOAD_OFF, response=False)
            ip = await _read_ip(client) if read_ip else None
            return BleWakeResult(True, True, ip_address=ip)
        except Exception as err:
            last_error = f"{path.scanner.name}: {type(err).__name__}: {err}"
            if connected:
                # A write may already have reached the frame.
                return BleWakeResult(True, False, last_error)
        finally:
            try:
                if client is not None and client.is_connected:
                    await asyncio.wait_for(client.disconnect(), timeout=5)
            except Exception as err:
                _LOGGER.debug(
                    "Disconnect from %s via %s failed: %s", mac_address, path.scanner.name, err
                )

    if last_error is not None:
        return BleWakeResult(True, False, last_error)
    return BleWakeResult(False, False, "No available Bluetooth proxy has discovered the frame")
