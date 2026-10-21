#!/usr/bin/python3 -I
"""qBittorrent bridge for the bar widget. Standard library only.

One command per run, one JSON object on stdout:

    qbt.py [--webui-port N] status      transfer totals, the listening port
                                        and network interface, free space
                                        where downloads land, and up to 150
                                        torrents, the busiest first
    qbt.py [--webui-port N] stop HASH|all
    qbt.py [--webui-port N] start HASH|all
    qbt.py [--webui-port N] reannounce  tell every tracker again
    qbt.py [--webui-port N] listen-port PORT
                                        take PORT for incoming connections,
                                        then reannounce

It speaks to qBittorrent's Web UI at 127.0.0.1 and nowhere else, which
needs the Web UI on with "Bypass authentication for clients on localhost"
ticked: there is no password to hold, send or leak. Every answer is read
against a deadline and a byte cap, then checked field by field.
"""

import http.client
import ipaddress
import json
import math
import os
import re
import socket
import sys
import time
import urllib.parse

# Nothing may be written into the plugin folder: the shell reloads the
# plugin whenever it changes.
sys.dont_write_bytecode = True

HOST = "127.0.0.1"
DEFAULT_WEBUI_PORT = 8080

CONNECT_TIMEOUT = 2.0
REQUEST_DEADLINE = 8.0
SMALL_MAX = 1 << 20
TORRENTS_MAX = 48 << 20
MAX_TORRENTS = 50000
LIST_MAX = 150
DONE_WINDOW = 900
DONE_MAX = 20
# qBittorrent's "never": 100 days.
MAX_ETA = 8640000

HASH_RE = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
STATE_RE = re.compile(r"[A-Za-z]{1,24}")
PORT_RE = re.compile(r"[1-9][0-9]{0,4}")
VERSION_RE = re.compile(r"v?[0-9]{1,3}(?:\.[0-9]{1,4}){1,3}[A-Za-z0-9.+-]{0,20}")
CONNECTION = ("connected", "firewalled", "disconnected")
CONTROLS = re.compile("[\x00-\x1f\x7f-\x9f\u061c\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff<>&]")

# qBittorrent 5 says stopped where 4 said paused.
KINDS = {
    "error": "error", "missingFiles": "error",
    "checkingDL": "checking", "checkingUP": "checking", "checkingResumeData": "checking",
    "moving": "checking", "allocating": "checking",
    "downloading": "downloading", "forcedDL": "downloading",
    "metaDL": "downloading", "forcedMetaDL": "downloading",
    "stalledDL": "stalled",
    "queuedDL": "queued",
    "uploading": "seeding", "forcedUP": "seeding", "stalledUP": "seeding", "queuedUP": "seeding",
    "stoppedDL": "stopped", "pausedDL": "stopped",
    "stoppedUP": "done", "pausedUP": "done",
}

# Busiest first: trouble, downloads, then what is sending, then the rest.
RANK = {"error": 0, "downloading": 1, "stalled": 2, "checking": 3, "queued": 4,
        "seeding": 5, "stopped": 6, "done": 8, "other": 9}

PROBLEMS = {
    "refused": "Nothing answers on 127.0.0.1:{port}.",
    "auth": "qBittorrent's Web UI wants a password. Tick \"Bypass authentication for clients on localhost\" in Options, Web UI.",
    "rejected": "qBittorrent's Web UI turned the request away (host header or CSRF check).",
    "timeout": "qBittorrent did not answer in time.",
    "too-big": "qBittorrent's answer was too large to read.",
    "missing": "This qBittorrent does not know that request.",
    "error": "qBittorrent's Web UI did not answer properly.",
}


class ApiError(Exception):
    def __init__(self, kind, message=""):
        super().__init__(message or PROBLEMS.get(kind, PROBLEMS["error"]))
        self.kind = kind


def clean(value, limit):
    """value as display text: no controls, bidi marks or markup, at most limit."""
    if not isinstance(value, str):
        return ""
    return CONTROLS.sub("", value).strip()[:limit]


def number(value, low, high, fallback):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return fallback
    if isinstance(value, float) and not math.isfinite(value):
        return fallback
    return value if low <= value <= high else fallback


def whole(value, high=1 << 60):
    return int(number(value, 0, high, 0))


# ------------------------------------------------------------------- http

def request(port, method, path, form=None, limit=SMALL_MAX):
    """The body of one Web UI call: at most limit bytes, within the deadline.
    No proxy, no redirect: http.client does neither."""
    deadline = time.monotonic() + REQUEST_DEADLINE
    origin = "http://%s:%d" % (HOST, port)
    headers = {
        "Host": "%s:%d" % (HOST, port),
        "Accept": "application/json, text/plain;q=0.9",
        "Connection": "close",
        "User-Agent": "auxxed.qbittorrent",
        # qBittorrent's CSRF check wants these to name the host it is asked on.
        "Origin": origin,
        "Referer": origin + "/",
    }
    body = None
    if form is not None:
        body = urllib.parse.urlencode(form).encode("ascii")
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    conn = http.client.HTTPConnection(HOST, port, timeout=CONNECT_TIMEOUT)
    try:
        try:
            conn.request(method, path, body=body, headers=headers)
            resp = conn.getresponse()
            declared = resp.getheader("Content-Length", "")
            if declared.isdigit() and int(declared) > limit:
                raise ApiError("too-big")
            data = bytearray()
            while True:
                if time.monotonic() > deadline:
                    raise ApiError("timeout")
                chunk = resp.read(min(65536, limit + 1 - len(data)))
                if not chunk:
                    break
                data += chunk
                if len(data) > limit:
                    raise ApiError("too-big")
        except ConnectionRefusedError:
            raise ApiError("refused", PROBLEMS["refused"].format(port=port))
        except (socket.timeout, TimeoutError):
            raise ApiError("timeout")
        except (OSError, http.client.HTTPException):
            raise ApiError("error")
        status = resp.status
    finally:
        conn.close()
    if status == 403:
        raise ApiError("auth")
    if status == 401:
        raise ApiError("rejected")
    if status == 404:
        raise ApiError("missing")
    if status != 200:
        raise ApiError("error", "qBittorrent's Web UI answered HTTP %d." % status)
    return bytes(data)


def _no_constants(name):
    raise ValueError("not a finite number: " + name)


def get_json(port, path, limit=SMALL_MAX):
    raw = request(port, "GET", path, limit=limit)
    try:
        return json.loads(raw.decode("utf-8"), parse_constant=_no_constants)
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise ApiError("error", "qBittorrent's answer was not JSON.")


def get_text(port, path, limit=4096):
    raw = request(port, "GET", path, limit=limit)
    return raw.decode("utf-8", "replace").strip()


def post(port, path, form):
    request(port, "POST", path, form=form)


# ---------------------------------------------------------------- process

def qbittorrent_running():
    """Whether a qbittorrent of ours runs, so a refused connection can say
    "start it" or "turn its Web UI on"."""
    uid = os.getuid()
    try:
        entries = os.scandir("/proc")
    except OSError:
        return False
    with entries:
        for n, entry in enumerate(entries):
            if n > 200000:
                break
            if not entry.name.isdigit():
                continue
            try:
                fd = os.open("/proc/%s/comm" % entry.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
            except OSError:
                continue
            try:
                if os.fstat(fd).st_uid != uid:
                    continue
                comm = os.read(fd, 64).strip()
            except OSError:
                continue
            finally:
                os.close(fd)
            if comm in (b"qbittorrent", b"qbittorrent-nox"):
                return True
    return False


def free_space(path):
    if not isinstance(path, str) or not path.startswith("/") or len(path) > 4096 or "\x00" in path:
        return -1
    try:
        st = os.statvfs(path)
    except (OSError, ValueError):
        return -1
    return st.f_bavail * st.f_frsize


# --------------------------------------------------------------- torrents

def shape(raw):
    if not isinstance(raw, dict):
        return None
    h = raw.get("hash")
    if not isinstance(h, str) or not HASH_RE.fullmatch(h):
        return None
    state = raw.get("state")
    if not isinstance(state, str) or not STATE_RE.fullmatch(state):
        state = "unknown"
    eta = int(number(raw.get("eta"), 0, 1 << 40, -1))
    completed = whole(raw.get("completion_on"), 1 << 40)
    return {
        "hash": h,
        "name": clean(raw.get("name"), 200) or h[:12],
        "state": state,
        "kind": KINDS.get(state, "other"),
        "progress": round(float(number(raw.get("progress"), 0, 1, 0)), 4),
        "dl": whole(raw.get("dlspeed"), 1 << 40),
        "up": whole(raw.get("upspeed"), 1 << 40),
        "eta": eta if 0 <= eta < MAX_ETA else -1,
        "size": whole(raw.get("size")),
        "left": whole(raw.get("amount_left")),
        "ratio": round(float(number(raw.get("ratio"), 0, 1e6, 0)), 2),
        "seeds": whole(raw.get("num_seeds"), 1 << 24),
        "peers": whole(raw.get("num_leechs"), 1 << 24),
        "added": whole(raw.get("added_on"), 1 << 40),
        "completed": completed,
    }


def order(t):
    rank = RANK.get(t["kind"], 9)
    if t["kind"] == "seeding" and t["up"] <= 0:
        rank = 7
    speed = t["dl"] if t["kind"] in ("downloading", "stalled") else t["up"]
    return (rank, -speed, -t["progress"] if rank <= 4 else 0, -t["added"], t["hash"])


def summarize(raw_list, now):
    if not isinstance(raw_list, list):
        raise ApiError("error", "qBittorrent's torrent list was not a list.")
    if len(raw_list) > MAX_TORRENTS:
        raise ApiError("too-big", "qBittorrent lists more than %d torrents." % MAX_TORRENTS)
    torrents = [t for t in (shape(r) for r in raw_list) if t]
    counts = dict.fromkeys(("total", "downloading", "seeding", "stopped", "checking", "error",
                            "active", "incomplete"), 0)
    for t in torrents:
        counts["total"] += 1
        kind = t["kind"]
        if kind in ("downloading", "stalled", "queued"):
            counts["downloading"] += 1
        elif kind == "seeding":
            counts["seeding"] += 1
        elif kind in ("stopped", "done"):
            counts["stopped"] += 1
        elif kind == "checking":
            counts["checking"] += 1
        elif kind == "error":
            counts["error"] += 1
        if t["dl"] > 0 or t["up"] > 0:
            counts["active"] += 1
        if t["progress"] < 1:
            counts["incomplete"] += 1
    torrents.sort(key=order)
    done = [{"hash": t["hash"], "name": t["name"], "completed": t["completed"]}
            for t in torrents
            if t["progress"] >= 1 and now - DONE_WINDOW <= t["completed"] <= now + 60]
    done.sort(key=lambda d: -d["completed"])
    return counts, torrents[:LIST_MAX], done[:DONE_MAX]


def shape_prefs(prefs):
    if not isinstance(prefs, dict):
        raise ApiError("error", "qBittorrent's preferences were not an object.")
    address = prefs.get("current_interface_address")
    try:
        address = str(ipaddress.ip_address(address)) if isinstance(address, str) and address else ""
    except ValueError:
        address = ""
    return {
        "listenPort": int(number(prefs.get("listen_port"), 0, 65535, 0)),
        "randomPort": prefs.get("random_port") is True,
        "upnp": prefs.get("upnp") is True,
        "iface": clean(prefs.get("current_network_interface"), 32),
        "ifaceAddress": address,
    }, free_space(prefs.get("save_path"))


def shape_transfer(info):
    if not isinstance(info, dict):
        raise ApiError("error", "qBittorrent's transfer info was not an object.")
    connection = info.get("connection_status")
    return {
        "dl": whole(info.get("dl_info_speed"), 1 << 40),
        "up": whole(info.get("up_info_speed"), 1 << 40),
        "dlTotal": whole(info.get("dl_info_data")),
        "upTotal": whole(info.get("up_info_data")),
        "dlLimit": whole(info.get("dl_rate_limit"), 1 << 40),
        "upLimit": whole(info.get("up_rate_limit"), 1 << 40),
        "dht": whole(info.get("dht_nodes"), 1 << 24),
        "connection": connection if connection in CONNECTION else "",
    }


# --------------------------------------------------------------- commands

def failure(exc):
    return {"ok": False, "problem": exc.kind, "error": str(exc)}


def cmd_status(port, args):
    if args:
        return {"ok": False, "error": "status takes no arguments"}
    out = {"ok": True, "webuiPort": port, "reachable": False, "running": True, "problem": "", "error": ""}
    try:
        transfer = shape_transfer(get_json(port, "/api/v2/transfer/info"))
        prefs, free = shape_prefs(get_json(port, "/api/v2/app/preferences"))
        counts, torrents, done = summarize(get_json(port, "/api/v2/torrents/info", TORRENTS_MAX), int(time.time()))
        version = get_text(port, "/api/v2/app/version")
    except ApiError as exc:
        out["problem"] = exc.kind
        out["error"] = str(exc)
        if exc.kind == "refused":
            out["running"] = qbittorrent_running()
            out["problem"] = "webui-off" if out["running"] else "not-running"
        return out
    out.update({
        "reachable": True,
        "version": version if VERSION_RE.fullmatch(version) else "",
        "transfer": transfer,
        "prefs": prefs,
        "free": free,
        "counts": counts,
        "torrents": torrents,
        "done": done,
    })
    return out


def switch(port, args, start):
    verb = "start" if start else "stop"
    if len(args) != 1 or not (args[0] == "all" or HASH_RE.fullmatch(args[0])):
        return {"ok": False, "error": verb + " takes one torrent hash or all"}
    try:
        try:
            post(port, "/api/v2/torrents/" + verb, {"hashes": args[0]})
        except ApiError as exc:
            if exc.kind != "missing":
                raise
            # qBittorrent 4 calls them pause and resume.
            post(port, "/api/v2/torrents/" + ("resume" if start else "pause"), {"hashes": args[0]})
    except ApiError as exc:
        return failure(exc)
    every = args[0] == "all"
    if start:
        return {"ok": True, "message": "Started every torrent" if every else "Started"}
    return {"ok": True, "message": "Stopped every torrent" if every else "Stopped"}


def cmd_start(port, args):
    return switch(port, args, True)


def cmd_stop(port, args):
    return switch(port, args, False)


def cmd_reannounce(port, args):
    if args:
        return {"ok": False, "error": "reannounce takes no arguments"}
    try:
        post(port, "/api/v2/torrents/reannounce", {"hashes": "all"})
    except ApiError as exc:
        return failure(exc)
    return {"ok": True, "message": "Every tracker was asked again"}


def cmd_listen_port(port, args):
    if len(args) != 1 or not PORT_RE.fullmatch(args[0]) or int(args[0]) > 65535:
        return {"ok": False, "error": "listen-port takes a port from 1 to 65535"}
    want = int(args[0])
    try:
        post(port, "/api/v2/app/setPreferences",
             {"json": json.dumps({"listen_port": want, "random_port": False})})
        prefs, _free = shape_prefs(get_json(port, "/api/v2/app/preferences"))
        if prefs["listenPort"] != want:
            return {"ok": False, "error": "qBittorrent kept port %d." % prefs["listenPort"]}
        post(port, "/api/v2/torrents/reannounce", {"hashes": "all"})
    except ApiError as exc:
        return failure(exc)
    return {"ok": True, "port": want, "message": "Listening on port %d; the trackers were told" % want}


COMMANDS = {
    "status": cmd_status,
    "start": cmd_start,
    "stop": cmd_stop,
    "reannounce": cmd_reannounce,
    "listen-port": cmd_listen_port,
}


def main(argv):
    port = DEFAULT_WEBUI_PORT
    if len(argv) >= 2 and argv[0] == "--webui-port":
        if not PORT_RE.fullmatch(argv[1]) or int(argv[1]) > 65535:
            sys.stdout.write(json.dumps({"ok": False, "error": "--webui-port takes 1 to 65535"}) + "\n")
            return 2
        port = int(argv[1])
        argv = argv[2:]
    if len(argv) < 1 or argv[0] not in COMMANDS:
        sys.stdout.write(json.dumps({"ok": False, "error": "usage: qbt.py [--webui-port N] " + "|".join(COMMANDS)}) + "\n")
        return 2
    result = COMMANDS[argv[0]](port, argv[1:])
    sys.stdout.write(json.dumps(result, separators=(",", ":"), ensure_ascii=True) + "\n")
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
