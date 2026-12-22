# qBittorrent (for Linux & Omarchy)

qBittorrent in the Omarchy bar, read through its Web UI on `127.0.0.1`. A small CLI in this repo does the same thing on any Linux desktop, including Waybar.

- **Bar:** a magnet while idle, a download arrow with the speed (`3.4M`) while something downloads, an upload arrow while it only seeds, and a red alert when a torrent has failed. Left click opens the panel, right click brings up qBittorrent.
- **Panel:** download and upload speed with qBittorrent's limits and session totals, the listening port, whether peers can reach you, the network interface qBittorrent is bound to, free space where downloads land, and the torrents (Active, Downloading, Finished, All) with progress, speed, ETA and seeds. Click a torrent to stop or start it. The switch at the top stops or starts every torrent.
- **Follows the VPN's port:** with the Proton VPN plugin (`auxxed.protonvpn`) running, the forwarded port it holds becomes qBittorrent's listening port whenever it moves (a new server means a new port), and every tracker is told at once. Without that plugin this does nothing.
- **Tells you when downloads finish:** one notification per finished torrent, or one for several at once.

## Install

On Omarchy the plugin is added turned off, so you can read the code before it runs:

```bash
omarchy plugin add https://github.com/Auxxed/omarchy-qbittorrent.git
omarchy plugin enable auxxed.qbittorrent
```

Enable puts it on the right side of the bar. Setup, then Plugins, does the same. The Web UI steps below are still required.

Without Omarchy, clone the repo and use the CLI. It needs Python 3 and the same Web UI:

```bash
git clone https://github.com/Auxxed/omarchy-qbittorrent.git
cd omarchy-qbittorrent

./bin/qb-cli                        # live download/upload speeds and count
./bin/qb-cli --waybar               # Waybar JSON {text, tooltip, class}
./bin/qb-cli --json                 # status as JSON
./bin/qb-cli listen-port 51413      # update the listening port and reannounce
```

## Setup

The plugin only talks to qBittorrent's Web UI on `127.0.0.1`, using qBittorrent's own Web UI authentication so other local accounts cannot access or modify your torrents.

In qBittorrent:

1. **Tools → Options → Web UI**
2. Tick **Web User Interface (Remote control)**
3. **IP address:** `127.0.0.1` (so the Web UI is not on your network). **Port:** `8080`, or set yours in the panel's settings.
4. Leave **Use UPnP / NAT-PMP** unticked
5. Under **Authentication**, set a username and password and leave **Bypass authentication for clients on localhost** unticked
6. **Apply**

Then save those Web UI credentials in a user-only (`0600`) file at `~/.config/omarchy/qbittorrent.env` (one `KEY=VALUE` per line, no quotes):

```bash
install -m 600 /dev/null ~/.config/omarchy/qbittorrent.env
cat > ~/.config/omarchy/qbittorrent.env <<'EOF'
QBT_USERNAME=your-webui-username
QBT_PASSWORD=your-webui-password
EOF
```

`bridge/qbt.py` checks that the file is a regular file owned by your user with mode `0600` (no group or world permissions), signs in via `POST /api/v2/auth/login` (the `QBT_SID_<port>` session cookie of qBittorrent 5.2 and later, or `SID` before that), re-authenticates automatically if the session expires, tries a refused username or password only once until the file is saved again (qBittorrent bans an address for an hour after five failures), and never puts credentials on a command line or in logs. You can point to a different `0600` file with `QBT_CREDENTIALS_FILE` (or `XDG_CONFIG_HOME`).

The panel says what is missing if qBittorrent is not running, its Web UI is off, or authentication fails.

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

`bridge/qbt.py` (Python standard library only) runs once per poll: every 1.5 s while the panel is open, every 3 s while something downloads and every 10 s otherwise. While qBittorrent is closed it is looked for every 30 s (every 2 s for 45 s after you start it from the bar, every 15 s when its Web UI is the trouble). It asks the Web UI for the transfer totals, the preferences and the torrent list over plain HTTP to `127.0.0.1`. Plain HTTP is used for loopback only, and no proxy or redirect is followed. When `~/.config/omarchy/qbittorrent.env` (mode `0600`) is present, it authenticates through `POST /api/v2/auth/login`, caches the ephemeral session cookie under `$XDG_RUNTIME_DIR/auxxed.qbittorrent/` (`0700`/`0600`), and re-authenticates on HTTP `403`. Every command shares one monotonic deadline (8 s) passed as the remaining socket timeout to each connect, response, and chunk read, plus a byte cap (1 MiB, or 48 MiB for the torrent list), and `Service.qml` enforces outer watchdog timers (12 s) that terminate stalled bridge processes. Every answer is checked field by field, and torrent names are shown as plain text with markup and control characters removed.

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

Settings go with the bar entry. Remove `~/.config/omarchy/qbittorrent.env` if you created it (the ephemeral session cookie in `$XDG_RUNTIME_DIR/auxxed.qbittorrent/` is cleared automatically on logout). qBittorrent keeps its own settings, including the Web UI being on and the last listening port the plugin set. Turn the Web UI off in qBittorrent's Options if you no longer want it.

## License

MIT
