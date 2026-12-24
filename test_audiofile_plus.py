#!/usr/bin/env python3
"""Live Pi-Stomp tests for Audio File Plus and the sections cue stage.

Run from this folder with the Pi-Stomp reachable:
    python -m unittest -v test_audiofile_plus.py

The tests load saved boards on the Pi-Stomp, so they save the current board
first and restore it when the suite finishes.
"""

import json
import os
import socket
import sys
import tempfile
import time
import unittest
import urllib.parse
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import guitar_pipeline as gp

SONG = "Lenny Kravitz - Are You Gonna Go My Way"
SONG_DIR = os.path.join(gp.DEFAULT_SONGS_DIR, gp.clean_name(SONG))
AUDIOFILE_PLUS_URI = "urn:danmigdev:audiofile-plus"
TRACK_LENGTH = 215.353012
TEST_SECTIONS = {
    "title": SONG,
    "sections": [
        {"id": "verse", "name": "Verse Test", "start": 32.0, "end": 34.5,
         "color": "#3b82f6", "kind": "verse", "locked": True},
        {"id": "chorus", "name": "Chorus Test", "start": 34.5, "end": 37.0,
         "color": "#f59e0b", "kind": "chorus", "locked": True},
    ],
}


def _test_base():
    host = os.environ.get("PISTOMP_TEST_HOST", gp.PISTOMP_URL)
    try:
        host = socket.gethostbyname(host)
    except OSError:
        pass
    return "http://" + host, host


class SectionsDocTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="audiofile-plus-test-")
        self.sections_path = os.path.join(self.tmp.name, "sections.json")
        with open(self.sections_path, "w", encoding="utf-8") as fh:
            json.dump(TEST_SECTIONS, fh, indent=2)

    def tearDown(self):
        self.tmp.cleanup()

    def test_sections_json_maps_seconds_to_audiofile_percent(self):
        sections = gp._read_sections_doc(self.sections_path)
        self.assertEqual([entry["name"] for entry in sections], ["Verse Test", "Chorus Test"])
        verse = gp._find_named_section(sections, "Verse Test")
        chorus = gp._find_named_section(sections, "Chorus Test")
        self.assertEqual(gp._section_percent(verse["start"], TRACK_LENGTH, verse["name"]), 14.859323)
        self.assertEqual(gp._section_percent(chorus["start"], TRACK_LENGTH, chorus["name"]), 16.020208)
        self.assertEqual(gp._section_percent(chorus["end"], TRACK_LENGTH, chorus["name"]), 17.181092)
        with self.assertRaises(gp.PipelineError):
            gp._find_named_section(sections, "Missing Section")


class AudioFilePlusPiStompTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base, cls.host = _test_base()
        cls.opener = gp._opener()
        status, _, cur = gp._request(cls.opener, "GET", cls.base + "/pedalboard/current", timeout=20)
        cls.original_board = cur.decode("utf-8", "replace").strip() if status == 200 else ""
        cls.tmp = tempfile.TemporaryDirectory(prefix="audiofile-plus-test-")
        cls.sections_path = os.path.join(cls.tmp.name, "sections.json")
        with open(cls.sections_path, "w", encoding="utf-8") as fh:
            json.dump(TEST_SECTIONS, fh, indent=2)

    @classmethod
    def tearDownClass(cls):
        try:
            if cls.original_board:
                status, _, cur = gp._request(cls.opener, "GET", cls.base + "/pedalboard/current", timeout=20)
                current = cur.decode("utf-8", "replace").strip() if status == 200 else ""
                if current != cls.original_board:
                    gp._load_board(cls.base, cls.original_board, cls.opener)
                    time.sleep(0.5)
        finally:
            cls.tmp.cleanup()

    def _args(self, **overrides):
        values = {
            "song": SONG,
            "start_section": None,
            "end_section": None,
            "sections": self.sections_path,
            "keep_loop_on_track": False,
            "no_enable": False,
            "verify_seconds": 1.5,
            "pistomp": self.host,
            "songs_dir": gp.DEFAULT_SONGS_DIR,
            "dry_run": False,
            "nam": None,
            "backing": None,
        }
        values.update(overrides)
        return SimpleNamespace(**values)

    def test_bundle_metadata_ports_and_live_load(self):
        url = self.base + "/effect/get?uri=" + urllib.parse.quote(AUDIOFILE_PLUS_URI, safe="")
        status, _, body = gp._request(self.opener, "GET", url, timeout=20)
        self.assertEqual(status, 200)
        info = json.loads(body.decode("utf-8"))
        self.assertTrue(info.get("valid"))
        self.assertEqual(info.get("binary"), "/home/pistomp/.lv2/audiofile-plus.lv2/audiofile-plus.so")
        controls = {port["symbol"]: port for port in info["ports"]["control"]["input"]}
        expected_ports = {"seek": (18, 0.0), "loop_start": (19, 0.0),
                          "loop_end": (20, 100.0), "keep_loop_on_track": (21, 0.0)}
        for symbol, (index, default) in expected_ports.items():
            self.assertIn(symbol, controls)
            self.assertEqual(controls[symbol]["index"], index)
            self.assertAlmostEqual(float(controls[symbol]["ranges"]["default"]), default, places=3)

        boards = gp._json_request(self.opener, "GET", self.base + "/pedalboard/list", timeout=30)
        board = next((b for b in boards if b.get("title") == gp.BOARD_TITLE), None)
        self.assertIsNotNone(board)
        self.assertFalse(bool(board.get("broken")), "saved Practice Backing board is marked broken")
        gp._load_board(self.base, board["bundle"], self.opener)
        time.sleep(0.8)
        snapshots = gp._json_request(self.opener, "GET", self.base + "/snapshot/list", timeout=20)
        snap_ids = {name: int(idx) for idx, name in snapshots.items()}
        self.assertIn(gp.clean_name(SONG), snap_ids)
        ok = gp._json_request(self.opener, "GET", self.base + "/snapshot/load?id=%d" % snap_ids[gp.clean_name(SONG)], timeout=30)
        self.assertIsNot(ok, False)
        time.sleep(0.5)

        host, port = gp._ui_host_port(self.base)
        sender = gp._WebSocket(host, port)
        time.sleep(0.3)
        observer = gp._WebSocket(host, port)
        time.sleep(0.3)
        try:
            gp._modui_param_set(sender, observer, gp.AUDIOFILE_INSTANCE + "/:bypass", 0)
            live = gp._wait_audiofile_live(self.base, timeout=45.0)
        finally:
            observer.close()
            sender.close()
        self.assertEqual(live["uri"], AUDIOFILE_PLUS_URI)
        self.assertAlmostEqual(float(live["outputs"]["length"]), TRACK_LENGTH, places=2)
        self.assertEqual(int(round(float(live["outputs"]["num_channels"]))), 2)

    def test_section_jump_moves_playhead_on_real_track(self):
        result = gp.cmd_section(self._args(start_section="Verse Test", verify_seconds=1.5))
        self.assertEqual(result["start_section"], "Verse Test")
        self.assertFalse(result["loop"])
        self.assertAlmostEqual(result["start_percent"], 14.859323, places=5)
        self.assertEqual(result["ports"]["seek"], result["start_percent"])
        self.assertEqual(result["ports"]["loop_start"], 0.0)
        self.assertEqual(result["ports"]["loop_end"], 100.0)
        samples = result["position_samples"]
        self.assertTrue(samples, "no playhead position samples reported after seek")
        self.assertTrue(any(13.5 <= pos <= 16.5 for pos in samples),
                        "playhead did not move near 14.859%%; samples=%r" % (samples,))

    def test_ab_loop_keeps_and_wraps_playhead_on_real_track(self):
        result = gp.cmd_section(self._args(
            start_section="Verse Test", end_section="Chorus Test",
            keep_loop_on_track=True, verify_seconds=6.5))
        self.assertTrue(result["loop"])
        self.assertAlmostEqual(result["ports"]["loop_start"], 14.859323, places=5)
        self.assertAlmostEqual(result["ports"]["loop_end"], 17.181092, places=5)
        self.assertEqual(result["ports"]["keep_loop_on_track"], 1.0)
        samples = result["position_samples"]
        self.assertGreaterEqual(len(samples), 2, "not enough playhead samples for loop wrap")
        for pos in samples:
            self.assertGreaterEqual(pos, 14.859323 - 0.9, "playhead left loop start: %r" % (samples,))
            self.assertLessEqual(pos, 17.181092 + 0.9,
                                 "playhead ran past loop end during 6.5 s wait: %r" % (samples,))

    def test_existing_boards_still_load(self):
        boards = gp._json_request(self.opener, "GET", self.base + "/pedalboard/list", timeout=30)
        self.assertGreaterEqual(len(boards), 26)
        titles = [b.get("title") for b in boards]
        self.assertIn(gp.BOARD_TITLE, titles)
        try:
            for board in boards:
                with self.subTest(board=board.get("title")):
                    bundle = board.get("bundle")
                    self.assertTrue(bundle)
                    gp._load_board(self.base, bundle, self.opener)
                    time.sleep(0.35)
                    status, _, cur = gp._request(self.opener, "GET", self.base + "/pedalboard/current", timeout=20)
                    self.assertEqual(status, 200)
                    self.assertEqual(cur.decode("utf-8", "replace").strip(), bundle)
        finally:
            if self.original_board:
                gp._load_board(self.base, self.original_board, self.opener)
                time.sleep(0.4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
