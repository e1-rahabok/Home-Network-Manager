# Home Network Manager

An on-premise monitor for a TP-Link HB710 (ISP firmware) EasyMesh network.
It runs on your home LAN only. The only things it sends to the Internet are its ping and DNS checks, plus one
public file it downloads once a month (see Device details).

The router's own web admin shows "now". This keeps **history** and tells you **what changed**:

Pages:

- **Overview**: health KPIs (nodes up, devices, Internet throughput and latency, DNS), alerts, map, trends
- **Network map**: Internet, nodes and every device; solid = cable, dotted = Wi-Fi, with colour and thickness by link speed
  An unmanaged switch can be drawn too: describe it in `data/switch.json` (kept out of git), for example
  `{"name": "My switch", "uplink": {"to": "Main", "port": 4, "label": "10G"}, "ports": [{"port": 1, "run": "A", "to": "Unit name"}, {"port": 5, "run": "?", "note": "destination unknown"}]}`. Use `"run": "unused"` for an empty port.
  A passive wall box goes in the same file as `"panel": {"name": "Wall box", "ports": [{"port": 3, "run": "Room", "switch": 1}]}`.
  If the switch port is not known, leave out `switch` and name the unit with `"to": "Unit name"`.
  They can't be read, so port states are worked out from what the units report
- **Mesh nodes** and a page per node: backhaul rate, signal, airtime, CPU, memory, traffic, radios, devices
- **Devices**: every device ever seen with search and filters, first/last seen, data used; a page per device
  with signal, link rate, traffic, retransmissions and a timeline of which node and band it used
- **Device details**: one card per device with maker, model, system, name and services, each with its source.
  Passive by default: it uses the router's data and listens to what devices announce (mDNS, SSDP, DHCP requests).
  Add owner, room and purpose yourself; they are kept in `data/devices.json` (kept out of git).
  Makers come from a public list that is downloaded on the first start and then monthly; no address is sent. Phones with a private address hide their maker.
  A device never seen before raises an alert until you press "I know this device" or name it
- **Active scan**: a button on a device's page, or "Scan all devices" on the Devices page, tries about 1,100 ports and asks what it finds
  for model, system, names and software versions. No password is ever tried. It never runs by itself,
  only one device at a time, and never on the router or mesh units
- **Wi-Fi & radios**: channel, width, airtime used and noise per node and band; SSIDs; weak-signal devices
- **Addresses (DHCP)** in Settings: the address range, how many addresses are in use, lease time and reservations (read every 30 minutes, the way the router's own DHCP page reads them; shown only, never changed)
- **Traffic**: WAN throughput, per-node throughput, top devices by data
- **Events**: node drops/rejoins, backhaul and parent changes, firmware changes, device connects, roams and band changes
- **Logs**: the router's System Log (read every 5 minutes) and this server's events in one list, with counts of errors,
  warnings and info, a chart, filters by time, device, source and text, and one view per device. It flags what looks
  suspicious: failed admin sign-ins, address conflicts, devices that keep moving, dropping off or asking for an address,
  and devices not in the device list. The HB710 was only seen to log address requests, its firewall starting and its
  Internet address, so Wi-Fi joins and web admin sign-ins can't be checked from its log
- **Cable alerts**: a unit that falls back from cable to Wi-Fi, or whose wired speed drops. The router is
  read once a minute, so a drop shorter than that can be missed
- **Firmware**: versions per node, mismatch, auto-upgrade attempts, version history
- **Diagnostics**: ping loss and latency to the router, each node and the Internet; router poll log; raw router data
- **Settings**: your own names and icons for devices, the Band Steering switch, and one name for 2.4 and 5 GHz

Time range: **Live**, 15 min, 1 hour, 6 hours, 24 hours, 7 days, 30 days. Live streams ping results every
second and router data every 10 seconds while a page with Live selected is open; otherwise the server
pings every 15 s and reads the router every 60 s.

## Safety

- **Read-only, with two exceptions.** Every request to the router goes through a guard that only allows reads
  (`go`, `gl`, `gs`) and logout, plus two fixed page reads for the System Log. The exceptions are Band Steering on or off,
  and giving 5 GHz the same name as 2.4 GHz, from buttons in Settings that ask first and work only on the computer that runs the server. Other settings changes, reboots and firmware upgrades are refused
  in code before anything is sent (`meshmgr/router.py`, tested in `tests/`).
- **Only vetted objects.** The server reads only router objects that have been checked on a live
  HB710 (`SAFE_OBJECTS` in `meshmgr/parse.py`). Reading the legacy `WIFI_RADIO_STATS` object made the
  main unit's web admin stop responding, so anything not on the list is refused.
- **Doesn't kick you out of the web admin.** The router allows one admin session. Before each
  poll the server asks the router whether someone is logged in; if so it skips that round
  (ping still runs). It logs out straight after each poll. "Pause 30 min" in the dashboard
  stops router logins while you work in the web admin.
- **Lockout protection.** If the router rejects the password the server waits 30 minutes
  instead of retrying.
- **No password in the repo.** It lives in Windows Credential Manager (or macOS Keychain /
  Linux Secret Service) via `keyring`, or in an `HB710_PASSWORD` environment variable on the
  always-on box.
- **LAN only.** The dashboard listens on `127.0.0.1` by default. On an always-on box set
  `BIND=0.0.0.0` so paired phones at home can reach it. Never forward its port on the router.
- **Paired devices only.** The computer running the server can always open the dashboard. Anything else
  needs a one-time pairing code; the server keeps only a hash of each device's key. Traffic on the
  home LAN is plain HTTP, so someone already on your Wi-Fi who can capture traffic could read it.

## Try it on a Windows laptop

```powershell
cd Home-Network-Manager
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m meshmgr set-password     # asks for the router admin password, saves it in Credential Manager
.\.venv\Scripts\python -m meshmgr probe --raw      # optional: one read, prints what the router returns
.\.venv\Scripts\python -m meshmgr serve            # dashboard at http://127.0.0.1:8710/
```

Settings come from environment variables or a `.env` file (see `.env.example`).
History is a single SQLite file, `data/mesh.db`; copy it to keep history when you move.

### Backup

Names, icons, joined entries and known devices are copied to `data/labels.json` whenever they change. If the server
starts with a new database, it reads them back. Set `BACKUP_DIR` in `.env` to also get a dated zip of the private files
(`labels.json`, `devices.json`, `switch.json` and `.env`) in another folder, such as one a cloud drive syncs.
A `.env` that holds a password or key is left out. `data/mesh.db` (history and logs) is not backed up.

## Android app

`android/` holds a small app: the dashboard, plus notifications for critical alerts and cable problems.
It keeps one connection open to your server while the phone is on Wi-Fi, so nothing goes through the
Internet or a cloud service. Away from home it is silent, and shows what it missed when you return.

1. Build it with `cd android; .\gradlew.bat assembleDebug`. The app is
   `android/app/build/outputs/apk/debug/app-debug.apk`; copy it to the phone and open it to install.
2. The server must be reachable from the phone (`BIND=0.0.0.0`, and the port allowed in its firewall).
3. On the server computer open Settings > Phones > "Pair a phone", then type the server's address and the
   code in the app. Codes last 10 minutes. Remove a phone on the same page.

Needs Android 10 or later. Give the server a fixed address in the router, or the app has to be paired
again when it changes. Update with an APK built on the same computer, or Android refuses the update.

## Run it 24/7 later

Anything that is always on and plugged into the home LAN works. Polling every minute uses
almost no CPU, so a small, low-power box is plenty:

- a Raspberry Pi 4 / 5 or any small Linux mini PC (Intel N100 class), wired to the LAN
- a NAS that runs Docker (Synology, QNAP, Unraid)

On that box:

```bash
git clone https://github.com/e1-rahabok/Home-Network-Manager && cd Home-Network-Manager
cp .env.example .env    # set BIND=0.0.0.0 and HB710_PASSWORD=... (this file stays on the box)
docker compose up -d --build
```

In Docker's default network the box can't hear device announcements. On Linux, replace `ports:` with
`network_mode: host` in `docker-compose.yml` if you want them.

To pair a phone, print a code on the box with
`docker compose exec meshmgr python -m meshmgr pair`. To keep the laptop's history,
copy `data/mesh.db` into the box's `data/` folder before starting.

## How it reads the router

The HB710 web admin uses TP-Link's `cgi_gdpr` API (RSA-signed, AES-encrypted JSON "acts").
The crypto and transport come from [tplinkrouterc6u](https://github.com/AlexandrErohin/TP-Link-Archer-C6U)
(`TPLinkEXClient`). The mesh data comes from the EasyMesh Data Elements objects
(`DEV2_WIFI_APDEV*`, `DEV2_WIFI_DE_BACKHAUL_STA`, ...), listed in `meshmgr/parse.py`.
Field names differ between firmware builds, so parsing is tolerant and the raw objects are
shown in the dashboard to map new fields.

## Not in this version

- Starting firmware upgrades or changing settings other than Band Steering and the 5 GHz name.
- An iPhone app. For other phones, alerts can go through [ntfy](https://ntfy.sh); that is off until
  `NTFY_URL` and `NTFY_TOPIC` are set in `.env`.
