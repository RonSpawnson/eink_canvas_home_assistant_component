[![Open this repository in the Home Assistant Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=balloobbot&repository=eink_canvas_home_assistant_component&category=integration)

# BLOOMIN8 E-Ink Canvas for Home Assistant (community fork)

Control your BLOOMIN8 frame over your local network with this fork of the [official integration](https://github.com/ARPOBOT-BLOOMIN8/eink_canvas_home_assistant_component). Use the included entities and actions to change what's shown on your frame via dashboards and automations. The built-in frame management interface allows uploading photos and creation of local playlists.

This integration uses Bluetooth to discover, set up and wake up your frame. To configure Bluetooth in Home Assistant, you will need a Bluetooth proxy like the [Home Assistant Connect AUX-2](https://www.home-assistant.io/connect/aux-2/) or [make your own](https://esphome.io/projects/?type=bluetooth).

**Known limitation:** playlists created in the app are not accessible via the integration.

<table><tr><td><img src="docs/library-desktop.png" alt="Desktop BLOOMIN8 Library with photos on the left and playlists on the right"></td></tr></table>

## Upstream progress

The goal for this fork is to be temporary. Work is in progress to upstream enhancements from this integration.

See the [firmware requests](docs/firmware-requests.md) for proposed changes to the frame itself.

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
| Setup and options | Choose a nearby frame, configure its Wi-Fi over Bluetooth, and turn off its wake and sleep sounds. During Wi-Fi setup, Home Assistant can install the default ripple when BLOOMIN8 supplies one for the exact screen model. Adjust image orientation, fill, and background color in the integration options. |
| Admin Library | The **BLOOMIN8** sidebar panel appears automatically for administrators. Use it to manage galleries, preview and crop photos, send them to the frame, and drag playlist photos into order. From any photo preview, choose **Add to playlist** to append it to a local playlist. In a playlist preview, **Play from this photo** starts the playlist and advances to the selected photo. **Now showing** updates when the frame reports its final photo. |
| Media browser | Browse frame galleries and local playlists, play an entire playlist or a single photo, and send a still from a Home Assistant camera or image entity. |
| Library cache | Browse saved photos and playlists and see dashboard artwork while the frame sleeps. Confirm **Refresh library** to wake the frame if needed. The sync checks for external changes and reuses previews already saved. |
| Image uploads | Pick Home Assistant media, attach a file, or supply a URL. The Library converts HEIC and Live Photo stills in the browser. Home Assistant uses the resolution reported by the selected frame and fits the JPEG to its upload limit. |
| Device identity | The Bluetooth address identifies the frame across IP changes. Existing device and entity registrations migrate in place. [Related PR #31][pr31] |
| Bluetooth wake and presence | **Wake** keeps an online frame awake or wakes it over Bluetooth and waits for Wi-Fi. The Connectivity sensor can use Bluetooth sightings, including from a proxy added after IP setup. [Related PR #30][pr30] |
| Power saving | Open **Battery optimizations** from the Library menu to shorten the idle timeout or review playlists with frequent photo changes. Green checks mark a short idle timeout, a single photo, or an active playlist with long intervals. A long sync extends the wake time shortly before the idle timer expires. Entities share one set of readings. Home Assistant shows cached readings at startup, checks Wi-Fi in the background, and refreshes after display actions and scheduled image pulls. |
| Frame firmware | Home Assistant checks the BLOOMIN8 release catalog daily without waking the frame. The device page shows the installed and latest listed versions for 7.3-, 10-, 13.3-, and 28.5-inch frames. The screen model selects the correct release track, including the two 13.3-inch generations. Use the BLOOMIN8 app for installation. |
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
  * `bloomin8_eink_canvas.upload_images_multi`: Upload several photos in one request. Home Assistant caches the gallery entries confirmed by the frame and builds thumbnails from the submitted images.
  * `bloomin8_eink_canvas.upload_dithered_image_data`: Show raw image data prepared for the frame. [BLOOMIN8 file format reference](https://bloomin8.readme.io/reference/post_image-dataupload).
  * `bloomin8_eink_canvas.delete_image`: Delete a specific image from a gallery.

## Troubleshooting (When Things Go Wrong)

Choose **Download diagnostics** on the integration entry or frame device page. This can wake the frame. The JSON report includes gallery photo counts, playlist item counts and timing, the active playlist and photo, and available log filenames. Each section identifies live or cached data when the frame is unreachable. To save an original log, open the BLOOMIN8 Library and choose **⋯ → Frame logs… → List log files**, then select a filename. Frame logs can contain network details. Review them before sharing.

**Canvas not responding?**

  * Are HA and the canvas on the same network? No VLAN weirdness?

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

## Attribution

This fork is based on the [official BLOOMIN8 E-Ink Canvas integration for Home Assistant](https://github.com/ARPOBOT-BLOOMIN8/eink_canvas_home_assistant_component), released under the [MIT License](LICENSE).
