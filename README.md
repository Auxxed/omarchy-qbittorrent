# qBittorrent (for Linux & Omarchy)

**Live qBittorrent speeds, torrent control, free-space monitoring, and automatic VPN port-forwarding sync over localhost `127.0.0.1` — as an Omarchy bar widget or standalone Linux CLI / Waybar helper.**

### Key Use Cases
- **Glanceable Transfer Bar & One-Click Pause/Resume** — Watch live download/upload rates, ETAs, and active torrents from the bar or Waybar without keeping the full qBittorrent window open.
- **Automatic VPN Port-Forward Sync** — Keeps qBittorrent's listening port synced when Proton VPN rotates forwarded ports and reannounces trackers immediately.
- **Standalone Linux / Waybar CLI** — Control qBittorrent safely over its local Web UI API (`bin/qb-cli --waybar`, `--json`, `start`, `stop`, `reannounce`, `listen-port <port>`) on **any Linux desktop**.

```bash
./bin/qb-cli                        # live download/upload speeds & count
./bin/qb-cli --waybar               # Waybar JSON {text, tooltip, class}
./bin/qb-cli listen-port 51413      # update listening port & reannounce
```

---

qBittorrent in the Omarchy bar, read through its Web UI on `127.0.0.1`.

- **Bar:** a magnet while idle, a download arrow with the speed (`3.4M`) while something downloads, an upload arrow while it only seeds, and a red alert when a torrent has failed. Left click opens the panel, right click brings up qBittorrent.
- **Panel:** download and upload speed with qBittorrent's limits and session totals, the listening port, whether peers can reach you, the network interface qBittorrent is bound to, free space where downloads land, and the torrents (Active, Downloading, Finished, All) with progress, speed, ETA and seeds. Click a torrent to stop or start it. The switch at the top stops or starts every torrent.
- **Follows the VPN's port:** with the Proton VPN plugin (`auxxed.protonvpn`) running, the forwarded port it holds becomes qBittorrent's listening port whenever it moves (a new server means a new port), and every tracker is told at once. Without that plugin this does nothing.
- **Tells you when downloads finish:** one notification per finished torrent, or one for several at once.

## Setup

The plugin only talks to qBittorrent's Web UI, and only from this computer. In qBittorrent:

1. **Tools → Options → Web UI**
2. Tick **Web User Interface (Remote control)**
3. **IP address:** `127.0.0.1` (so the Web UI is not on your network). **Port:** `8080`, or set yours in the panel's settings.
4. Leave **Use UPnP / NAT-PMP** unticked
5. Under **Authentication**, tick **Bypass authentication for clients on localhost**
6. **Apply**

The panel says what is missing if qBittorrent is not running, its Web UI is off, or it asks for a password.

## Keys in the panel

| Key | Does |
| --- | --- |
| ↑ ↓ | Move through the torrents |
| Enter | Stop or start the torrent under the cursor |
| ← → / F | Change the list filter |
| P | Stop or start every torrent |
| R | Reannounce to every tracker |
| M | Listen on the VPN's forwarded port now |
| O | Bring up qBittorrent |

## IPC

```
omarchy-shell qbittorrent open | close | toggle
omarchy-shell qbittorrent status     # JSON: counts, speeds, listening and VPN port, interface
```

IPC only opens the panel or reads the state; nothing that changes qBittorrent is reachable from it.

## How it works

`bridge/qbt.py` (Python standard library only) runs once per poll: every 1.5 s while the panel is open, every 3 s while something downloads and every 10 s otherwise. While qBittorrent is closed it is looked for every 30 s (every 2 s for 45 s after you start it from the bar, every 15 s when its Web UI is the trouble). It asks the Web UI for the transfer totals, the preferences and the torrent list over plain HTTP to `127.0.0.1`. Plain HTTP is used for loopback only, and no proxy or redirect is followed. There is no password: the Web UI lets this computer in without one, so nothing secret is stored, sent or put on a command line. Every answer is read against a deadline and a byte cap (1 MiB, or 48 MiB for the torrent list) and checked field by field. Torrent names are shown as plain text with markup and control characters removed.

What the plugin changes in qBittorrent, and only on request or with **Follow the VPN's port** on:

- stop and start torrents (`torrents/stop`, `torrents/start`; `pause`/`resume` on qBittorrent 4)
- reannounce (`torrents/reannounce`)
- the listening port (`app/setPreferences` with `listen_port` and `random_port: false`)

The VPN's port comes from `omarchy-shell vpn port`, the Proton VPN plugin's IPC, every 15 s while qBittorrent answers; a closed qBittorrent is not asked about.

## Settings

In the panel, under Settings: follow the VPN's port, finished-download notifications, the speed in the bar, and the Web UI port. They are saved with the bar entry in the shell config.

## Tests

```
python3 -I tests/test_bridge.py      # against a fake Web UI on 127.0.0.1
python3 -I tests/test_hardening.py
node tests/test_torrent.js
```

## Removing

```
omarchy plugin remove auxxed.qbittorrent
```

The plugin writes no files of its own; its settings go with its bar entry. qBittorrent keeps its own settings, including the Web UI being on and the last listening port the plugin set. Turn the Web UI off in qBittorrent's Options if you no longer want it.

## License

MIT
