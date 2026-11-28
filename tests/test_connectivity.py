from datetime import timedelta
from unittest import TestCase
from unittest.mock import Mock, patch

from homeassistant.util import dt as dt_util

from custom_components.bloomin8_eink_canvas import binary_sensor


class ConnectivityTests(TestCase):
    def test_sleep_presence_and_loss(self):
        entry = Mock(options={}, data={"host": "frame.local", "mac_address": "AA:BB:CC:DD:EE:FF"})
        sensor = binary_sensor.FrameConnectivity(entry)
        sensor.hass = Mock()
        sensor.hass.config.components = {"bluetooth"}
        coordinator = sensor.coordinator
        coordinator.data = {"max_idle": 60}
        coordinator.last_contact_success = True
        coordinator.last_successful_update = dt_util.utcnow()
        with patch.object(
            binary_sensor.bluetooth, "async_address_present", return_value=True
        ) as present:
            self.assertTrue(sensor.available)
            self.assertTrue(sensor.is_on)
            coordinator.last_successful_update -= timedelta(minutes=2)
            self.assertFalse(sensor.is_on)
            self.assertTrue(sensor.available)
            present.return_value = False
            self.assertTrue(sensor.available)
            present.assert_not_called()
            entry.data["bluetooth_reached"] = True
            self.assertFalse(sensor.available)
            entry.options = {"bluetooth_presence": "never"}
            self.assertTrue(sensor.available)
            entry.options = {"bluetooth_presence": "always"}
            self.assertFalse(sensor.available)
            entry.options = {}
            coordinator.last_successful_update = dt_util.utcnow()
            self.assertTrue(sensor.available)
            self.assertTrue(sensor.is_on)
            coordinator.last_contact_success = False
            self.assertFalse(sensor.available)
            coordinator.last_contact_success = True
            coordinator.data = {"max_idle": -1}
            coordinator.last_successful_update -= timedelta(minutes=6)
            self.assertFalse(sensor.available)
            present.assert_called_with(sensor.hass, entry.data["mac_address"], connectable=False)
        sensor.hass.config.components.clear()
        self.assertTrue(sensor.available)
