# AC EVO Live GPS

A free, open-source tool that connects **Assetto Corsa EVO** on your PC to **real GPS apps** on your Android phone (Waze recommended), and gives you a **live browser map** with trip tracking and an OBS overlay.

- **Download:** https://github.com/eternalcombustion/ac-evo-live-gps/releases/latest
- **Website:** https://eternalcombustion.github.io/ac-evo-live-gps/

---

## What It Actually Does

It reads your car's position, speed, and heading straight from AC EVO's memory (read-only) and broadcasts it over your home Wi-Fi so your phone and browser can track your drive in real time—complete with fog-of-war exploration, trip stats, and replay exports.

## Features

- **Real Phone GPS (Android Mock Location):** Sends your live in-game coordinates straight to your Android phone so navigation apps follow your car around the Eifel region (**Waze works best** and is recommended over Google Maps).
- **Live Browser Map (`/map`):** Opens on any PC or phone on your Wi-Fi with multiple map styles (Dark, Liberty, Bright, Positron, Fiord) and camera modes (Chase 3D, Heading Up, North Up).
- **Fog-of-War Exploration:** Tracks everywhere you've driven and clears the map as you explore, saving your progress automatically in a `data` folder next to the `.exe`.
- **Trip Stats & Exports:** Tracks your trip distance, total odometer, top speed, and explored area (km/h or mph), and lets you export your drives as **GPX** or **KML** files.
- **OBS Stream Overlay:** Clean, HUD-free view (`http://127.0.0.1:47700/map?obs=1&stats=1`) you can drop straight into an OBS Browser Source.
- **Easy Testing & Customizing:** Run with `--demo` to test everything without launching AC EVO, and drop your own `acevo_offsets.json` or `map.html` next to `ACEvoLiveGPS.exe` to customize it.

---

## Before You Start (Important)

- **Uninstall Portmaster:** If you have **Portmaster** installed on your PC, uninstall it—it blocks/interferes with the local network connection between `ACEvoLiveGPS.exe` and your phone and will cause problems.
- **Use Waze over Google Maps:** **Waze** handles mock GPS updates much better than Google Maps for this tool.

---

## How to Set It Up (Takes 2 Minutes)

### Step 1: On Your PC
1. Download **`ACEvoLiveGPS.exe`** from the Releases link above.
2. Put it in its own empty folder (for example, on your Desktop).
3. Double-click **`ACEvoLiveGPS.exe`**.
   - *If Windows pops up a blue warning box:* Click **More info** -> **Run anyway**.
   - *If Windows Firewall pops up:* Click **Allow access** (make sure **Private networks** is checked).
4. Leave the black window open. Look for **`Phone app address:`** — write down that number (it looks like `192.168.x.x:47700`).

### Step 2: On Your Android Phone
1. Download and install the **`.apk`** file from the same Releases link.
   - Make sure your phone is on the **same Wi-Fi** as your PC.
2. Turn on **Developer options** (if you haven't already):
   - Open **Settings** -> **About phone** -> tap **Build number** 7 times.
3. Open **Settings** -> **Developer options** -> **Select mock location app** -> choose **AC EVO Live GPS**.
4. Open the **AC EVO Live GPS** app, allow **Location** and **Notifications**, type in the **`Phone app address`** from Step 1, and tap Connect.
5. Open **Waze** (recommended over Google Maps) to follow your car live.

### Step 3: Drive
1. Launch **Assetto Corsa EVO** and load into a track/free-roam session (it won't show anything while sitting on the main menu).
2. To see the live map on your PC or phone browser, open the **`Live map (LAN)`** link printed in the black window.

---

## If Something Isn't Working

- **Phone says `PC unreachable`:**
  - If you have **Portmaster** installed, uninstall it—it blocks the local connection and causes problems.
  - Make sure your PC and phone are on the **exact same Wi-Fi network**.
  - Check that you typed the exact `Phone app address` shown in the black window.
  - Make sure Windows Firewall isn't blocking `ACEvoLiveGPS.exe`.
- **Map is stuck on `Waiting...`:**
  - Make sure you are spawned in a car in AC EVO, not in the menus.
  - Want to test without opening the game? Run `ACEvoLiveGPS.exe --demo` from Command Prompt.
- **GPS app isn't moving / acting glitchy:**
  - Switch to **Waze** instead of Google Maps—Waze handles mock locations much more reliably here.
  - Go back to **Settings -> Developer options -> Select mock location app** and confirm **AC EVO Live GPS** is picked.

---

## Extras

- **OBS overlay:** `http://127.0.0.1:47700/map?obs=1&stats=1`
- **Export drives:** `http://127.0.0.1:47700/export.gpx` or `/export.kml`
- **Test without AC EVO:** `ACEvoLiveGPS.exe --demo`
- **License:** MIT
