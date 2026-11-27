"""Config flow for BLOOMIN8 E-Ink Canvas integration."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any
import voluptuous as vol

from homeassistant.components import bluetooth
from homeassistant import config_entries
from homeassistant.config_entries import ConfigFlowResult
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector

from .api_client import EinkCanvasApiClient
from .ble_wake import async_ble_wake
from .const import (
    DOMAIN,
    CONF_NAME,
    CONF_MAC_ADDRESS,
    DEFAULT_NAME,
    normalize_bt_mac,
    CONF_ORIENTATION,
    CONF_FILL_MODE,
    CONF_CONTAIN_COLOR,
    ORIENTATION_PORTRAIT,
    ORIENTATION_LANDSCAPE,
    FILL_MODE_CONTAIN,
    FILL_MODE_COVER,
    FILL_MODE_AUTO,
    DEFAULT_ORIENTATION,
    DEFAULT_FILL_MODE,
    DEFAULT_CONTAIN_COLOR,
    CONTAIN_COLORS,
    ERROR_CANNOT_CONNECT,
    BLE_MANUFACTURER_ID,
    BLE_SERVICE_UUIDS,
)

_LOGGER = logging.getLogger(__name__)


CONF_DISCOVERED_DEVICE = "discovered_device"
DISCOVERY_TIMEOUT = 10


_EXPECTED_MS_CODE = "ARPO"
_EXPECTED_TYPE = "warptrek"


@dataclass(slots=True)
class _DiscoveredCandidate:
    host: str
    name: str | None
    sn: str
    bt_mac_norm: str


async def _async_mdns_http_candidates(
    hass: HomeAssistant,
    *,
    browse_timeout: float = 5.0,
    max_instances: int = 40,
    max_resolve: int = 25,
) -> list[str]:
    """Browse _http._tcp.local. via Zeroconf and return candidate IPv4 addresses.

    We keep this conservative:
    - _http._tcp is very generic, so we cap instance count and resolution.
    - Return unique IPv4 strings (e.g. "192.168.1.10").
    """

    try:
        from homeassistant.components import zeroconf as ha_zeroconf
        from zeroconf import ServiceStateChange
        from zeroconf.asyncio import AsyncServiceBrowser, AsyncServiceInfo
    except Exception as err:  # pragma: no cover
        _LOGGER.debug("Zeroconf libraries not available (%s: %s)", type(err).__name__, err)
        return []

    # Home Assistant 2025.12+: use the shared async instance.
    # Older versions had a different wrapper shape.
    try:
        zc = await ha_zeroconf.async_get_async_instance(hass)
    except AttributeError:
        # Fallback for older Home Assistant builds.
        zc = await ha_zeroconf.async_get_instance(hass)
    except Exception as err:
        _LOGGER.debug("Failed to get Zeroconf instance (%s: %s)", type(err).__name__, err)
        return []

    # zeroconf asyncio helpers typically want an *AsyncZeroconf* instance.
    # Depending on HA version, we may have:
    # - HaAsyncZeroconf (wrapper) with .zeroconf (AsyncZeroconf)
    # - HaAsyncZeroconf (wrapper) with .aiozc (AsyncZeroconf)
    # - AsyncZeroconf itself
    async_zeroconf = getattr(zc, "zeroconf", None) or getattr(zc, "aiozc", None) or zc

    service_type = "_http._tcp.local."
    seen_names: list[str] = []

    # NOTE: Newer zeroconf versions call handlers with keyword arguments
    # (e.g. zeroconf=..., service_type=..., name=..., state_change=...).
    # Older versions pass positional args.
    def _on_state_change(
        zeroconf=None,  # noqa: ANN001 - external callback signature
        service_type=None,  # noqa: ANN001 - external callback signature
        name: str | None = None,
        state_change: ServiceStateChange | None = None,
        **_kwargs: Any,
    ) -> None:
        if state_change is not ServiceStateChange.Added:
            return
        if name and name not in seen_names:
            seen_names.append(name)

    browser = AsyncServiceBrowser(async_zeroconf, service_type, handlers=[_on_state_change])
    try:
        await asyncio.sleep(max(0.5, float(browse_timeout)))
    finally:
        try:
            await browser.async_cancel()
        except Exception:
            pass

    names = seen_names[: max(0, int(max_instances))]
    ips: set[str] = set()

    # Resolve a capped number of instances to avoid overloading the network.
    async def resolve(name: str) -> None:
        try:
            info = AsyncServiceInfo(service_type, name)
            ok = await info.async_request(async_zeroconf, timeout=2000)
            if not ok:
                return
            for addr in info.parsed_addresses():
                # Keep IPv4 only for now.
                if ":" in addr:
                    continue
                ips.add(addr)
        except Exception:
            return

    await asyncio.gather(*(resolve(name) for name in names[:max_resolve]))
    return sorted(ips)


def _is_probably_bloomin8(service_info: bluetooth.BluetoothServiceInfoBleak) -> bool:
    """Best-effort check if a discovered BLE device looks like a Bloomin8 Canvas."""
    # Prefer stable identifiers from the advertisement payload.
    manufacturer_data = getattr(service_info, "manufacturer_data", None) or {}
    payload = manufacturer_data.get(BLE_MANUFACTURER_ID, b"")
    if payload[6:10] == b"BATT":
        return True

    uuids = {u.lower() for u in (service_info.service_uuids or [])}
    if any(candidate.lower() in uuids for candidate in BLE_SERVICE_UUIDS):
        return True

    # Very conservative fallback: some devices may not advertise service UUIDs
    # reliably, but typically include a brand prefix in the name.
    name = (service_info.name or "").strip().lower()
    return name.startswith("bloomin8")


async def _async_ble_wake_and_wait(hass: HomeAssistant, mac_address: str) -> None:
    """Try to wake the device via BLE, then wait for Wi-Fi/HTTP to come up.

    Best-effort: failures are logged and the config flow continues.
    """
    mac_address = (mac_address or "").strip()
    if not mac_address:
        return

    result = await async_ble_wake(hass, mac_address)
    if result.attempted:
        # Give the device time to bring up Wi‑Fi/HTTP after the BLE wake pulse.
        _LOGGER.debug("ConfigFlow BLE wake attempted; waiting ~10s for Wi-Fi/HTTP")
        await asyncio.sleep(10)
        _LOGGER.debug("ConfigFlow BLE wake wait finished")


async def _read_frame(hass: HomeAssistant, host: str) -> _DiscoveredCandidate | None:
    info = await EinkCanvasApiClient(hass, host).get_device_info(
        wake=True, timeout=3, log_errors=False
    )
    if not isinstance(info, dict) or (
        info.get("ms_code") != _EXPECTED_MS_CODE and info.get("type") != _EXPECTED_TYPE
    ):
        return None
    mac = normalize_bt_mac(info.get("bt_mac"))
    sn = info.get("sn")
    if not mac or not isinstance(sn, str) or not sn.strip():
        return None
    return _DiscoveredCandidate(host, info.get("name"), sn.strip(), mac)


class EinkDisplayConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Connect a frame using its local device information."""

    VERSION = 1
    MINOR_VERSION = 3

    def __init__(self) -> None:
        self._ble_address: str | None = None
        self._discovered: dict[str, _DiscoveredCandidate] = {}
        self._bluetooth_addresses: set[str] = set()

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        return ImageOptionsFlow()

    async def async_step_bluetooth(
        self, discovery_info: bluetooth.BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        if not _is_probably_bloomin8(discovery_info):
            return self.async_abort(reason="not_supported")
        self._ble_address = normalize_bt_mac(discovery_info.address)
        if not self._ble_address:
            return self.async_abort(reason="not_supported")
        await self.async_set_unique_id(self._ble_address)
        self._abort_if_unique_id_configured()
        self.context["title_placeholders"] = {
            "name": discovery_info.name or DEFAULT_NAME,
            "address": self._ble_address,
        }
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(step_id="bluetooth_confirm", data_schema=vol.Schema({}))
        return await self._wake_and_discover()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            selected = user_input[CONF_DISCOVERED_DEVICE]
            if selected == "manual":
                return await self.async_step_manual()
            if selected in self._discovered:
                return await self._finish(self._discovered[selected])
            if selected in self._bluetooth_addresses:
                self._ble_address = selected
                return await self._wake_and_discover()

        self._discovered = await self._discover_frames()
        # Home Assistant scans continuously, including while Zeroconf is browsing.
        labels: dict[str, str] = {}
        if "bluetooth" in self.hass.config.components:
            for info in bluetooth.async_discovered_service_info(self.hass, connectable=True):
                mac = normalize_bt_mac(info.address)
                if mac and _is_probably_bloomin8(info):
                    labels[mac] = f"{info.name or DEFAULT_NAME} ({mac})"

        self._bluetooth_addresses = set(labels)
        for mac, frame in self._discovered.items():
            labels[mac] = f"{frame.name or DEFAULT_NAME} ({frame.host})"

        configured = self._async_current_ids()
        options = [
            selector.SelectOptionDict(value=mac, label=label)
            for mac, label in sorted(labels.items(), key=lambda item: item[1])
            if mac not in configured
            and (mac not in self._discovered or self._discovered[mac].sn not in configured)
        ]
        if not options:
            return await self.async_step_manual()
        options.append(selector.SelectOptionDict(value="manual", label="manual"))
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_DISCOVERED_DEVICE): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=options,
                            translation_key=CONF_DISCOVERED_DEVICE,
                            mode=selector.SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
        )

    async def _discover_frames(self) -> dict[str, _DiscoveredCandidate]:
        frames: dict[str, _DiscoveredCandidate] = {}
        sem = asyncio.Semaphore(5)

        async def probe(host: str) -> None:
            async with sem:
                frame = await _read_frame(self.hass, host)
                if frame and (not self._ble_address or frame.bt_mac_norm == self._ble_address):
                    frames[frame.bt_mac_norm] = frame

        try:
            async with asyncio.timeout(DISCOVERY_TIMEOUT):
                hosts = await _async_mdns_http_candidates(self.hass)
                await asyncio.gather(*(probe(host) for host in hosts))
        except TimeoutError:
            _LOGGER.debug("Frame discovery reached its %s-second deadline", DISCOVERY_TIMEOUT)
        except OSError as err:
            _LOGGER.debug("Zeroconf discovery unavailable: %s", err)
        return frames

    async def _wake_and_discover(self) -> ConfigFlowResult:
        assert self._ble_address is not None
        await async_ble_wake(self.hass, self._ble_address)
        frames = await self._discover_frames()
        if frames:
            return await self._finish(frames[self._ble_address])
        return self.async_show_form(
            step_id="manual",
            data_schema=vol.Schema({vol.Required(CONF_HOST): str}),
            errors={"base": "discovery_failed"},
        )

    async def _finish(
        self, frame: _DiscoveredCandidate, entry: config_entries.ConfigEntry | None = None
    ) -> ConfigFlowResult:
        title = frame.name or DEFAULT_NAME
        data = {CONF_HOST: frame.host, CONF_NAME: title, CONF_MAC_ADDRESS: frame.bt_mac_norm}
        existing = await self.async_set_unique_id(frame.bt_mac_norm, raise_on_progress=False)
        if existing and existing is not entry:
            return self.async_abort(reason="already_configured")
        legacy = self.hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, frame.sn)
        if legacy is not None and legacy is not entry:
            if not legacy.data.get(CONF_MAC_ADDRESS):
                self.hass.config_entries.async_update_entry(
                    legacy,
                    unique_id=frame.bt_mac_norm,
                    data={**legacy.data, CONF_MAC_ADDRESS: frame.bt_mac_norm},
                )
                self.hass.config_entries.async_schedule_reload(legacy.entry_id)
            return self.async_abort(reason="already_configured")
        if entry is not None:
            if entry.unique_id and entry.unique_id not in (frame.bt_mac_norm, frame.sn):
                return self.async_abort(reason="wrong_device")
            return self.async_update_reload_and_abort(
                entry, unique_id=frame.bt_mac_norm, title=title, data_updates=data
            )
        return self.async_create_entry(title=title, data=data)

    async def async_step_manual(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._host_form("manual", user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._host_form("reconfigure", user_input, self._get_reconfigure_entry())

    async def _host_form(
        self,
        step: str,
        user_input: dict[str, Any] | None,
        entry: config_entries.ConfigEntry | None = None,
    ) -> ConfigFlowResult:
        errors = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            frame = await _read_frame(self.hass, host)
            wake_address = self._ble_address or (
                entry.data.get(CONF_MAC_ADDRESS) if entry else None
            )
            if frame is None and wake_address:
                await _async_ble_wake_and_wait(self.hass, wake_address)
                frame = await _read_frame(self.hass, host)
            if frame is None:
                errors["base"] = ERROR_CANNOT_CONNECT
            elif self._ble_address and self._ble_address != frame.bt_mac_norm:
                errors["base"] = "wrong_device"
            else:
                return await self._finish(frame, entry)
        schema = vol.Schema({vol.Required(CONF_HOST): str})
        return self.async_show_form(
            step_id=step,
            data_schema=self.add_suggested_values_to_schema(
                schema, user_input if user_input is not None else entry.data if entry else None
            ),
            errors=errors,
        )


class ImageOptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        options = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_ORIENTATION, default=options.get(CONF_ORIENTATION, DEFAULT_ORIENTATION)
                    ): vol.In([ORIENTATION_PORTRAIT, ORIENTATION_LANDSCAPE]),
                    vol.Required(
                        CONF_FILL_MODE, default=options.get(CONF_FILL_MODE, DEFAULT_FILL_MODE)
                    ): vol.In([FILL_MODE_AUTO, FILL_MODE_CONTAIN, FILL_MODE_COVER]),
                    vol.Required(
                        CONF_CONTAIN_COLOR,
                        default=options.get(CONF_CONTAIN_COLOR, DEFAULT_CONTAIN_COLOR),
                    ): vol.In(list(CONTAIN_COLORS)),
                }
            ),
        )
