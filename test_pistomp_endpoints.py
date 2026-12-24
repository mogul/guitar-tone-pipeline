#!/usr/bin/env python3
"""Live Pi-Stomp checks for the MOD-UI reboot and CPU monitor endpoints.

Reboots the Pi-Stomp while it is running, so run it only against a device that
may restart. The test restores the board that was current when it started.
"""

import json
import os
import socket
import sys
import time
import unittest
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import guitar_pipeline as gp

STEM_CYCLER_URI = "urn:mogul:stem-cycler"


def _test_base():
    host = os.environ.get("PISTOMP_TEST_HOST", gp.PISTOMP_URL)
    try:
        host = socket.gethostbyname(host)
    except OSError:
        pass
    return "http://" + host


class PiStompEndpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = _test_base()
        cls.opener = gp._opener()
        status, _, body = gp._request(cls.opener, "GET", cls.base + "/pedalboard/current", timeout=20)
        cls.original_board = body.decode("utf-8", "replace").strip() if status == 200 else ""
        effects = gp._json_request(cls.opener, "GET", cls.base + "/effect/list", timeout=60)
        cls.effect_count = len(effects)

    @classmethod
    def tearDownClass(cls):
        if not cls.original_board:
            return
        status, _, body = gp._request(cls.opener, "GET", cls.base + "/pedalboard/current", timeout=20)
        current = body.decode("utf-8", "replace").strip() if status == 200 else ""
        if current != cls.original_board:
            gp._load_board(cls.base, cls.original_board, cls.opener)
            time.sleep(0.5)

    def _post(self, path, data=b"", headers=None):
        status, _, body = gp._request(
            self.opener, "POST", self.base + path, data=data,
            headers=headers or {"Content-Type": "application/json"}, timeout=20)
        return status, body.decode("utf-8", "replace").strip()

    def _load_plugin(self):
        status, _, _ = gp._request(self.opener, "GET", self.base + "/reset", timeout=20)
        self.assertEqual(status, 200)
        time.sleep(0.6)
        query = urllib.parse.urlencode({"x": 600, "y": 400, "uri": STEM_CYCLER_URI})
        status, _, body = gp._request(
            self.opener, "GET", self.base + "/effect/add//graph/cycler?" + query, timeout=60)
        self.assertEqual(status, 200)
        info = json.loads(body.decode("utf-8"))
        self.assertTrue(info.get("valid"))

    def test_1_cpu_monitor_streams_plugin_cpu_load(self):
        self._load_plugin()
        host, port = gp._ui_host_port(self.base)
        ws = gp._WebSocket(host, port)
        try:
            time.sleep(0.5)
            status, reply = self._post("/cpu_monitor/1")
            self.assertEqual(status, 200)
            self.assertIn(reply.lower(), ("true", "1"), "MOD-UI refused CPU monitor: %r" % reply)
            readings = []
            deadline = time.time() + 10.0
            while time.time() < deadline and not readings:
                time.sleep(0.5)
                readings = [m for m in ws.messages if m.startswith("plugin_cpu_load ")]
            self.assertTrue(readings, "MOD-UI sent no plugin_cpu_load messages while the monitor was on")
            for message in readings:
                parts = message.split()
                self.assertGreaterEqual(len(parts), 3, "malformed plugin_cpu_load message: %r" % message)
                float(parts[-1])
            status, reply = self._post("/cpu_monitor/0")
            self.assertEqual(status, 200)
            self.assertIn(reply.lower(), ("true", "1"), "MOD-UI refused to turn CPU monitor off: %r" % reply)
        finally:
            try:
                self._post("/cpu_monitor/0")
            except gp.PipelineError:
                pass
            ws.close()
            if self.original_board:
                gp._load_board(self.base, self.original_board, self.opener)

    def test_2_reboot_endpoint_resets_uptime(self):
        info_before = gp._json_request(self.opener, "GET", self.base + "/system/info", timeout=15)
        uptime_before = info_before.get("uptime")
        self.assertIsInstance(uptime_before, (int, float))
        form = urllib.parse.urlencode({"type": "command", "cmd": "reboot"}).encode("utf-8")
        status, reply = self._post(
            "/system/exechange", data=form,
            headers={"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(status, 200, "POST /system/exechange reboot returned HTTP %s %r" % (status, reply))
        self.assertEqual(reply.lower(), "true")

        saw_down = False
        deadline = time.time() + 240.0
        info_after = None
        while time.time() < deadline:
            time.sleep(1.5)
            try:
                info = gp._json_request(self.opener, "GET", self.base + "/system/info", timeout=5)
            except gp.PipelineError:
                saw_down = True
                continue
            uptime = info.get("uptime")
            if uptime is not None and (saw_down or uptime < uptime_before):
                info_after = info
                break
        self.assertTrue(saw_down, "the Pi-Stomp never went offline after the reboot command")
        self.assertIsNotNone(info_after, "the Pi-Stomp did not come back with a reset uptime")
        self.assertLessEqual(info_after["uptime"], max(uptime_before, 5) + 1)

        boards = gp._json_request(self.opener, "GET", self.base + "/pedalboard/list", timeout=30)
        self.assertTrue(boards)
        effects = gp._json_request(self.opener, "GET", self.base + "/effect/list", timeout=60)
        self.assertEqual(len(effects), self.effect_count)


if __name__ == "__main__":
    unittest.main(verbosity=2)
