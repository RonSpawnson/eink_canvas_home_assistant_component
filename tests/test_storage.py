from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock

from custom_components.bloomin8_eink_canvas.sensor import EinkStorageSensor


class StorageTests(IsolatedAsyncioTestCase):
    async def test_home_assistant_accepts_storage_sensor(self):
        sensor = EinkStorageSensor(Mock(), Mock(data={}), Mock(), "frame.local", "Canvas")
        sensor.entity_id = "sensor.canvas_storage"
        sensor.platform = Mock(platform_name="bloomin8_eink_canvas")
        await sensor.async_internal_added_to_hass()
