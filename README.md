# BLOOMIN8 E-Ink Canvas for Home Assistant (community fork)

This is a fork of the [official BLOOMIN8 integration](https://github.com/ARPOBOT-BLOOMIN8/eink_canvas_home_assistant_component). We are updating the integration to follow Home Assistant development best practices and are working to contribute all of these improvements upstream.

[See upstream progress](#upstream-progress) for the proposed changes and pull requests.

## Getting Started

For the best experience, configure a Bluetooth proxy in Home Assistant within range of the frame. When the frame is asleep, Home Assistant wakes it over Bluetooth, then connects over Wi-Fi to upload the image. If the frame is already awake, Home Assistant can upload over Wi-Fi alone.

To add a proxy, buy an official [Home Assistant Connect AUX-2](https://www.home-assistant.io/connect/aux-2/) or [build your own with ESPHome](https://esphome.io/projects/?type=bluetooth).

### 1. Connect the frame to Wi-Fi

If a Bluetooth proxy can connect to the frame, Home Assistant tries its saved Wi-Fi network during setup. If the frame reports an empty network name in its Bluetooth connecting status, setup asks for Wi-Fi credentials immediately. If a configured frame stays unreachable, choose **Retry the connection** or **Configure Wi-Fi**. During Wi-Fi setup, choose a network found by the frame or enter its name manually. You can also set the device name. For setup by IP address alone, connect the frame to Wi-Fi with the BLOOMIN8 mobile app first.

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

If the frame's buzzer is on, setup asks whether to turn off its wake and sleep sounds.

When Home Assistant configures Wi-Fi for a new frame, it can install and select the default ripple effect from BLOOMIN8. It requests the preset for the frame's screen model. Setup can finish if the catalog or preset is unavailable.

-----

## Upstream progress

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

These changes are available in this fork. We plan to propose changes that affect existing automations separately so the fixes above can land independently.

| Area | What changes for users |
| --- | --- |
| Setup and options | Pick a nearby frame from a Bluetooth scan. Home Assistant can read its IP over Bluetooth, or you can enter the IP manually. Setup reads the frame’s name and Bluetooth address. Image orientation, fill, and background color are integration options. |
| Device identity | The Bluetooth address identifies the frame across IP changes. Existing device and entity registrations migrate in place. A separate community proposal uses the config entry ID. [Related PR #31][pr31] |
| Bluetooth wake and presence | A Home Assistant proxy can wake a sleeping frame automatically. The Connectivity sensor uses Wi-Fi contact and can use Bluetooth sightings, including from a proxy added after IP setup. Another contributor has proposed a proxy wake fix upstream. [Related PR #30][pr30] |
| Data handling and battery life | Entities share one device snapshot. Startup shows cached readings, then checks Wi-Fi in the background. Home Assistant refreshes after display actions and checks once after a scheduled image pull. Opening a dashboard leaves a sleeping frame asleep. |
| Device information and diagnostics | The device page shows firmware and hardware details. Free storage is a numeric measurement in MB. The media player shows the current image as its title. These changes affect templates that read the old sensors or custom attributes. |
| Controls and actions | Use Wake (Bluetooth) to wake a frame for local network access. Refresh Info can also wake it when collecting new device information. The media player offers Next during a playlist or gallery slideshow. |
| Media browser | Open frame galleries directly from the browser root. The built-in gallery appears as **Default gallery**. |
| Image uploads | Choose an image from Home Assistant media or attach a file in the upload action. Automations can still supply a URL. |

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

## BLOOMIN8 actions

A gallery stores image files. A playlist lists which images to show, in what order, and when to change them. The galleries and playlists you create with these actions are stored on the frame.

The official BLOOMIN8 mobile app manages its galleries and playlists in the cloud. Home Assistant can browse image files the app has already stored on the frame. The frame’s local API lists only playlists stored on the frame.

Open **Playlists** in the frame’s media browser to play a local playlist or an image from it. To use **Next** in Home Assistant, start a local playlist or gallery slideshow. You can create a local playlist from images already on the frame, then start it in the media browser or with `bloomin8_eink_canvas.show_playlist`.

Home Assistant administrators can open **BLOOMIN8** in the sidebar to manage a frame. Its **Library** shows playlists and photos stored on that frame. On desktop, all playlists sit beside the photo grid. On mobile, playlists sit in one scrollable row above the photos, and **View all** opens the full-screen Playlists page. Each playlist row shows up to seven cached photos. On mobile, open a photo and swipe right for the next photo or left for the previous one in the current gallery filter or playlist. Select a playlist to manage playback and reorder images. Use **All galleries** to filter the photos or select **Manage galleries…** to rename or delete a gallery. A rename changes the display name in Home Assistant and keeps the frame's file paths. Use **Add file** to upload photos or the **Create gallery** action to create a gallery.

The panel uses the shadcn/ui Neutral theme and follows Home Assistant's light or dark mode. It loads Lit, SortableJS, and the Geist font from jsDelivr. The integration communicates with the frame over the local network.

The first time you open a frame in the media browser or panel, Home Assistant syncs its library if the frame is reachable. The media browser downloads previews in the background. Both views browse the saved library. **Refresh library** and **Retry preview** can wake the frame. Syncs reuse saved previews and download previews for new, changed, or missing files.

Edit a playlist to drag its photos into order or select several to remove at once. Set **Hours per photo** to use the same duration throughout the playlist. The toolbar shows the selected frame's battery level when Home Assistant has a reading.

The panel reads the selected file for both preview and upload. For HEIC photos and Live Photos, it loads heic-to from jsDelivr and converts the still image to JPEG in your browser. If a photo picker cannot provide the file, save it to your device and choose the saved copy. The Add photo dialog opens with **Crop to fill canvas** selected. Drag the photo into position. Pinch or use the zoom slider to adjust the crop. **Upload photo** saves the file and opens its preview. Select **Send to canvas** in the preview to display it. You can also delete the photo from the preview after confirming.

Select a camera in the media browser to display a still image. If Home Assistant cannot get a snapshot, it tries to get a still from the camera stream.

### Images

The Library shows a spinner on the active button while an upload or another form action runs.

Playing a photo from Home Assistant Media uploads the prepared JPEG and requests display in the same operation.

Home Assistant lowers JPEG quality when needed to fit the frame's 4 MiB upload limit. It preserves the selected crop and dimensions.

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

The media player and media browser read photo previews from Home Assistant's saved library, even while the frame sleeps. Use **Refresh library** to sync photos added outside Home Assistant. Home Assistant saves previews for photos it uploads individually.

At startup, Home Assistant shows cached readings first, then checks Wi-Fi once in the background without waking the frame. Actions that change the display also refresh device info. If scheduled image pulling is enabled on the frame, Home Assistant reads its next pull time and checks Wi-Fi once, five seconds after that time. This check never wakes the frame over Bluetooth. The connectivity sensor checks cached information locally.

By default, the **Connectivity** sensor starts using Bluetooth presence once Home Assistant discovers the frame over Bluetooth. If you set up the frame by IP first, Home Assistant matches a later Bluetooth discovery to the same entry by its Bluetooth address. Home Assistant remembers the sighting across restarts. A sleeping frame can advertise while its Wi-Fi is off. If you move the frame out of proxy range, open the integration options and set **Use Bluetooth presence for connectivity** to **Never**. Select **Always** to use sightings before the first sighting.

Find **Wake (Bluetooth)** under Configuration on the device page for a frame with a known Bluetooth address. In an automation, call `button.press` on that entity before contacting the frame over the local network. The button uses a connectable Bluetooth proxy and waits for the frame's Wi-Fi connection. **Whistle** sends a keep-alive request to delay inactivity sleep, for example while preparing another upload.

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
