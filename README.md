[![Open this repository in the Home Assistant Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=balloobbot&repository=eink_canvas_home_assistant_component&category=integration)

# BLOOMIN8 E-Ink Canvas for Home Assistant (community fork)

Control your BLOOMIN8 frame over your local network with this fork of the [official integration](https://github.com/ARPOBOT-BLOOMIN8/eink_canvas_home_assistant_component). Use the included entities and actions to change what's shown on your frame via dashboards and automations. The built-in frame management interface allows uploading photos and creation of local playlists.

This integration uses Bluetooth to discover, set up and wake up your frame. To configure Bluetooth in Home Assistant, you will need a Bluetooth proxy like the [Home Assistant Connect AUX-2](https://www.home-assistant.io/connect/aux-2/) or [make your own](https://esphome.io/projects/?type=bluetooth).

**Known limitation:** playlists created in the app are not accessible via the integration.

<table><tr><td><img src="docs/library-desktop.png" alt="Desktop BLOOMIN8 Library with photos on the left and playlists on the right"></td></tr></table>

## Upstream progress

The goal for this fork is to be temporary. Work is in progress to upstream enhancements from this integration.

### Pull requests from this fork

| Area | Change proposed for the official integration |
| --- | --- |
| Marketplace installation | Add a My Home Assistant button for the official repository. [#36][pr36] |
| Setup and reconfiguration | Keep submitted values after a connection failure. [#35][pr35] |
| Bluetooth discovery | Recognize frames whose proxy reports Device Information in Bluetooth service data. [#37][pr37] |
| Bluetooth wake during setup | Retry the Wi-Fi connection while the frame wakes. A separate fix validates the manually entered Bluetooth address in the official setup form. [Wake retry #39][pr39] · [Address validation #38][pr38] |
| Multi-frame controls | Send button presses, settings changes, and media commands to the selected frame. [#40][pr40] |
| Entity categories | Put Sleep, Whistle, and Clear Screen under Configuration. Put Battery, Storage, and Current Image under Diagnostics. [#41][pr41] |

### Further changes in the fork

| Area | What changes for users |
| --- | --- |
| Setup and options | Choose a nearby frame, configure its Wi-Fi over Bluetooth, and turn off its wake and sleep sounds. During Wi-Fi setup, Home Assistant can download the default ripple effect for the screen model. Adjust image orientation, fill, and background color in the integration options. |
| Admin Library | The **BLOOMIN8** sidebar panel appears automatically for administrators. Use it to manage galleries, preview and crop photos, send them to the frame, and drag playlist photos into order. |
| Media browser | Browse frame galleries and local playlists, play an entire playlist or a single photo, and send a still from a Home Assistant camera or image entity. |
| Library cache | Browse saved photos and playlists and see dashboard artwork while the frame sleeps. **Refresh library** syncs external changes and reuses previews already saved. |
| Image uploads | Pick Home Assistant media, attach a file, or supply a URL. The Library converts HEIC and Live Photo stills in the browser. Home Assistant fits the JPEG to the frame’s upload limit and supports the 28.5-inch screen at 2160 × 3060. |
| Device identity | The Bluetooth address identifies the frame across IP changes. Existing device and entity registrations migrate in place. [Related PR #31][pr31] |
| Bluetooth wake and presence | **Wake** keeps an online frame awake or wakes it over Bluetooth and waits for Wi-Fi. The Connectivity sensor can use Bluetooth sightings, including from a proxy added after IP setup. [Related PR #30][pr30] |
| Power saving | Entities share one set of readings. Home Assistant shows cached readings at startup, checks Wi-Fi in the background, and refreshes after display actions and scheduled image pulls. |
| Device information | Find firmware and hardware details on the device page, free storage in MB under Diagnostics, and the current image in the media player’s title. |
| Automation controls | Use the frame’s buttons for device commands, select entities for sleep and wake settings, and the media player’s **Next** action during local playlist or gallery playback. See the [changelog](CHANGELOG.md) for replacements for removed actions and sensors. |

The fork also includes the light and dark integration icons contributed by Frenck in [upstream PR #28][pr28].

[pr28]: https://github.com/ARPOBOT-BLOOMIN8/eink_canvas_home_assistant_component/pull/28
[pr30]: https://github.com/ARPOBOT-BLOOMIN8/eink_canvas_home_assistant_component/pull/30
[pr31]: https://github.com/ARPOBOT-BLOOMIN8/eink_canvas_home_assistant_component/pull/31
[pr35]: https://github.com/ARPOBOT-BLOOMIN8/eink_canvas_home_assistant_component/pull/35
[pr36]: https://github.com/ARPOBOT-BLOOMIN8/eink_canvas_home_assistant_component/pull/36
[pr37]: https://github.com/ARPOBOT-BLOOMIN8/eink_canvas_home_assistant_component/pull/37
[pr38]: https://github.com/ARPOBOT-BLOOMIN8/eink_canvas_home_assistant_component/pull/38
[pr39]: https://github.com/ARPOBOT-BLOOMIN8/eink_canvas_home_assistant_component/pull/39
[pr40]: https://github.com/ARPOBOT-BLOOMIN8/eink_canvas_home_assistant_component/pull/40
[pr41]: https://github.com/ARPOBOT-BLOOMIN8/eink_canvas_home_assistant_component/pull/41

## Image actions

Playing a photo from Home Assistant Media uploads it and requests display in the same operation. Home Assistant reduces JPEG quality when needed to fit the frame’s 4 MiB upload limit while preserving the crop and dimensions.

  * `bloomin8_eink_canvas.upload_image_url`: Choose **Upload image** to pick an image from Home Assistant media, upload a file, or enter a web URL. Select a destination gallery and whether to show the image immediately.
  * `bloomin8_eink_canvas.upload_image_data`: Upload base64-encoded image bytes, convert to JPEG, optionally process for screen.
  * `bloomin8_eink_canvas.upload_images_multi`: Batch upload multiple images in one request.
  * `bloomin8_eink_canvas.upload_dithered_image_data`: Upload pre-processed dithered raw image data (advanced).
  * `bloomin8_eink_canvas.delete_image`: Delete a specific image from a gallery.

## Power saving

The first time you open the Library or the frame’s media browser, Home Assistant wakes the frame if needed and syncs the library. The media browser downloads previews in the background. Later visits use the saved library. Green badges mark the last photo and active playlist reported by the frame. **Refresh library** and **Retry preview** can wake the frame. The panel downloads its interface assets from jsDelivr. Photo storage and frame control stay on your local network.

At startup, Home Assistant shows cached readings first, then checks Wi-Fi once in the background without waking the frame. Actions that change the display also refresh device info. If scheduled image pulling is enabled on the frame, Home Assistant reads its next pull time and checks Wi-Fi once, five seconds after that time. This check never wakes the frame over Bluetooth. The connectivity sensor checks cached information locally.

By default, the **Connectivity** sensor starts using Bluetooth presence once Home Assistant discovers the frame over Bluetooth. If you set up the frame by IP first, Home Assistant matches a later Bluetooth discovery to the same entry by its Bluetooth address. Home Assistant remembers the sighting across restarts. A sleeping frame can advertise while its Wi-Fi is off. If you move the frame out of proxy range, open the integration options and set **Use Bluetooth presence for connectivity** to **Never**. Select **Always** to use sightings before the first sighting.

Press **Wake** to reset the frame’s inactivity timer over Wi-Fi. If the frame is unreachable, Home Assistant uses a Bluetooth proxy to wake it and read its current IP address. Home Assistant updates the config entry if the address changed and waits for Wi-Fi. Automations can call `button.press` on the Wake button before contacting the frame.

-----

## Troubleshooting (When Things Go Wrong)

**Canvas not responding?**

  * Is the IP address correct? Did it change?
  * Are HA and the canvas on the same network? No VLAN weirdness?
  * Try **Wake** on the frame’s device page.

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
