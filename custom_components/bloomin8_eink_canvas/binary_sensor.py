"""Frame connectivity from Bluetooth presence and local API activity."""

from datetime import timedelta

from homeassistant.components import bluetooth
from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import CONF_HOST, EntityCategory
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import CONF_MAC_ADDRESS, DOMAIN


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([FrameConnectivity(entry)])


class FrameConnectivity(CoordinatorEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_has_entity_name = True
    _attr_name = "Connectivity"
    _attr_should_poll = False

    def __init__(self, entry):
        super().__init__(entry.runtime_data.coordinator)
        self._entry = entry
        host = entry.data[CONF_HOST]
        self._attr_unique_id = f"eink_display_{host}_connectivity"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, host)})

    async def async_added_to_hass(self):
        await super().async_added_to_hass()

        # Both the HTTP idle deadline and cached Bluetooth presence can expire quietly.
        @callback
        def update_status(now):
            self.async_write_ha_state()

        self.async_on_remove(
            async_track_time_interval(self.hass, update_status, timedelta(seconds=10))
        )

    @property
    def available(self) -> bool:
        address = self._entry.data.get(CONF_MAC_ADDRESS)
        if address and "bluetooth" in self.hass.config.components:
            return bluetooth.async_address_present(self.hass, address, connectable=False)
        return self.coordinator.data is not None or self._entry.runtime_data.device_info is not None

    @property
    def is_on(self) -> bool | None:
        if self.coordinator.data is None or not self.coordinator.last_update_success:
            return False
        last_ok = self.coordinator.last_successful_update
        if last_ok is None:
            return None
        try:
            idle = int(self.coordinator.data.get("max_idle") or 0)
        except (TypeError, ValueError):
            idle = 0
        return idle <= 0 or (dt_util.utcnow() - last_ok).total_seconds() <= idle + 5
