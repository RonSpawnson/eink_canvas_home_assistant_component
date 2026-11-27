# BLOOMIN8 E-Ink Canvas for Home Assistant

[](https://github.com/custom-components/hacs) [](https://github.com/4seacz/bloomin8_eink_canvas_home_assistant/releases) [](https://www.google.com/search?q=LICENSE)


## Getting Started

### 1. Connect the frame to Wi-Fi

Use the BLOOMIN8 mobile app to connect the frame to your Wi-Fi network.

### 2. Install the integration from the Marketplace

[![Open this repository in the Home Assistant Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=balloobbot&repository=eink_canvas_home_assistant_component&category=integration)

1. Select the button above and confirm that you want to add this custom repository.
2. Install **BLOOMIN8 E-Ink Canvas** from the Marketplace.
3. Restart Home Assistant.

For manual installation, copy the `custom_components/bloomin8_eink_canvas` folder from this repository into your Home Assistant `custom_components` directory and restart Home Assistant.

### 3. Add the frame to Home Assistant

1. Go to **Settings → Devices & services**.
2. Select **Add integration** and search for **BLOOMIN8**.
3. Choose a discovered frame or enter its IP address. Setup allows up to 10 seconds for a discovered frame’s local API to respond after wake.

-----

The device info panel shows the frame manufacturer, model family, firmware version, board model, and serial number when available. The media player shows the current image filename as its media title. Battery appears under Diagnostics.

## What You Can Do With It

### 🛠️ Available Services

All integration services are available under the domain `bloomin8_eink_canvas`:

#### System Control

  * `bloomin8_eink_canvas.show_next`: Display the next image in the current gallery or playlist.
  * `bloomin8_eink_canvas.sleep`: Put the device into sleep mode.
  * `bloomin8_eink_canvas.reboot`: Restart the device.
  * `bloomin8_eink_canvas.clear_screen`: Clear the display screen.
  * `bloomin8_eink_canvas.whistle`: Send a keep-alive request to delay inactivity sleep.
  * `bloomin8_eink_canvas.refresh_device_info`: Manually refresh and update device information.
  * `bloomin8_eink_canvas.update_settings`: Update device settings (sleep duration, idle time, wake sensitivity).

#### Image (Upload / Delete)

  * `bloomin8_eink_canvas.upload_image_url`: Download an image from a URL, convert to JPEG, optionally process for screen, upload, optionally show immediately.
  * `bloomin8_eink_canvas.upload_image_data`: Upload base64-encoded image bytes, convert to JPEG, optionally process for screen.
  * `bloomin8_eink_canvas.upload_images_multi`: Batch upload multiple images in one request.
  * `bloomin8_eink_canvas.upload_dithered_image_data`: Upload pre-processed dithered raw image data (advanced).
  * `bloomin8_eink_canvas.delete_image`: Delete a specific image from a gallery.

#### Gallery

  * `bloomin8_eink_canvas.create_gallery`: Create a new empty gallery.
  * `bloomin8_eink_canvas.delete_gallery`: Delete a gallery and all contained images.
  * `bloomin8_eink_canvas.list_galleries`: List galleries on the device (may return a service response depending on Home Assistant version).

#### Playlist

  * `bloomin8_eink_canvas.show_playlist`: Start playlist playback on the device.
  * `bloomin8_eink_canvas.put_playlist`: Create or overwrite a playlist definition.
  * `bloomin8_eink_canvas.delete_playlist`: Delete a playlist.
  * `bloomin8_eink_canvas.list_playlists`: List playlists (may return a service response depending on Home Assistant version).
  * `bloomin8_eink_canvas.get_playlist`: Get one playlist definition (may return a service response depending on Home Assistant version).

#### Home Assistant standard services (optional)

These are Home Assistant core services (not `bloomin8_eink_canvas.*`), but they work well with this integration:

  * `media_player.media_next_track`: Advance a playlist or gallery slideshow. The Next control is hidden in single-image mode.
  * `media_player.play_media`: Send an image to the Canvas via the media player entity.
  * `button.press`: Press button entities exposed by the integration (e.g., Sleep, Refresh Info, Wake Bluetooth).

**Media Browser:** Open a frame gallery directly from the top level, or choose Home Assistant Media to browse other image sources.


**Display a new family photo every morning:**

```yaml
service: media_player.play_media
target:
  entity_id: media_player.living_room_portal
data:
  media_content_type: "image/jpeg"
  media_content_id: "/media/local/photos/family_photo_of_the_day.jpg"
```

**Put the frame to sleep when you go to bed:**

```yaml
service: button.press
target:
  entity_id: button.living_room_portal_sleep
```

Here are some ideas our team cooked up:

  * **Morning Routine:** Show an inspiring, AI-generated landscape at 7 AM.
  * **Weather Display:** Show a sunny image when it's nice out, or a rainy one when it's gloomy.
  * **Evening Wind-down:** Switch to calm, minimalist art when your "Goodnight" scene runs.
  * **Smart Sleep:** Automatically adjust sleep duration based on season or schedule.
  * **Storage Monitoring:** Find the Free storage sensor under Configuration. It shows the space available for images in MB.
  * **Auto-refresh:** If you enable polling, Home Assistant can periodically refresh device info to keep status current.

-----

## Power saving / Polling

**Polling can keep a device awake — this integration therefore implements polling in a deliberately "safe" way.**

Important: **"Max Idle Time" / `max_idle` is a device setting** (Canvas firmware), not just an internal Home Assistant option.
You can change it in Home Assistant via:

  * the **"Max Idle Time" select entity** (device configuration), or
  * the **`bloomin8_eink_canvas.update_settings`** service (field `max_idle`).

By default, `enable_polling` is **disabled** so the Canvas can sleep (Deep Sleep) and save power/battery.

Practical tip: If you configure **Max Idle Time** to a very low value (e.g. 10–30s), expect more frequent wake-ups. Each wake adds time before the next action.

If you want state updates without preventing sleep:

  * Use the **Refresh Info** button or call `bloomin8_eink_canvas.refresh_device_info` (recommended for low power).
  * Or enable `enable_polling` in the integration configuration: the integration will poll using an interval **larger than the device's Max Idle Time** (derived from `max_idle`) so it should **not** keep the Canvas awake.

-----

## Troubleshooting (When Things Go Wrong)

**Canvas not responding?**

  * Is the IP address correct? Did it change?
  * Are HA and the canvas on the same network? No VLAN weirdness?
  * **Pro tip:** Try waking it up with the mobile app's Bluetooth function first. This solves 90% of issues.

**Image upload failed?**

  * Is the file path in Home Assistant correct?
  * It's an e-ink display, so high-contrast images look best.

**Status not updating?**
  * Make sure your device is awake.
  * Try pressing the **Refresh Info** button or calling the `bloomin8_eink_canvas.refresh_device_info` service.
  * The **Connectivity** binary sensor turns on after local API contact and off after a failed check or the idle timeout. With Bluetooth tracking, it becomes unavailable when Home Assistant loses the frame’s advertisement.
  * Restart the integration (or HA itself).

**Still stuck? Enable debug logs.** Add this to your `configuration.yaml`:

```yaml
logger:
  default: warning
  logs:
    custom_components.bloomin8_eink_canvas: debug
```



-----

## Community Projects

Stuff people have built around this integration. Made something? Open a PR and add it.

  * **[bloomin8-canvas-card](https://github.com/teras/bloomin8-canvas-card)** by [@teras](https://github.com/teras) — Lovelace card to change a panel's image from the dashboard: drag-and-drop, crop-to-content, and live saturation/gamma/contrast preview for the e-ink palette. Client-side, HACS-installable.
  * **[bloomin8_bt_wake](https://github.com/mistrsoft/bloomin8_bt_wake)** by [@mistrsoft](https://github.com/mistrsoft) — Wake the display over Bluetooth.
  * **[bloomin8_pull](https://github.com/fwmone/bloomin8_pull)** by [@fwmone](https://github.com/fwmone) — Implements the [Schedule Pull API](docs/Schedule_Pull_API.md) for scheduled image pulling from an upstream server.

Third-party projects, separately maintained, not officially supported.

-----

**Find Us:** [Official Website](https://bloomin8.com) | [API Docs](https://bloomin8.readme.io) | [Business Contact](mailto:hello@bloomin8.com)



© 2026 BLOOMIN8. All rights reserved.
