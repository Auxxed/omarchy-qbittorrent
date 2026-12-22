#!/usr/bin/python3 -I
"""qBittorrent bridge for the bar widget. Standard library only."""

import errno
import heapq
import http.client
import ipaddress
import json
import math
import os
import re
import socket
import stat
import sys
import time
import urllib.parse

sys.dont_write_bytecode = True

HOST = "127.0.0.1"
DEFAULT_WEBUI_PORT = 8080
CONNECT_TIMEOUT = 2.0
REQUEST_DEADLINE = 8.0
SMALL_MAX = 1 << 20
TORRENTS_MAX = 48 << 20
CREDENTIALS_MAX = 4096
COOKIE_MAX = 512
MAX_TORRENTS = 50000
LIST_MAX = 150
DONE_WINDOW = 900
DONE_MAX = 20
MAX_ETA = 8640000

HASH_RE = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
STATE_RE = re.compile(r"[A-Za-z]{1,24}")
PORT_RE = re.compile(r"[1-9][0-9]{0,4}")
VERSION_RE = re.compile(r"v?[0-9]{1,3}(?:\.[0-9]{1,4}){1,3}[A-Za-z0-9.+-]{0,20}")
SID_RE = re.compile(r"[A-Za-z0-9!#$%&'()*+\-./:<=>?@\[\]^_`{|}~]{1,256}")
# "SID" up to qBittorrent 5.1, "QBT_SID_<Web UI port>" from 5.2.
COOKIE_NAME_RE = re.compile(r"(?:QBT_)?SID(?:_[0-9]{1,5})?")
WRONG_LOGIN = ("qBittorrent rejected the Web UI username or password in ~/.config/omarchy/qbittorrent.env. "
               "It is not tried again until that file is saved (repeating it gets this computer banned).")
CONNECTION = frozenset(("connected", "firewalled", "disconnected"))
CONTROLS = re.compile(r"[\x00-\x1f\x7f-\x9f\u061c\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff<>&]")

KINDS = {
    "error": "error", "missingFiles": "error",
    "checkingDL": "checking", "checkingUP": "checking", "checkingResumeData": "checking",
    "moving": "checking", "allocating": "checking",
    "downloading": "downloading", "forcedDL": "downloading", "metaDL": "downloading", "forcedMetaDL": "downloading",
    "stalledDL": "stalled", "queuedDL": "queued",
    "uploading": "seeding", "forcedUP": "seeding", "stalledUP": "seeding", "queuedUP": "seeding",
    "stoppedDL": "stopped", "pausedDL": "stopped",
    "stoppedUP": "done", "pausedUP": "done",
}
RANK = {"error": 0, "downloading": 1, "stalled": 2, "checking": 3, "queued": 4,
        "seeding": 5, "stopped": 6, "done": 8, "other": 9}
COUNT_BUCKET = {
    "downloading": "downloading", "stalled": "downloading", "queued": "downloading",
    "seeding": "seeding", "stopped": "stopped", "done": "stopped",
    "checking": "checking", "error": "error",
}
PROBLEMS = {
    "refused": "Nothing answers on 127.0.0.1:{port}.",
    "auth": "qBittorrent's Web UI requires login. Save QBT_USERNAME and QBT_PASSWORD in ~/.config/omarchy/qbittorrent.env (chmod 600).",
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


def credentials_path():
    explicit = os.environ.get("QBT_CREDENTIALS_FILE", "")
    if explicit:
        if not os.path.isabs(explicit):
            raise ApiError("auth", "QBT_CREDENTIALS_FILE must be an absolute path.")
        return explicit, True
    cfg = os.environ.get("XDG_CONFIG_HOME", "")
    if not cfg or not os.path.isabs(cfg):
        home = os.environ.get("HOME", "")
        if not home or not os.path.isabs(home):
            return "", False
        cfg = os.path.join(home, ".config")
    return os.path.join(cfg, "omarchy", "qbittorrent.env"), False


def _read_private_file(path, limit):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ApiError("auth", "The qBittorrent credentials file must be a regular file.")
        if st.st_uid != os.getuid():
            raise ApiError("auth", "The qBittorrent credentials file must be owned by your user.")
        if (st.st_mode & 0o077) != 0:
            raise ApiError("auth", "The qBittorrent credentials file is readable by others. Run: chmod 600 ~/.config/omarchy/qbittorrent.env")
        buf = bytearray()
        while len(buf) <= limit:
            chunk = os.read(fd, limit + 1 - len(buf))
            if not chunk:
                break
            buf += chunk
        if len(buf) > limit:
            raise ApiError("auth", "The qBittorrent credentials file is too large.")
        return bytes(buf)
    finally:
        os.close(fd)


def load_credentials():
    path, explicit = credentials_path()
    if not path:
        return None
    try:
        raw = _read_private_file(path, CREDENTIALS_MAX)
    except FileNotFoundError:
        if explicit:
            raise ApiError("auth", "The configured qBittorrent credentials file was not found.")
        return None
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise ApiError("auth", "Refusing to read qBittorrent credentials from a symbolic link.")
        raise ApiError("auth", "Could not open the qBittorrent credentials file.")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ApiError("auth", "The qBittorrent credentials file must be valid UTF-8.")
    creds = {}
    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "=" not in raw_line:
            raise ApiError("auth", "Invalid line in the qBittorrent credentials file (expected KEY=VALUE).")
        key, val = raw_line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[7:].strip()
        val = val.rstrip("\r\n")
        if key in ("QBT_USERNAME", "QBT_PASSWORD"):
            creds[key] = val
    user = creds.get("QBT_USERNAME", "")
    pw = creds.get("QBT_PASSWORD", "")
    if not user or not pw or "\x00" in user or "\x00" in pw:
        raise ApiError("auth", "Set both QBT_USERNAME and QBT_PASSWORD in ~/.config/omarchy/qbittorrent.env.")
    return user, pw


def _runtime_cache_paths(port):
    rdir = os.environ.get("XDG_RUNTIME_DIR", "")
    if not rdir or not os.path.isabs(rdir):
        return "", ""
    try:
        st = os.lstat(rdir)
    except OSError:
        return "", ""
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or (st.st_mode & 0o077) != 0:
        return "", ""
    cdir = os.path.join(rdir, "auxxed.qbittorrent")
    return cdir, os.path.join(cdir, f"sid-{port}")


def load_cached_session(port):
    cdir, path = _runtime_cache_paths(port)
    if not path:
        return ""
    try:
        st = os.lstat(cdir)
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or (st.st_mode & 0o077) != 0:
            return ""
        raw = _read_private_file(path, COOKIE_MAX)
        cookie = raw.decode("ascii").strip()
    except (OSError, ApiError, UnicodeDecodeError):
        return ""
    return cookie if _valid_cookie(cookie) else ""


def _valid_cookie(cookie):
    name, eq, value = cookie.partition("=")
    return bool(eq and COOKIE_NAME_RE.fullmatch(name) and SID_RE.fullmatch(value))


def save_cached_session(port, cookie):
    if not _valid_cookie(cookie):
        return
    cdir, path = _runtime_cache_paths(port)
    if not path:
        return
    _write_runtime(cdir, path, cookie)


def _write_runtime(cdir, path, text):
    tmp = ""
    try:
        os.makedirs(cdir, mode=0o700, exist_ok=True)
        st = os.lstat(cdir)
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or (st.st_mode & 0o077) != 0:
            return
        tmp = os.path.join(cdir, f".tmp-{os.getpid()}-{os.urandom(4).hex()}")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            os.write(fd, (text + "\n").encode("ascii"))
        finally:
            os.close(fd)
        os.replace(tmp, path)
        tmp = ""
    except OSError:
        pass
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def _credentials_stamp():
    """Which version of the credentials file this is; says nothing of what is in it."""
    try:
        path, _explicit = credentials_path()
        st = os.lstat(path)
    except (OSError, ApiError):
        return ""
    return f"{st.st_ino}.{st.st_size}.{st.st_mtime_ns}.{st.st_ctime_ns}"


def _refused_path(port):
    cdir, _path = _runtime_cache_paths(port)
    return (cdir, os.path.join(cdir, f"refused-{port}")) if cdir else ("", "")


def login_was_refused(port):
    """True when qBittorrent already turned down the credentials file as it
    is now. qBittorrent bans an address for an hour after five failures."""
    _cdir, path = _refused_path(port)
    if not path:
        return False
    try:
        stamp = _read_private_file(path, COOKIE_MAX).decode("ascii").strip()
    except (OSError, ApiError, UnicodeDecodeError):
        return False
    return bool(stamp) and stamp == _credentials_stamp()


def note_refused_login(port):
    cdir, path = _refused_path(port)
    stamp = _credentials_stamp()
    if path and stamp:
        _write_runtime(cdir, path, stamp)


def clear_refused_login(port):
    _cdir, path = _refused_path(port)
    if path:
        try:
            os.unlink(path)
        except OSError:
            pass


def clear_cached_session(port):
    _cdir, path = _runtime_cache_paths(port)
    if path:
        try:
            os.unlink(path)
        except OSError:
            pass


def _extract_session(set_cookies):
    """The session cookie as "name=value", or ""."""
    for header in set_cookies:
        first = header.split(";", 1)[0].strip()
        if "=" not in first:
            continue
        name, value = first.split("=", 1)
        name = name.strip()
        if COOKIE_NAME_RE.fullmatch(name):
            value = value.strip()
            if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
                value = value[1:-1]
            if SID_RE.fullmatch(value):
                return f"{name}={value}"
    return ""


def _remaining(deadline):
    rem = deadline - time.monotonic()
    if rem <= 0.001:
        raise ApiError("timeout")
    return rem


def _http_call(port, method, path, form=None, limit=SMALL_MAX, cookie="", deadline=None):
    if deadline is None:
        deadline = time.monotonic() + REQUEST_DEADLINE
    origin = f"http://{HOST}:{port}"
    headers = {
        "Host": f"{HOST}:{port}", "Accept": "application/json, text/plain;q=0.9",
        "Connection": "close", "User-Agent": "auxxed.qbittorrent",
        "Origin": origin, "Referer": origin + "/",
    }
    if cookie:
        headers["Cookie"] = cookie
    body = None
    if form is not None:
        body = urllib.parse.urlencode(form).encode("ascii")
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    rem = _remaining(deadline)
    conn = http.client.HTTPConnection(HOST, port, timeout=min(CONNECT_TIMEOUT, rem))
    try:
        try:
            conn.request(method, path, body=body, headers=headers)
            rem = _remaining(deadline)
            if conn.sock is not None:
                conn.sock.settimeout(rem)
            resp = conn.getresponse()
            _remaining(deadline)
            declared = resp.getheader("Content-Length", "")
            if declared.isdigit() and int(declared) > limit:
                raise ApiError("too-big")
            data = bytearray()
            while True:
                rem = _remaining(deadline)
                if conn.sock is not None:
                    conn.sock.settimeout(rem)
                chunk = resp.read1(min(65536, limit + 1 - len(data)))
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
        set_cookies = resp.headers.get_all("Set-Cookie", [])
    finally:
        conn.close()
    return status, bytes(data), set_cookies


def _no_constants(name):
    raise ValueError("not a finite number: " + name)


class Client:
    """Loopback qBittorrent Web UI client with cookie auth and a shared monotonic deadline."""

    def __init__(self, port, deadline=None):
        self.port = port
        self.deadline = (time.monotonic() + REQUEST_DEADLINE) if deadline is None else deadline
        self._creds_loaded = False
        self._creds = None
        self._session = ""

    def _credentials(self):
        if not self._creds_loaded:
            self._creds = load_credentials()
            self._creds_loaded = True
        return self._creds

    def _login(self):
        creds = self._credentials()
        if creds is None:
            return False
        user, pw = creds
        if login_was_refused(self.port):
            raise ApiError("auth", WRONG_LOGIN)
        status, data, set_cookies = _http_call(
            self.port, "POST", "/api/v2/auth/login",
            form={"username": user, "password": pw},
            limit=4096, deadline=self.deadline,
        )
        if status == 403:
            raise ApiError("auth", "qBittorrent blocked Web UI login (too many failed attempts).")
        # qBittorrent 5.2 and later answer 204 or 401; older ones 200 with
        # "Ok." or "Fails.".
        if status == 401 or (status == 200 and data.strip() == b"Fails."):
            note_refused_login(self.port)
            raise ApiError("auth", WRONG_LOGIN)
        if status not in (200, 204):
            raise ApiError("error", f"qBittorrent's Web UI answered HTTP {status} during login.")
        if status == 200 and data.strip() != b"Ok.":
            raise ApiError("error", "qBittorrent's Web UI did not answer the login properly.")
        session = _extract_session(set_cookies)
        if not session:
            raise ApiError("auth", "qBittorrent login succeeded without returning a session cookie.")
        self._session = session
        clear_refused_login(self.port)
        save_cached_session(self.port, session)
        return True

    def _ensure_session(self):
        if self._credentials() is None:
            return False
        if self._session:
            return False
        cached = load_cached_session(self.port)
        if cached:
            self._session = cached
            return False
        return self._login()

    def request(self, method, path, form=None, limit=SMALL_MAX):
        just_logged_in = self._ensure_session()
        status, data, _ = _http_call(
            self.port, method, path, form=form, limit=limit,
            cookie=self._session, deadline=self.deadline,
        )
        if status == 403 and self._credentials() is not None and not just_logged_in:
            self._session = ""
            clear_cached_session(self.port)
            self._login()
            status, data, _ = _http_call(
                self.port, method, path, form=form, limit=limit,
                cookie=self._session, deadline=self.deadline,
            )
        if status in (401, 403, 404):
            raise ApiError({403: "auth", 401: "rejected", 404: "missing"}[status])
        if status not in (200, 204):
            raise ApiError("error", f"qBittorrent's Web UI answered HTTP {status}.")
        return data

    def get_json(self, path, limit=SMALL_MAX):
        raw = self.request("GET", path, limit=limit)
        try:
            return json.loads(raw.decode("utf-8"), parse_constant=_no_constants)
        except (UnicodeDecodeError, ValueError, RecursionError):
            raise ApiError("error", "qBittorrent's answer was not JSON.")

    def get_text(self, path, limit=4096):
        return self.request("GET", path, limit=limit).decode("utf-8", "replace").strip()

    def post(self, path, form):
        self.request("POST", path, form=form)


def request(port, method, path, form=None, limit=SMALL_MAX, deadline=None):
    return Client(port, deadline=deadline).request(method, path, form=form, limit=limit)


def get_json(port, path, limit=SMALL_MAX, deadline=None):
    return Client(port, deadline=deadline).get_json(path, limit=limit)


def get_text(port, path, limit=4096, deadline=None):
    return Client(port, deadline=deadline).get_text(path, limit=limit)


def post(port, path, form, deadline=None):
    Client(port, deadline=deadline).post(path, form)


def qbittorrent_running():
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
                fd = os.open(f"/proc/{entry.name}/comm", os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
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
        return st.f_bavail * st.f_frsize
    except (OSError, ValueError):
        return -1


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
    return {
        "hash": h, "name": clean(raw.get("name"), 200) or h[:12], "state": state,
        "kind": KINDS.get(state, "other"),
        "progress": round(float(number(raw.get("progress"), 0, 1, 0)), 4),
        "dl": whole(raw.get("dlspeed"), 1 << 40), "up": whole(raw.get("upspeed"), 1 << 40),
        "eta": eta if 0 <= eta < MAX_ETA else -1,
        "size": whole(raw.get("size")), "left": whole(raw.get("amount_left")),
        "ratio": round(float(number(raw.get("ratio"), 0, 1e6, 0)), 2),
        "seeds": whole(raw.get("num_seeds"), 1 << 24), "peers": whole(raw.get("num_leechs"), 1 << 24),
        "added": whole(raw.get("added_on"), 1 << 40), "completed": whole(raw.get("completion_on"), 1 << 40),
    }


def order(t):
    rank = 7 if (t["kind"] == "seeding" and t["up"] <= 0) else RANK.get(t["kind"], 9)
    speed = t["dl"] if t["kind"] in ("downloading", "stalled") else t["up"]
    return (rank, -speed, -t["progress"] if rank <= 4 else 0, -t["added"], t["hash"])


def summarize(raw_list, now):
    """Single-pass bounded top-K selection: shapes only the top LIST_MAX torrents and recent done entries."""
    if not isinstance(raw_list, list):
        raise ApiError("error", "qBittorrent's torrent list was not a list.")
    if len(raw_list) > MAX_TORRENTS:
        raise ApiError("too-big", f"qBittorrent lists more than {MAX_TORRENTS} torrents.")
    counts = dict.fromkeys(("total", "downloading", "seeding", "stopped", "checking", "error", "active", "incomplete"), 0)
    lo_done, hi_done = now - DONE_WINDOW, now + 60
    # Min-heap of (-negated_key) via two-step: keep lightweight (sort_key, raw) candidates and top-K with nsmallest
    candidates = []
    done = []
    hash_match = HASH_RE.fullmatch
    kinds_get, rank_get, bucket_get = KINDS.get, RANK.get, COUNT_BUCKET.get
    for raw in raw_list:
        if not isinstance(raw, dict):
            continue
        h = raw.get("hash")
        if not isinstance(h, str) or not hash_match(h):
            continue
        state = raw.get("state")
        kind = kinds_get(state, "other") if isinstance(state, str) else "other"
        dl = whole(raw.get("dlspeed"), 1 << 40)
        up = whole(raw.get("upspeed"), 1 << 40)
        prog = round(float(number(raw.get("progress"), 0, 1, 0)), 4)
        counts["total"] += 1
        if b := bucket_get(kind):
            counts[b] += 1
        if dl > 0 or up > 0:
            counts["active"] += 1
        if prog < 1 and kind != "done":
            counts["incomplete"] += 1
        rank = 7 if (kind == "seeding" and up <= 0) else rank_get(kind, 9)
        speed = dl if kind in ("downloading", "stalled") else up
        added = whole(raw.get("added_on"), 1 << 40)
        candidates.append(((rank, -speed, -prog if rank <= 4 else 0, -added, h), raw))
        if prog >= 1:
            comp = whole(raw.get("completion_on"), 1 << 40)
            if lo_done <= comp <= hi_done:
                done.append({"hash": h, "name": clean(raw.get("name"), 200) or h[:12], "completed": comp})
    top_raw = heapq.nsmallest(LIST_MAX, candidates, key=lambda x: x[0]) if len(candidates) > LIST_MAX else sorted(candidates, key=lambda x: x[0])
    torrents = [shape(raw) for _, raw in top_raw]
    done.sort(key=lambda d: -d["completed"])
    return counts, torrents, done[:DONE_MAX]


def shape_prefs(prefs):
    if not isinstance(prefs, dict):
        raise ApiError("error", "qBittorrent's preferences were not an object.")
    addr = prefs.get("current_interface_address")
    try:
        addr = str(ipaddress.ip_address(addr)) if isinstance(addr, str) and addr else ""
    except ValueError:
        addr = ""
    return {
        "listenPort": int(number(prefs.get("listen_port"), 0, 65535, 0)),
        "randomPort": prefs.get("random_port") is True,
        "upnp": prefs.get("upnp") is True,
        "iface": clean(prefs.get("current_network_interface"), 32),
        "ifaceAddress": addr,
    }, free_space(prefs.get("save_path"))


def shape_transfer(info):
    if not isinstance(info, dict):
        raise ApiError("error", "qBittorrent's transfer info was not an object.")
    conn = info.get("connection_status")
    return {
        "dl": whole(info.get("dl_info_speed"), 1 << 40), "up": whole(info.get("up_info_speed"), 1 << 40),
        "dlTotal": whole(info.get("dl_info_data")), "upTotal": whole(info.get("up_info_data")),
        "dlLimit": whole(info.get("dl_rate_limit"), 1 << 40), "upLimit": whole(info.get("up_rate_limit"), 1 << 40),
        "dht": whole(info.get("dht_nodes"), 1 << 24), "connection": conn if conn in CONNECTION else "",
    }


def failure(exc):
    return {"ok": False, "problem": exc.kind, "error": str(exc)}


def cmd_status(port, args):
    if args:
        return {"ok": False, "error": "status takes no arguments"}
    out = {"ok": True, "webuiPort": port, "reachable": False, "running": True, "problem": "", "error": ""}
    client = Client(port)
    try:
        transfer = shape_transfer(client.get_json("/api/v2/transfer/info"))
        prefs, free = shape_prefs(client.get_json("/api/v2/app/preferences"))
        counts, torrents, done = summarize(client.get_json("/api/v2/torrents/info", TORRENTS_MAX), int(time.time()))
        version = client.get_text("/api/v2/app/version")
    except ApiError as exc:
        out["problem"], out["error"] = exc.kind, str(exc)
        if exc.kind == "refused":
            out["running"] = qbittorrent_running()
            out["problem"] = "webui-off" if out["running"] else "not-running"
        return out
    out.update({"reachable": True, "version": version if VERSION_RE.fullmatch(version) else "",
                "transfer": transfer, "prefs": prefs, "free": free, "counts": counts, "torrents": torrents, "done": done})
    return out


def switch(port, args, start):
    verb = "start" if start else "stop"
    if len(args) != 1 or not (args[0] == "all" or HASH_RE.fullmatch(args[0])):
        return {"ok": False, "error": verb + " takes one torrent hash or all"}
    client = Client(port)
    try:
        try:
            client.post("/api/v2/torrents/" + verb, {"hashes": args[0]})
        except ApiError as exc:
            if exc.kind != "missing":
                raise
            client.post("/api/v2/torrents/" + ("resume" if start else "pause"), {"hashes": args[0]})
    except ApiError as exc:
        return failure(exc)
    every = args[0] == "all"
    label = "Started" if start else "Stopped"
    return {"ok": True, "message": f"{label} every torrent" if every else label}


def cmd_start(port, args): return switch(port, args, True)
def cmd_stop(port, args): return switch(port, args, False)


def cmd_reannounce(port, args):
    if args:
        return {"ok": False, "error": "reannounce takes no arguments"}
    client = Client(port)
    try:
        client.post("/api/v2/torrents/reannounce", {"hashes": "all"})
    except ApiError as exc:
        return failure(exc)
    return {"ok": True, "message": "Every tracker was asked again"}


def cmd_listen_port(port, args):
    if len(args) != 1 or not PORT_RE.fullmatch(args[0]) or int(args[0]) > 65535:
        return {"ok": False, "error": "listen-port takes a port from 1 to 65535"}
    want = int(args[0])
    client = Client(port)
    try:
        client.post("/api/v2/app/setPreferences", {"json": json.dumps({"listen_port": want, "random_port": False})})
        prefs, _ = shape_prefs(client.get_json("/api/v2/app/preferences"))
        if prefs["listenPort"] != want:
            return {"ok": False, "error": f"qBittorrent kept port {prefs['listenPort']}."}
        client.post("/api/v2/torrents/reannounce", {"hashes": "all"})
    except ApiError as exc:
        return failure(exc)
    return {"ok": True, "port": want, "message": f"Listening on port {want}; the trackers were told"}


COMMANDS = {"status": cmd_status, "start": cmd_start, "stop": cmd_stop,
            "reannounce": cmd_reannounce, "listen-port": cmd_listen_port}


def main(argv):
    port = DEFAULT_WEBUI_PORT
    if len(argv) >= 2 and argv[0] == "--webui-port":
        if not PORT_RE.fullmatch(argv[1]) or int(argv[1]) > 65535:
            sys.stdout.write(json.dumps({"ok": False, "error": "--webui-port takes 1 to 65535"}) + "\n")
            return 2
        port, argv = int(argv[1]), argv[2:]
    if not argv or argv[0] not in COMMANDS:
        sys.stdout.write(json.dumps({"ok": False, "error": "usage: qbt.py [--webui-port N] " + "|".join(COMMANDS)}) + "\n")
        return 2
    result = COMMANDS[argv[0]](port, argv[1:])
    sys.stdout.write(json.dumps(result, separators=(",", ":"), ensure_ascii=True) + "\n")
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
