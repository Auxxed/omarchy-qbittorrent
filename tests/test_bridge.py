#!/usr/bin/python3 -I
"""Unit tests for bridge/qbt.py. A fake qBittorrent Web UI on 127.0.0.1
stands in for the real one; nothing here touches qBittorrent.

    python3 -I tests/test_bridge.py
"""

import http.server
import importlib.util
import json
import pathlib
import socket
import subprocess
import sys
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


class Handler(http.server.BaseHTTPRequestHandler):
    fake = None

    def log_message(self, *args):
        pass

    def answer(self, code, data, ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def route(self, method):
        fake = self.fake
        path = urllib.parse.urlsplit(self.path).path
        fake.headers.append(dict(self.headers))
        if fake.delay:
            time.sleep(fake.delay)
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
        self.fake = Fake()
        handler = type("H", (Handler,), {"fake": self.fake})
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def run_bridge(self, *args, port=None):
        argv = [sys.executable, "-I", "-S", str(BRIDGE), "--webui-port", str(port or self.port)] + list(args)
        proc = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30, check=False)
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
        self.assertIn("Bypass authentication", out["error"])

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
        argv = [sys.executable, "-I", "-S", str(BRIDGE), "--webui-port", str(port), "status"]
        proc = subprocess.run(argv, stdout=subprocess.PIPE, timeout=30, check=False)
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


if __name__ == "__main__":
    unittest.main()
