# BLOOMIN8 E-Ink Canvas for Home Assistant (community fork)

This is a fork of the [official BLOOMIN8 integration](https://github.com/ARPOBOT-BLOOMIN8/eink_canvas_home_assistant_component). We are updating the integration to follow Home Assistant development best practices and are working to contribute all of these improvements upstream.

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

Home Assistant identifies the frame by its Bluetooth address, so changing its IP address preserves the device and its entities.

The device info panel shows the frame manufacturer, model family, firmware version, board model, and serial number when available. The media player shows the current image filename as its media title. Battery appears under Diagnostics.

The media browser lists frame galleries alongside Home Assistant Media.

## BLOOMIN8 actions

### Settings

  * `bloomin8_eink_canvas.update_settings`: Update device settings (sleep duration, idle time, wake sensitivity).

### Images

  * `bloomin8_eink_canvas.upload_image_url`: Choose **Upload image** to pick an image from Home Assistant media, upload a file, or enter a web URL. Select a destination gallery and whether to show the image immediately.
  * `bloomin8_eink_canvas.upload_image_data`: Upload base64-encoded image bytes, convert to JPEG, optionally process for screen.
  * `bloomin8_eink_canvas.upload_images_multi`: Batch upload multiple images in one request.
  * `bloomin8_eink_canvas.upload_dithered_image_data`: Upload pre-processed dithered raw image data (advanced).
  * `bloomin8_eink_canvas.delete_image`: Delete a specific image from a gallery.

### Galleries

  * `bloomin8_eink_canvas.create_gallery`: Create a new empty gallery.
  * `bloomin8_eink_canvas.delete_gallery`: Delete a gallery and all contained images.
  * `bloomin8_eink_canvas.list_galleries`: List galleries on the device (may return a service response depending on Home Assistant version).

### Playlists

  * `bloomin8_eink_canvas.show_playlist`: Start playlist playback on the device.
  * `bloomin8_eink_canvas.put_playlist`: Create or overwrite a playlist definition.
  * `bloomin8_eink_canvas.delete_playlist`: Delete a playlist.
  * `bloomin8_eink_canvas.list_playlists`: List playlists (may return a service response depending on Home Assistant version).
  * `bloomin8_eink_canvas.get_playlist`: Get one playlist definition (may return a service response depending on Home Assistant version).

## Automation ideas

  * **Morning Routine:** Show an inspiring, AI-generated landscape at 7 AM.
  * **Weather Display:** Show a sunny image when it's nice out, or a rainy one when it's gloomy.
  * **Evening Wind-down:** Switch to calm, minimalist art when your "Goodnight" scene runs.
  * **Smart Sleep:** Automatically adjust sleep duration based on season or schedule.
  * **Storage Monitoring:** Find the Free storage sensor under Diagnostics. It shows the space available for images in MB.

-----

## Power saving

Home Assistant caches the current artwork in memory. Dashboard artwork requests can fetch the image while the frame is awake. If it is asleep, Home Assistant uses a cached copy for the same image when available.

At startup, Home Assistant shows cached readings first, then checks Wi-Fi once in the background without waking the frame. Actions that change the display also refresh device info. If scheduled image pulling is enabled on the frame, Home Assistant reads its next pull time and checks Wi-Fi once, five seconds after that time. This check never wakes the frame over Bluetooth. The connectivity sensor checks cached information locally.

By default, the **Connectivity** sensor starts using Bluetooth presence once Home Assistant discovers the frame over Bluetooth. If you set up the frame by IP first, Home Assistant matches a later Bluetooth discovery to the same entry by its Bluetooth address. Home Assistant remembers the sighting across restarts. A sleeping frame can advertise while its Wi-Fi is off. If you move the frame out of proxy range, open the integration options and set **Use Bluetooth presence for connectivity** to **Never**. Select **Always** to use sightings before the first sighting.

An on-demand refresh wakes a sleeping frame through a Bluetooth proxy when available. **Whistle** sends a keep-alive request to delay inactivity sleep, for example while preparing another upload.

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
  * The **Connectivity** binary sensor turns on after local API contact and off after a failed check or the idle timeout. With Bluetooth tracking, a recent successful Wi-Fi response keeps it available even when no scanner sees the frame. Without a positive idle timeout, that fallback lasts five minutes.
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
