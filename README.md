# Hue Sync BLE

[Русский](README.ru.md) · [Release notes and screenshots](RELEASE.md) · [Build guide](DEVELOP.md)

Control a Philips Hue Bluetooth bulb or lightstrip directly from a Windows PC. Sync brightness to music or screen content, choose colors and schedule your light around sunrise and sunset. No Hue Bridge required.

**Windows 10/11 x64 · English and Russian · Community preview 1.6.0**

![Music sync with audio source, sensitivity, rhythm and color controls](docs/screenshots/music-en.png)

## First connection

1. Download **HueSyncBLE-1.6.0.zip** from GitHub Releases. Extract it to a permanent folder and run **HueSyncBLE.exe**. The build is unsigned. No Python installation is needed.
2. Pair your light in **Windows Settings → Bluetooth → Add device**. If needed, use **Make discoverable** in the Hue app, then close the mobile app.
3. Click **Connect light**, select your device by name and address, then choose **Select and connect**. A renamed light can also be selected by Bluetooth address.
4. Open **Settings → Bluetooth** to see the detected model and controls. Start with **Lighting**. To switch lights, click **Connected** to disconnect, then **Settings → Choose device**. Check your schedule again after switching.

![Device picker with sample names, signal levels and fictional addresses](docs/screenshots/devices-en.png)

## Which lights work?

The app controls **one paired Hue BLE light at a time**. Discovery uses Bluetooth advertisements. A name match alone never authorizes a write. The app verifies the selected address, Windows pairing and the Hue light service before sending commands. There is no fixed device address.

| Detected profile | Available controls |
| --- | --- |
| Hue power | On/off, sunset on and sunrise off |
| Dimmable white | Brightness, music and screen brightness sync, fades |
| Tunable white with readable temperature | White temperature where supported |
| Color light with readable XY | Solid color, one tone from a scene, frequency colors and average screen color |
| LCX004 with a compatible combined control | Experimental gradients and five-zone screen color |
| LCX004 with the verified meter profile | Edge or center meter, firmware 1.163.5, MTU ≥ 47 and additional capability checks |

Features depend on exposed characteristics. Other gradient devices use conservative power and brightness controls. A meter position is a logical step. Physical grouping depends on the strip. Bluetooth timing varies.

The previous private builds were used with **LCX004**. The new connection paths have been tested with simulated devices. Actual support on other lights remains unverified. Zigbee-only products, WiZ, bridge control and simultaneous groups are outside this release.

## Everyday use

- **Music** captures the selected Windows playback output through WASAPI. Choose brightness only to preserve a palette. Full spectrum, lead time and accents are adjustable.
- **Screen** samples one monitor. Protected video can produce black frames.
- **Sun** calculates times locally or retrieves them from an optional provider. Check the city clock, Windows action time and offset. Keep the PC awake and the app running for on-time events.
- **Settings → Windows** lets you start in the tray at sign-in. Disable startup before moving or deleting the EXE. The RU / EN button switches languages and reopens the window.
- **Stop** restores the pre-sync state. **Exit** asks whether to turn the light off, leave the current light as is or cancel. With minimize to tray enabled, the window close button hides the app. If recovery is interrupted, reconnect the same light and click **Restore**.

**Photosensitivity warning.** Sync can cause rapid brightness and color changes. Avoid it if sensitive to flashing light. Save important scenes in Hue before trying experimental gradients.

## Privacy and support

Audio and screen frames are processed locally and are not recorded. Location search and online solar providers can send queries and coordinates to the selected service. Local calculation works offline. Device addresses, schedules, logs and recovery snapshots stay under `%LOCALAPPDATA%\HueSyncBLE-Community`. The app uses a fresh profile separate from earlier private builds.

When reporting compatibility, include model number, firmware, Windows version, the controls shown in Settings and the exact symptom. Remove Bluetooth addresses, names, locations, usernames and custom URLs. Never upload the entire settings folder.

Independent community project, unaffiliated with Signify. Philips Hue is a trademark of Signify. [Third-party notices and data attribution](LICENSES.txt).
