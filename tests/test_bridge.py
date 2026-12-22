#!/usr/bin/python3 -I
"""Unit tests for bridge/qbt.py. A fake qBittorrent Web UI on 127.0.0.1
stands in for the real one; nothing here touches qBittorrent.

    python3 -I tests/test_bridge.py
"""

import http.server
import importlib.util
import json
import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse

# The shell reloads the plugin whenever its folder changes.
sys.dont_write_bytecode = True

ROOT = pathlib.Path(__file__).resolve().parents[1]
BRIDGE = ROOT / "bridge" / "qbt.py"


def load():
    spec = importlib.util.spec_from_file_location("qbittorrent_bridge", BRIDGE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


qbt = load()

H1, H2, H3, H4, H5 = ("1" * 40, "2" * 40, "3" * 40, "4" * 40, "5" * 64)


def raw(h, name, state, progress, dlspeed=0, upspeed=0, eta=8640000, completion_on=-1, added_on=1000, **extra):
    t = {"hash": h, "name": name, "state": state, "progress": progress, "dlspeed": dlspeed, "upspeed": upspeed,
         "eta": eta, "size": 1000000, "amount_left": int(1000000 * (1 - progress)), "ratio": 0.5,
         "num_seeds": 4, "num_leechs": 2, "added_on": added_on, "completion_on": completion_on}
    t.update(extra)
    return t


class Fake:
    """What the fake Web UI answers, and what it was asked."""

    def __init__(self):
        now = int(time.time())
        self.transfer = {"dl_info_speed": 3200000, "up_info_speed": 41000, "dl_info_data": 9000000000,
                         "up_info_data": 200000000, "dl_rate_limit": 0, "up_rate_limit": 30720,
                         "dht_nodes": 312, "connection_status": "connected"}
        self.prefs = {"listen_port": 46611, "random_port": False, "upnp": False,
                      "current_network_interface": "proton0", "current_interface_address": "",
                      "save_path": "/"}
        self.torrents = [
            raw(H1, "Seeding idle", "stalledUP", 1, completion_on=now - 86400),
            raw(H2, "Downloading", "downloading", 0.42, dlspeed=3200000, eta=250),
            raw(H3, "Just finished", "uploading", 1, upspeed=1000, completion_on=now - 30),
            raw(H4, "Broken <b>", "missingFiles", 0.1),
            raw(H5, "Stopped v2", "stoppedDL", 0.3),
        ]
        self.version = "v5.2.4"
        self.status = {}          # path -> HTTP status to answer instead
        self.missing = set()      # paths that answer 404
        self.body = {}            # path -> raw bytes to answer instead
        self.delay = 0
        self.posts = []
        self.headers = []
        self.require_auth = False
        self.expected_user = "admin"
        self.expected_pass = "secret=pass"
        self.valid_sids = set()
        self.next_sid = 1
        self.login_status = 200
        self.login_body = None
        self.login_cookie = None
        self.login_calls = 0
        self.expire_on_path = set()
        self.modern = False       # qBittorrent 5.2+: 204/401 on login, cookie QBT_SID_<port>


class Handler(http.server.BaseHTTPRequestHandler):
    fake = None

    def log_message(self, *args):
        pass

    def answer(self, code, data, ctype="application/json", extra_headers=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        for k, v in (extra_headers or ()):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _cookie_name(self):
        return f"QBT_SID_{self.server.server_address[1]}" if self.fake.modern else "SID"

    def _has_valid_sid(self):
        prefix = self._cookie_name() + "="
        cookie = self.headers.get("Cookie", "")
        for part in cookie.split(";"):
            part = part.strip()
            if part.startswith(prefix) and part[len(prefix):] in self.fake.valid_sids:
                return True
        return False

    def route(self, method):
        fake = self.fake
        path = urllib.parse.urlsplit(self.path).path
        fake.headers.append(dict(self.headers))
        if fake.delay:
            time.sleep(fake.delay)
        if path == "/api/v2/auth/login" and method == "POST":
            fake.login_calls += 1
            length = int(self.headers.get("Content-Length", "0"))
            form = urllib.parse.parse_qs(self.rfile.read(length).decode())
            user = form.get("username", [""])[0]
            pw = form.get("password", [""])[0]
            if fake.login_status != 200:
                return self.answer(fake.login_status, b"Forbidden", "text/plain")
            if fake.login_body is not None:
                extra = [("Set-Cookie", fake.login_cookie)] if fake.login_cookie else []
                return self.answer(200, fake.login_body, "text/plain", extra)
            if user == fake.expected_user and pw == fake.expected_pass:
                sid = f"sid-token-{fake.next_sid}"
                fake.next_sid += 1
                fake.valid_sids.add(sid)
                cookie = fake.login_cookie if fake.login_cookie is not None else f"{self._cookie_name()}={sid}; HttpOnly; path=/; SameSite=Strict"
                extra = [("Set-Cookie", cookie)] if cookie else []
                if fake.modern:
                    return self.answer(204, b"", "text/plain", extra)
                return self.answer(200, b"Ok.", "text/plain", extra)
            if fake.modern:
                return self.answer(401, b"Unauthorized", "text/plain")
            return self.answer(200, b"Fails.", "text/plain")
        if fake.require_auth:
            if path in fake.expire_on_path:
                fake.expire_on_path.remove(path)
                fake.valid_sids.clear()
            if not self._has_valid_sid():
                return self.answer(403, b"Forbidden", "text/plain")
        if path in fake.status:
            return self.answer(fake.status[path], b"Forbidden", "text/plain")
        if path in fake.missing:
            return self.answer(404, b"Not Found", "text/plain")
        if path in fake.body:
            return self.answer(200, fake.body[path])
        if method == "POST":
            length = int(self.headers.get("Content-Length", "0"))
            form = urllib.parse.parse_qs(self.rfile.read(length).decode())
            fake.posts.append((path, {k: v[0] for k, v in form.items()}))
            if path == "/api/v2/app/setPreferences":
                fake.prefs.update(json.loads(form["json"][0]))
            return self.answer(200, b"", "text/plain")
        if path == "/api/v2/transfer/info":
            return self.answer(200, json.dumps(fake.transfer).encode())
        if path == "/api/v2/app/preferences":
            return self.answer(200, json.dumps(fake.prefs).encode())
        if path == "/api/v2/torrents/info":
            return self.answer(200, json.dumps(fake.torrents).encode())
        if path == "/api/v2/app/version":
            return self.answer(200, fake.version.encode(), "text/plain")
        return self.answer(404, b"Not Found", "text/plain")

    def do_GET(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class BridgeCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg_dir = pathlib.Path(self.tmp.name) / "config"
        self.run_dir = pathlib.Path(self.tmp.name) / "run"
        self.cfg_dir.mkdir(mode=0o700)
        self.run_dir.mkdir(mode=0o700)
        self.fake = Fake()
        handler = type("H", (Handler,), {"fake": self.fake})
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def env(self, extra=None):
        e = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": self.tmp.name,
            "XDG_CONFIG_HOME": str(self.cfg_dir),
            "XDG_RUNTIME_DIR": str(self.run_dir),
        }
        if extra:
            e.update(extra)
        return e

    def write_creds(self, content, mode=0o600, path=None):
        target = pathlib.Path(path) if path else (self.cfg_dir / "omarchy" / "qbittorrent.env")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        os.chmod(target, mode)
        return target

    def run_bridge(self, *args, port=None, extra_env=None):
        argv = [sys.executable, "-I", "-S", str(BRIDGE), "--webui-port", str(port or self.port)] + list(args)
        proc = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env(extra_env), timeout=30, check=False)
        self.assertEqual(proc.stderr, b"", proc.stderr.decode())
        lines = proc.stdout.decode().splitlines()
        self.assertEqual(len(lines), 1, proc.stdout)
        return proc.returncode, json.loads(lines[0])


class Status(BridgeCase):
    def test_status_reads_everything(self):
        code, out = self.run_bridge("status")
        self.assertEqual(code, 0)
        self.assertTrue(out["reachable"])
        self.assertEqual(out["version"], "v5.2.4")
        self.assertEqual(out["transfer"]["dl"], 3200000)
        self.assertEqual(out["transfer"]["upLimit"], 30720)
        self.assertEqual(out["transfer"]["connection"], "connected")
        self.assertEqual(out["prefs"], {"listenPort": 46611, "randomPort": False, "upnp": False,
                                        "iface": "proton0", "ifaceAddress": ""})
        self.assertGreater(out["free"], 0)
        self.assertEqual(out["counts"], {"total": 5, "downloading": 1, "seeding": 2, "stopped": 1,
                                         "checking": 0, "error": 1, "active": 2, "incomplete": 3})

    def test_busiest_first(self):
        _code, out = self.run_bridge("status")
        self.assertEqual([t["hash"] for t in out["torrents"]], [H4, H2, H3, H5, H1])
        kinds = {t["hash"]: t["kind"] for t in out["torrents"]}
        self.assertEqual(kinds, {H1: "seeding", H2: "downloading", H3: "seeding", H4: "error", H5: "stopped"})

    def test_names_are_cleaned_and_eta_never_is_minus_one(self):
        _code, out = self.run_bridge("status")
        by = {t["hash"]: t for t in out["torrents"]}
        self.assertEqual(by[H4]["name"], "Broken b")
        self.assertEqual(by[H2]["eta"], 250)
        self.assertEqual(by[H1]["eta"], -1)
        self.assertEqual(by[H5]["completed"], 0)

    def test_recently_finished_only(self):
        _code, out = self.run_bridge("status")
        self.assertEqual([d["hash"] for d in out["done"]], [H3])

    def test_qbittorrent_4_state_names(self):
        self.fake.torrents = [raw(H1, "a", "pausedDL", 0.5), raw(H2, "b", "pausedUP", 1)]
        _code, out = self.run_bridge("status")
        self.assertEqual({t["hash"]: t["kind"] for t in out["torrents"]}, {H1: "stopped", H2: "done"})

    def test_hostile_torrent_fields_are_dropped_or_clamped(self):
        self.fake.torrents = [
            {"hash": "../../etc", "name": "x"},
            {"hash": "AB" * 20, "name": "upper-case hash"},
            "not an object",
            raw(H2, "\u202eevil<img src=http://127.0.0.1/>" + "x" * 500, "<script>", 9e99,
                dlspeed=-5, upspeed=True, eta=float(2 ** 70), ratio=None),
        ]
        _code, out = self.run_bridge("status")
        self.assertEqual(len(out["torrents"]), 1)
        t = out["torrents"][0]
        self.assertEqual(t["state"], "unknown")
        self.assertEqual(t["kind"], "other")
        self.assertEqual(t["progress"], 0)
        self.assertEqual((t["dl"], t["up"], t["eta"], t["ratio"]), (0, 0, -1, 0))
        self.assertLessEqual(len(t["name"]), 200)
        self.assertNotRegex(t["name"], "[<>&\u202e]")

    def test_non_finite_numbers_are_refused(self):
        self.fake.body["/api/v2/transfer/info"] = b'{"dl_info_speed": NaN}'
        _code, out = self.run_bridge("status")
        self.assertFalse(out["reachable"])
        self.assertEqual(out["problem"], "error")

    def test_odd_interface_and_address(self):
        self.fake.prefs["current_network_interface"] = "proton0<b>\u202e"
        self.fake.prefs["current_interface_address"] = "999.1.1.1"
        _code, out = self.run_bridge("status")
        self.assertEqual(out["prefs"]["iface"], "proton0b")
        self.assertEqual(out["prefs"]["ifaceAddress"], "")

    def test_list_is_capped(self):
        self.fake.torrents = [raw("%040x" % i, "t%d" % i, "stalledUP", 1) for i in range(400)]
        _code, out = self.run_bridge("status")
        self.assertEqual(len(out["torrents"]), qbt.LIST_MAX)
        self.assertEqual(out["counts"]["total"], 400)

    def test_password_wanted(self):
        self.fake.status["/api/v2/transfer/info"] = 403
        _code, out = self.run_bridge("status")
        self.assertFalse(out["reachable"])
        self.assertEqual(out["problem"], "auth")
        self.assertIn("qbittorrent.env", out["error"])
        self.assertIn("chmod 600", out["error"])
        self.assertNotIn("Bypass authentication", out["error"])

    def test_csrf_or_host_rejection(self):
        self.fake.status["/api/v2/transfer/info"] = 401
        _code, out = self.run_bridge("status")
        self.assertEqual(out["problem"], "rejected")

    def test_requests_name_the_host_they_were_sent_to(self):
        self.run_bridge("status")
        origin = "http://127.0.0.1:%d" % self.port
        for headers in self.fake.headers:
            self.assertEqual(headers.get("Host"), "127.0.0.1:%d" % self.port)
            self.assertEqual(headers.get("Origin"), origin)
            self.assertEqual(headers.get("Referer"), origin + "/")
            self.assertNotIn("Authorization", headers)
            self.assertNotIn("Cookie", headers)

    def test_unsupported_version_text(self):
        self.fake.version = "<html>"
        _code, out = self.run_bridge("status")
        self.assertEqual(out["version"], "")

    def test_huge_answer_is_refused(self):
        self.fake.body["/api/v2/app/preferences"] = b"[" + b"0," * (qbt.SMALL_MAX // 2) + b"0]"
        _code, out = self.run_bridge("status")
        self.assertFalse(out["reachable"])
        self.assertEqual(out["problem"], "too-big")


class Away(unittest.TestCase):
    def run_status(self, port):
        with tempfile.TemporaryDirectory() as tmp:
            env = {
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "HOME": tmp,
                "XDG_CONFIG_HOME": os.path.join(tmp, "config"),
                "XDG_RUNTIME_DIR": os.path.join(tmp, "run"),
            }
            argv = [sys.executable, "-I", "-S", str(BRIDGE), "--webui-port", str(port), "status"]
            proc = subprocess.run(argv, stdout=subprocess.PIPE, env=env, timeout=30, check=False)
            return json.loads(proc.stdout)

    def test_nothing_listening(self):
        out = self.run_status(free_port())
        self.assertTrue(out["ok"])
        self.assertFalse(out["reachable"])
        self.assertIn(out["problem"], ("webui-off", "not-running"))
        self.assertEqual(out["problem"] == "webui-off", out["running"])

    def test_refused_means_running_or_not(self):
        port = free_port()
        original = qbt.qbittorrent_running
        try:
            qbt.qbittorrent_running = lambda: False
            self.assertEqual(qbt.cmd_status(port, [])["problem"], "not-running")
            qbt.qbittorrent_running = lambda: True
            self.assertEqual(qbt.cmd_status(port, [])["problem"], "webui-off")
        finally:
            qbt.qbittorrent_running = original

    def test_silent_server_times_out(self):
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        try:
            started = time.monotonic()
            out = self.run_status(listener.getsockname()[1])
            self.assertLess(time.monotonic() - started, qbt.REQUEST_DEADLINE + 5)
            self.assertEqual(out["problem"], "timeout")
        finally:
            listener.close()


class Actions(BridgeCase):
    def test_stop_and_start_one(self):
        self.assertEqual(self.run_bridge("stop", H2)[1]["ok"], True)
        self.assertEqual(self.run_bridge("start", H5)[1]["ok"], True)
        self.assertEqual(self.fake.posts, [("/api/v2/torrents/stop", {"hashes": H2}),
                                           ("/api/v2/torrents/start", {"hashes": H5})])

    def test_stop_all(self):
        code, out = self.run_bridge("stop", "all")
        self.assertEqual((code, out["message"]), (0, "Stopped every torrent"))
        self.assertEqual(self.fake.posts, [("/api/v2/torrents/stop", {"hashes": "all"})])

    def test_qbittorrent_4_pause_and_resume(self):
        self.fake.missing = {"/api/v2/torrents/stop", "/api/v2/torrents/start"}
        self.run_bridge("stop", H2)
        self.run_bridge("start", "all")
        self.assertEqual(self.fake.posts, [("/api/v2/torrents/pause", {"hashes": H2}),
                                           ("/api/v2/torrents/resume", {"hashes": "all"})])

    def test_bad_targets_never_reach_qbittorrent(self):
        for target in ("", "ALL", "AB" * 20, H1 + "|" + H2, "--help", "1" * 39, "x" * 40):
            code, out = self.run_bridge("stop", target)
            self.assertEqual((code, out["ok"]), (1, False), target)
        code, _out = self.run_bridge("stop")
        self.assertEqual(code, 1)
        self.assertEqual(self.fake.posts, [])

    def test_reannounce(self):
        self.assertTrue(self.run_bridge("reannounce")[1]["ok"])
        self.assertEqual(self.fake.posts, [("/api/v2/torrents/reannounce", {"hashes": "all"})])

    def test_listen_port_sets_checks_and_reannounces(self):
        code, out = self.run_bridge("listen-port", "45406")
        self.assertEqual((code, out["port"]), (0, 45406))
        self.assertEqual(self.fake.prefs["listen_port"], 45406)
        self.assertIs(self.fake.prefs["random_port"], False)
        self.assertEqual([p[0] for p in self.fake.posts],
                         ["/api/v2/app/setPreferences", "/api/v2/torrents/reannounce"])
        self.assertEqual(json.loads(self.fake.posts[0][1]["json"]), {"listen_port": 45406, "random_port": False})

    def test_listen_port_that_does_not_stick(self):
        self.fake.body["/api/v2/app/preferences"] = json.dumps({"listen_port": 46611}).encode()
        code, out = self.run_bridge("listen-port", "45406")
        self.assertEqual((code, out["ok"]), (1, False))
        self.assertIn("kept port 46611", out["error"])
        self.assertEqual([p[0] for p in self.fake.posts], ["/api/v2/app/setPreferences"])

    def test_listen_port_validation(self):
        for value in ("0", "65536", "-1", "08080", "45406x", "", "1e3"):
            code, _out = self.run_bridge("listen-port", value)
            self.assertEqual(code, 1, value)
        self.assertEqual(self.fake.posts, [])

    def test_action_on_a_password_protected_ui(self):
        self.fake.status["/api/v2/torrents/stop"] = 403
        code, out = self.run_bridge("stop", "all")
        self.assertEqual((code, out["problem"]), (1, "auth"))


class Auth(BridgeCase):
    def setUp(self):
        super().setUp()
        self.fake.require_auth = True

    def test_login_cookie_and_runtime_cache_reuse(self):
        self.write_creds("# comment\nexport QBT_USERNAME=admin\nQBT_PASSWORD=secret=pass\n")
        code1, out1 = self.run_bridge("status")
        self.assertEqual(code1, 0)
        self.assertTrue(out1["reachable"])
        self.assertEqual(self.fake.login_calls, 1)
        # Verify cached SID file permissions in XDG_RUNTIME_DIR
        sid_file = self.run_dir / "auxxed.qbittorrent" / f"sid-{self.port}"
        self.assertTrue(sid_file.is_file())
        self.assertEqual(os.stat(sid_file).st_mode & 0o777, 0o600)
        # Second invocation reuses cached SID without logging in again
        code2, out2 = self.run_bridge("status")
        self.assertEqual(code2, 0)
        self.assertTrue(out2["reachable"])
        self.assertEqual(self.fake.login_calls, 1)
        # Every non-login request sent the SID cookie and never Authorization
        api_headers = self.fake.headers[1:]
        self.assertGreaterEqual(len(api_headers), 8)
        for h in api_headers:
            self.assertEqual(h.get("Cookie"), "SID=sid-token-1")
            self.assertNotIn("Authorization", h)

    def test_reauthenticates_when_cached_sid_expires(self):
        self.write_creds("QBT_USERNAME=admin\nQBT_PASSWORD=secret=pass\n")
        self.assertTrue(self.run_bridge("status")[1]["reachable"])
        self.assertEqual(self.fake.login_calls, 1)
        # Simulate qBittorrent restart invalidating previous SID
        self.fake.valid_sids.clear()
        code, out = self.run_bridge("status")
        self.assertEqual(code, 0)
        self.assertTrue(out["reachable"])
        self.assertEqual(self.fake.login_calls, 2)
        self.assertEqual(self.fake.headers[-1].get("Cookie"), "SID=sid-token-2")

    def test_reauthenticates_mid_status_on_403(self):
        self.write_creds("QBT_USERNAME=admin\nQBT_PASSWORD=secret=pass\n")
        self.fake.expire_on_path.add("/api/v2/app/preferences")
        code, out = self.run_bridge("status")
        self.assertEqual(code, 0)
        self.assertTrue(out["reachable"])
        self.assertEqual(self.fake.login_calls, 2)

    def test_authenticated_actions_work_and_reauth(self):
        self.write_creds("QBT_USERNAME=admin\nQBT_PASSWORD=secret=pass\n")
        code, out = self.run_bridge("stop", H2)
        self.assertEqual((code, out["ok"]), (0, True))
        self.assertEqual(self.fake.login_calls, 1)
        self.fake.valid_sids.clear()
        code2, out2 = self.run_bridge("listen-port", "45406")
        self.assertEqual((code2, out2["ok"], out2["port"]), (0, True, 45406))
        self.assertEqual(self.fake.login_calls, 2)

    def test_wrong_password_fails_without_leaking_secret(self):
        self.write_creds("QBT_USERNAME=admin\nQBT_PASSWORD=wrong-secret-xyz\n")
        _code, out = self.run_bridge("status")
        self.assertFalse(out["reachable"])
        self.assertEqual(out["problem"], "auth")
        raw_out = json.dumps(out)
        self.assertNotIn("wrong-secret-xyz", raw_out)
        self.assertNotIn("admin", raw_out)

    def test_login_rate_limited_403(self):
        self.write_creds("QBT_USERNAME=admin\nQBT_PASSWORD=secret=pass\n")
        self.fake.login_status = 403
        _code, out = self.run_bridge("status")
        self.assertFalse(out["reachable"])
        self.assertEqual(out["problem"], "auth")
        self.assertIn("blocked", out["error"].lower())

    def test_login_missing_or_invalid_sid_cookie_rejected(self):
        self.write_creds("QBT_USERNAME=admin\nQBT_PASSWORD=secret=pass\n")
        self.fake.login_cookie = ""
        _code, out = self.run_bridge("status")
        self.assertFalse(out["reachable"])
        self.assertEqual(out["problem"], "auth")
        self.fake.login_cookie = "SID=bad value with spaces; path=/"
        _code, out2 = self.run_bridge("status")
        self.assertFalse(out2["reachable"])
        self.assertEqual(out2["problem"], "auth")

    def test_rejects_world_and_group_readable_credentials(self):
        for bad_mode in (0o644, 0o640, 0o660, 0o604):
            self.write_creds("QBT_USERNAME=admin\nQBT_PASSWORD=secret=pass\n", mode=bad_mode)
            _code, out = self.run_bridge("status")
            self.assertFalse(out["reachable"], oct(bad_mode))
            self.assertEqual(out["problem"], "auth", oct(bad_mode))
            self.assertIn("chmod 600", out["error"], oct(bad_mode))
        self.assertEqual(self.fake.login_calls, 0)

    def test_accepts_0400_credentials(self):
        self.write_creds("QBT_USERNAME=admin\nQBT_PASSWORD=secret=pass\n", mode=0o400)
        code, out = self.run_bridge("status")
        self.assertEqual(code, 0)
        self.assertTrue(out["reachable"])

    def test_rejects_symlink_credentials(self):
        real_file = pathlib.Path(self.tmp.name) / "real.env"
        self.write_creds("QBT_USERNAME=admin\nQBT_PASSWORD=secret=pass\n", mode=0o600, path=real_file)
        link = self.cfg_dir / "omarchy" / "qbittorrent.env"
        link.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(real_file, link)
        _code, out = self.run_bridge("status")
        self.assertFalse(out["reachable"])
        self.assertEqual(out["problem"], "auth")
        self.assertIn("symbolic link", out["error"].lower())
        self.assertEqual(self.fake.login_calls, 0)

    def test_rejects_incomplete_or_malformed_credentials(self):
        self.write_creds("QBT_USERNAME=admin\n")
        _code, out = self.run_bridge("status")
        self.assertEqual(out["problem"], "auth")
        self.write_creds("not-a-key-value-line\n")
        _code, out2 = self.run_bridge("status")
        self.assertEqual(out2["problem"], "auth")

    def test_explicit_credentials_file_env(self):
        custom = pathlib.Path(self.tmp.name) / "custom.env"
        self.write_creds("QBT_USERNAME=admin\nQBT_PASSWORD=secret=pass\n", mode=0o600, path=custom)
        code, out = self.run_bridge("status", extra_env={"QBT_CREDENTIALS_FILE": str(custom)})
        self.assertEqual(code, 0)
        self.assertTrue(out["reachable"])
        _code, missing = self.run_bridge("status", extra_env={"QBT_CREDENTIALS_FILE": str(custom) + ".nope"})
        self.assertEqual(missing["problem"], "auth")
        _code, rel = self.run_bridge("status", extra_env={"QBT_CREDENTIALS_FILE": "relative.env"})
        self.assertEqual(rel["problem"], "auth")


class Deadlines(unittest.TestCase):
    def _serve_trickle(self, mode):
        srv = socket.socket()
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", 0))
        port = srv.getsockname()[1]
        srv.listen(1)
        stop = threading.Event()

        def worker():
            try:
                srv.settimeout(2.0)
                conn, _ = srv.accept()
                try:
                    conn.recv(4096)
                    if mode == "cl":
                        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 500\r\nConnection: close\r\n\r\n")
                        for _ in range(500):
                            if stop.is_set():
                                break
                            conn.sendall(b"a")
                            time.sleep(0.05)
                    elif mode == "chunked":
                        conn.sendall(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n")
                        for _ in range(500):
                            if stop.is_set():
                                break
                            conn.sendall(b"1\r\na\r\n")
                            time.sleep(0.05)
                    elif mode == "oversized-chunked":
                        conn.sendall(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n")
                        chunk = b"x" * 1024
                        header = f"{len(chunk):x}\r\n".encode("ascii")
                        for _ in range(20):
                            if stop.is_set():
                                break
                            conn.sendall(header + chunk + b"\r\n")
                        conn.sendall(b"0\r\n\r\n")
                except OSError:
                    pass
                finally:
                    conn.close()
            finally:
                srv.close()

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        return port, stop, t

    def test_trickle_response_respects_remaining_deadline(self):
        for mode in ("cl", "chunked"):
            port, stop, thread = self._serve_trickle(mode)
            try:
                started = time.monotonic()
                deadline = started + 0.35
                with self.assertRaises(qbt.ApiError) as ctx:
                    qbt._http_call(port, "GET", "/api/v2/app/version", deadline=deadline)
                elapsed = time.monotonic() - started
                self.assertEqual(ctx.exception.kind, "timeout", mode)
                self.assertLess(elapsed, 0.9, f"{mode} stalled {elapsed:.2f}s past 0.35s deadline")
            finally:
                stop.set()
                thread.join(timeout=1.0)

    def test_streaming_chunked_body_enforces_byte_limit(self):
        port, stop, thread = self._serve_trickle("oversized-chunked")
        try:
            with self.assertRaises(qbt.ApiError) as ctx:
                qbt._http_call(port, "GET", "/api/v2/app/version", limit=2048, deadline=time.monotonic() + 2.0)
            self.assertEqual(ctx.exception.kind, "too-big")
        finally:
            stop.set()
            thread.join(timeout=1.0)

    def test_multi_call_status_shares_single_total_deadline(self):
        fake = Fake()
        fake.delay = 0.18
        handler = type("SlowH", (Handler,), {"fake": fake})
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        orig_deadline = qbt.REQUEST_DEADLINE
        orig_env = {k: os.environ.get(k) for k in ("XDG_CONFIG_HOME", "XDG_RUNTIME_DIR", "QBT_CREDENTIALS_FILE")}
        try:
            with tempfile.TemporaryDirectory() as tmp:
                os.environ["XDG_CONFIG_HOME"] = os.path.join(tmp, "cfg")
                os.environ["XDG_RUNTIME_DIR"] = os.path.join(tmp, "run")
                os.environ.pop("QBT_CREDENTIALS_FILE", None)
                qbt.REQUEST_DEADLINE = 0.40
                started = time.monotonic()
                out = qbt.cmd_status(port, [])
                elapsed = time.monotonic() - started
                self.assertEqual(out["problem"], "timeout")
                # 4 calls * 0.18s = 0.72s if unshared; shared deadline cuts off around 0.40s
                self.assertLess(elapsed, 0.65)
        finally:
            qbt.REQUEST_DEADLINE = orig_deadline
            for k, v in orig_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            server.shutdown()
            server.server_close()


class Arguments(unittest.TestCase):
    def call(self, *argv):
        proc = subprocess.run([sys.executable, "-I", "-S", str(BRIDGE)] + list(argv),
                              stdout=subprocess.PIPE, timeout=30, check=False)
        return proc.returncode, json.loads(proc.stdout)

    def test_usage(self):
        self.assertEqual(self.call()[0], 2)
        self.assertEqual(self.call("rm", "-rf")[0], 2)
        self.assertEqual(self.call("--webui-port", "0", "status")[0], 2)
        self.assertEqual(self.call("--webui-port", "http://evil", "status")[0], 2)
        self.assertEqual(self.call("status", "extra")[0], 1)

    def test_only_loopback(self):
        self.assertEqual(qbt.HOST, "127.0.0.1")

class ModernAuth(BridgeCase):
    """The login as qBittorrent 5.3.1 answers it."""

    def setUp(self):
        super().setUp()
        self.fake.require_auth = True
        self.fake.modern = True

    def test_signs_in_and_reuses_the_session(self):
        self.write_creds("QBT_USERNAME=admin\nQBT_PASSWORD=secret=pass\n")
        for _ in range(2):
            code, out = self.run_bridge("status")
            self.assertEqual((code, out["reachable"], out["error"]), (0, True, ""))
        self.assertEqual(self.fake.login_calls, 1)
        self.assertEqual(self.fake.headers[-1].get("Cookie"), f"QBT_SID_{self.port}=sid-token-1")

    def test_actions_and_reauth(self):
        self.write_creds("QBT_USERNAME=admin\nQBT_PASSWORD=secret=pass\n")
        self.assertTrue(self.run_bridge("stop", H2)[1]["ok"])
        self.fake.valid_sids.clear()
        self.assertTrue(self.run_bridge("listen-port", "45406")[1]["ok"])
        self.assertEqual(self.fake.login_calls, 2)

    def test_wrong_password_is_named_and_sent_only_once(self):
        # Five failures get the address banned for an hour, and the panel
        # asks for the status every few seconds.
        env = self.write_creds("QBT_USERNAME=admin\nQBT_PASSWORD=typo\n")
        for _ in range(6):
            _code, out = self.run_bridge("status")
            self.assertEqual(out["problem"], "auth")
            self.assertIn("username or password", out["error"])
        self.assertFalse(self.run_bridge("reannounce")[1]["ok"])
        self.assertEqual(self.fake.login_calls, 1)
        # Saving the file again is what tries again.
        env.write_text("QBT_USERNAME=admin\nQBT_PASSWORD=secret=pass\n", encoding="utf-8")
        _code, out = self.run_bridge("status")
        self.assertTrue(out["reachable"], out)
        self.assertEqual(self.fake.login_calls, 2)

    def test_old_refusal_is_forgotten_after_a_good_login(self):
        self.write_creds("QBT_USERNAME=admin\nQBT_PASSWORD=typo\n")
        self.run_bridge("status")
        self.write_creds("QBT_USERNAME=admin\nQBT_PASSWORD=secret=pass\n")
        self.assertTrue(self.run_bridge("status")[1]["reachable"])
        self.assertFalse((self.run_dir / "auxxed.qbittorrent" / f"refused-{self.port}").exists())

class Cli(BridgeCase):
    """bin/qb-cli, the helper for other bars."""

    def cli(self, *args):
        argv = [sys.executable, "-I", str(ROOT / "bin" / "qb-cli"), "--webui-port", str(self.port)] + list(args)
        proc = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env(), timeout=30, check=False)
        return proc.returncode, proc.stdout.decode()

    def test_speeds_and_count(self):
        code, out = self.cli()
        self.assertEqual((code, out.strip()), (0, "qBittorrent  Down: 3.1M/s  Up: 40.0K/s  Torrents: 5"))
        bar = json.loads(self.cli("--waybar")[1])
        self.assertEqual((bar["text"], bar["class"]), ("DL 3.1M/s", "downloading"))

    def test_a_web_ui_that_does_not_answer_is_offline(self):
        self.fake.status["/api/v2/transfer/info"] = 500
        code, out = self.cli()
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("qBittorrent offline:"), out)
        bar = json.loads(self.cli("--waybar")[1])
        self.assertEqual((bar["text"], bar["class"]), ("qB off", "offline"))


if __name__ == "__main__":
    unittest.main()
