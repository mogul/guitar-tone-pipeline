#!/usr/bin/env python3
"""Live Pi-Stomp test for plugin CV output mappings.

Maps Stem Cycler CV outputs and Audio File Plus's Play status CV output onto
Audio File Plus controls through MOD-UI. Before the mod-host fix the first
POST made mod-host segfault inside libjack and took MOD-UI down with it.

Run from this folder with the Pi-Stomp reachable:
    python -m unittest -v test_modhost_cv.py

The test resets the current board while it runs and restores the board that
was current when it started.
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
AUDIOFILE_PLUS_URI = "urn:danmigdev:audiofile-plus"

# (name, target instance, target port, CV source uri, label, min, max, value)
CV_MAPPINGS = (
    ("Stem Cycler Seek to Audio File Plus Volume",
     "/graph/drums", "volume", "/cv/graph/cycler/seek", "Seek", 0.0, 100.0, 100.0),
    ("Stem Cycler Gate Bass to Audio File Plus Seek",
     "/graph/drums", "seek", "/cv/graph/cycler/gate_bass", "Gate Bass", 0.0, 100.0, 50.0),
    ("Audio File Plus Play status to Audio File Plus Volume",
     "/graph/bass", "volume", "/cv/graph/drums/lv2_cv_out_1", "Play status", 0.0, 100.0, 50.0),
)


def _test_base():
    host = os.environ.get("PISTOMP_TEST_HOST", gp.PISTOMP_URL)
    try:
        host = socket.gethostbyname(host)
    except OSError:
        pass
    return "http://" + host


def _cv_payload(uri, label, minimum, maximum, value):
    return {
        "uri": uri, "label": label, "minimum": minimum, "maximum": maximum,
        "value": value, "steps": 0, "tempo": False, "dividers": None, "page": None,
        "subpage": None, "coloured": False, "momentary": None, "operationalMode": "=",
    }


class ModHostCvPiStompTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = _test_base()
        cls.opener = gp._opener()
        status, _, body = gp._request(cls.opener, "GET", cls.base + "/pedalboard/current", timeout=20)
        cls.original_board = body.decode("utf-8", "replace").strip() if status == 200 else ""
        boards = gp._json_request(cls.opener, "GET", cls.base + "/pedalboard/list", timeout=30)
        cls.board_count = len(boards)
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

    def _alive(self):
        try:
            status, _, _ = gp._request(self.opener, "GET", self.base + "/system/info", timeout=6)
        except gp.PipelineError:
            return False
        return status == 200

    def _post_cv_map(self, instance, port, payload):
        url = self.base + "/effect/parameter/address/" + instance + "/" + port
        status, _, body = gp._request(
            self.opener, "POST", url, data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"}, timeout=30)
        return status, body.decode("utf-8", "replace").strip()

    def _websocket_cv_maps(self):
        host, port = gp._ui_host_port(self.base)
        ws = gp._WebSocket(host, port)
        try:
            time.sleep(0.7)
            return [msg for msg in ws.messages if msg.startswith("cv_map ")]
        finally:
            ws.close()

    def _current_board(self):
        status, _, body = gp._request(self.opener, "GET", self.base + "/pedalboard/current", timeout=20)
        return body.decode("utf-8", "replace").strip() if status == 200 else ""

    def test_plugin_cv_outputs_map_without_crashing_mod_host(self):
        status, _, _ = gp._request(self.opener, "GET", self.base + "/reset", timeout=20)
        self.assertEqual(status, 200)
        time.sleep(0.6)
        try:
            for name, uri in (("cycler", STEM_CYCLER_URI),
                              ("drums", AUDIOFILE_PLUS_URI),
                              ("bass", AUDIOFILE_PLUS_URI)):
                query = urllib.parse.urlencode({"x": 600, "y": 400, "uri": uri})
                status, _, body = gp._request(
                    self.opener, "GET", self.base + "/effect/add//graph/" + name + "?" + query, timeout=60)
                self.assertEqual(status, 200)
                info = json.loads(body.decode("utf-8"))
                self.assertTrue(info.get("valid"))
                self.assertEqual(info.get("uri"), uri)
                time.sleep(0.5)

            for uri, label in (("/cv/graph/cycler/seek", "Seek"),
                               ("/cv/graph/cycler/gate_bass", "Gate Bass"),
                               ("/cv/graph/drums/lv2_cv_out_1", "Play status")):
                data = urllib.parse.urlencode({"uri": uri, "name": label}).encode("utf-8")
                status, _, body = gp._request(
                    self.opener, "POST", self.base + "/pedalboard/cv_addressing_plugin_port/add",
                    data=data, headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=30)
                self.assertEqual(status, 200)
                reply = json.loads(body.decode("utf-8"))
                self.assertTrue(reply.get("ok"), "%s: %r" % (uri, reply))

            for name, instance, port, uri, label, minimum, maximum, value in CV_MAPPINGS:
                with self.subTest(mapping=name):
                    status, reply = self._post_cv_map(
                        instance, port, _cv_payload(uri, label, minimum, maximum, value))
                    self.assertEqual(status, 200)
                    self.assertEqual(reply.lower(), "true",
                                     "mod-host refused %s -> %s/%s: HTTP %s %r" % (
                                         uri, instance, port, status, reply))
                    self.assertTrue(self._alive(),
                                    "MOD-UI stopped answering after mapping %s" % name)
                    expected = "cv_map %s %s %s %.6f %.6f %s = 0" % (
                        instance, port, uri, minimum, maximum, label.replace(" ", "_"))
                    maps = self._websocket_cv_maps()
                    self.assertIn(expected, maps,
                                  "MOD-UI did not report %s to a new websocket" % name)

            for i in range(10):
                self.assertTrue(self._alive(),
                                "MOD-UI stopped answering %.1f s after the CV mappings" % (i * 0.5))
                time.sleep(0.5)

            status, reply = self._post_cv_map(
                "/graph/bass", "seek", _cv_payload("/cv/graph/ghost/nope", "Nope", 0.0, 100.0, 50.0))
            self.assertEqual(status, 200)
            self.assertEqual(reply.lower(), "false",
                             "an unregistered CV source must return false without crashing mod-host")
            self.assertTrue(self._alive())
            self.assertFalse(any("ghost" in msg for msg in self._websocket_cv_maps()))

            for name, instance, port, uri, label, minimum, maximum, value in CV_MAPPINGS:
                with self.subTest(clear=name):
                    status, reply = self._post_cv_map(
                        instance, port, _cv_payload("null", label, minimum, maximum, value))
                    self.assertEqual(status, 200)
                    self.assertEqual(reply.lower(), "true",
                                     "clearing %s failed: HTTP %s %r" % (name, status, reply))
                    self.assertTrue(self._alive(), "MOD-UI stopped answering after clearing %s" % name)
            self.assertEqual(self._websocket_cv_maps(), [],
                             "cleared CV mappings are still reported by MOD-UI")
        finally:
            if self.original_board:
                gp._load_board(self.base, self.original_board, self.opener)
                time.sleep(0.5)

        self.assertEqual(self._current_board(), self.original_board)
        boards = gp._json_request(self.opener, "GET", self.base + "/pedalboard/list", timeout=30)
        self.assertEqual(len(boards), self.board_count)
        effects = gp._json_request(self.opener, "GET", self.base + "/effect/list", timeout=60)
        self.assertEqual(len(effects), self.effect_count)


if __name__ == "__main__":
    unittest.main(verbosity=2)
