# AC EVO Live GPS

Stream **Assetto Corsa EVO** telemetry from PC to an Android mock-location GPS app and a live browser map (including OBS overlay and GPX/KML export).

- **Landing Page:** https://eternalcombustion.github.io/ac-evo-live-gps/
- **Releases (.exe & .apk):** https://github.com/eternalcombustion/ac-evo-live-gps/releases/latest
- **License:** MIT

## Quick Start

1. Download `ACEvoLiveGPS.exe` and the release `.apk` from **Releases**.
2. Put `ACEvoLiveGPS.exe` in its own folder and run it (use `--demo` to test without AC EVO). Note the printed LAN IP and port (`47700`).
3. Install the APK on Android, grant **Location** and **Notifications**, and set **Developer options -> Select mock location app** to **AC EVO Live GPS**.
4. Enter `LAN_IP:47700` in the app and load into an active driving session in AC EVO.

## Features

- Read-only Win32 shared memory reader (`Local\acevo_pmf_graphics` and `Local\acevo_pmf_physics`) driven by `acevo_offsets.json`.
- Single-file `ACEvoLiveGPS.exe` with bundled `map.html` and default `acevo_offsets.json`; trip, odometer, and fog state persist to `data/state.json` beside the executable.
- Optional overrides: place custom `acevo_offsets.json` or `map.html` files next to `ACEvoLiveGPS.exe`.
- Live map (`/map`) with chase/heading/north cameras, fog-of-war exploration, metric/imperial units, OBS mode (`?obs=1&stats=1`), and GPX/KML exports (`/export.gpx`, `/export.kml`).
- SSE telemetry stream (`/stream?hz=60`).

## CLI Options

```text
ACEvoLiveGPS.exe [--demo] [--port 47700] [--hz 75] [--stream-hz 60]
```
## Troubleshooting

- **SmartScreen warning:** Click **More info -> Run anyway** on the unsigned single-file `.exe`.
- **Phone shows `PC unreachable`:** Confirm both devices are on the same LAN/Wi-Fi and allow `ACEvoLiveGPS.exe` (TCP `47700`) through Windows Defender Firewall.
- **Stuck on `Waiting...`:** Load into an active driving session in AC EVO, or run `ACEvoLiveGPS.exe --demo` to isolate network/app issues.
- **Mock location not updating:** Verify **AC EVO Live GPS** is selected in **Developer options -> Select mock location app** and Location + Notification permissions are granted.
- **Custom offsets or map tweaks:** Place `acevo_offsets.json` or `map.html` beside `ACEvoLiveGPS.exe` to override the bundled copies.
