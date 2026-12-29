#!/usr/bin/env python3
"""Host tests for removing the empty Default snapshot from Stage Backing.

A board whose snapshots start with an empty Default opens silent and
unprocessed when Default is recalled: the snapshot writes an empty NAM model
and Audio File path. Deploy now removes Default after saving the song snapshot
and keeps the board on the song snapshot; desktop staging drops it too. A
local MOD-UI stub handles snapshot list/load/remove and pack_bundle; no
Pi-Stomp is contacted.
"""

import io
import json
import os
import shutil
import sys
import tarfile
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import guitar_pipeline as gp

SONG = "Lenny Kravitz - Are You Gonna Go My Way"
LABEL = "AYGGMW"
BUNDLE = gp.BOARD_BUNDLE
NAM_TARGET = gp.USER_FILES + "/" + gp.NAM_FOLDER + "/Lenny Kravitz - Are You Gonna Go My Way (Tone3000 72212 598076).nam"
AUDIO_TARGET = gp.USER_FILES + "/" + gp.AUDIO_FOLDER + "/Lenny Kravitz - Are You Gonna Go My Way - backing (no guitar).flac"


def _song_snapshot(name=LABEL, nam_target=NAM_TARGET, audio_target=AUDIO_TARGET, nam_levels=(0.0, 0.0)):
    return {
        "name": name,
        "data": {
            "nam": {
                "bypassed": False,
                "parameters": {gp.NAM_MODEL_PARAM: [nam_target, "p"]},
                "ports": {"input_level": nam_levels[0], "output_level": nam_levels[1], "quality_scale": 1.0},
            },
            "audiofile": {
                "bypassed": True,
                "parameters": {gp.AUDIOFILE_PATH_PARAM: [audio_target, "p"]},
                "ports": {"volume": 100.0, "host_sync": 0.0, "loop_mode": 1.0, "seek": 0.0,
                          "loop_start": 0.0, "loop_end": 100.0, "keep_loop_on_track": 0.0,
                          "quad_channels": 0.0, "enabled": 0.0},
            },
        },
    }


def _default_snapshot(nam_levels=(0.0, 0.0)):
    return {
        "name": "Default",
        "data": {
            "nam": {
                "bypassed": False,
                "parameters": {gp.NAM_MODEL_PARAM: ["", "p"]},
                "ports": {"input_level": nam_levels[0], "output_level": nam_levels[1], "quality_scale": 1.0},
            },
            "audiofile": {
                "bypassed": False,
                "parameters": {gp.AUDIOFILE_PATH_PARAM: ["", "p"]},
                "ports": {"volume": 100.0, "host_sync": 0.0, "loop_mode": 1.0, "seek": 0.0,
                          "loop_start": 0.0, "loop_end": 100.0, "enabled": 1.0},
            },
        },
    }


def _practice_ttl():
    arcs = [
        ("capture_1", "nam/input"),
        ("nam/output", "playback_1"),
        ("nam/output", "playback_2"),
        ("audiofile/lv2_audio_out_1", "playback_1"),
        ("audiofile/lv2_audio_out_2", "playback_2"),
    ]
    text = [
        "@prefix lv2: <http://lv2plug.in/ns/lv2core#> .",
        "@prefix doap: <http://usefulinc.com/ns/doap#> .",
        "@prefix ingen: <http://drobilla.net/ns/ingen#> .",
        "<http://example.org/practice> a ingen:Graph ;",
        '    doap:name "%s" .' % gp.BOARD_TITLE,
        "<%s> a lv2:Plugin ." % gp.NAM_URI,
        "<%s> a lv2:Plugin ." % gp.AUDIOFILE_PLUS_URI,
        '<audiofile/enabled> ingen:value 0.0 ; midi:binding [ midi:channel 13 ; midi:controllerNumber 63 ] .',
    ]
    for src, dst in arcs:
        text.append("<%s> ingen:tail <%s> ; ingen:head <%s> ." % (src, src, dst))
    return "\n".join(text) + "\n"


def _bundle_tar(snapshots, current):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        def add(name, data):
            info = tarfile.TarInfo("Stage_Backing.pedalboard/" + name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
        add("snapshots.json", json.dumps({"current": current, "snapshots": snapshots}, indent=2).encode("utf-8"))
        add("addressings.json", b"{}")
        add("Stage_Backing.ttl", _practice_ttl().encode("utf-8"))
    return buf.getvalue()


class FakeModUI:
    """MOD-UI stub: snapshot list/load/remove and pack_bundle."""

    def __init__(self, snapshots, current, bundle=None):
        self.snapshots = list(snapshots)
        self.current = current
        self.requests = []
        self.bundle = bundle
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def _send(self, code, payload, content_type="application/json"):
                body = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                parsed = urllib.parse.urlparse(self.path)
                path = parsed.path
                query = urllib.parse.parse_qs(parsed.query)
                if path == "/snapshot/list":
                    self._send(200, {str(i): name for i, name in enumerate(fake.snapshots)})
                    return
                if path == "/snapshot/load":
                    idx = int(query["id"][0])
                    fake.requests.append(("load", idx))
                    if 0 <= idx < len(fake.snapshots):
                        fake.current = idx
                        self._send(200, True)
                    else:
                        self._send(200, False)
                    return
                if path == "/snapshot/remove":
                    idx = int(query["id"][0])
                    fake.requests.append(("remove", idx))
                    if idx < 0 or idx >= len(fake.snapshots) or len(fake.snapshots) == 1:
                        self._send(200, False)
                        return
                    del fake.snapshots[idx]
                    # MOD-UI keeps current_pedalboard_snapshot_id when a lower
                    # index is removed, and only clears it when it was removed.
                    if fake.current == idx:
                        fake.current = -1
                    self._send(200, True)
                    return
                if path == "/pedalboard/pack_bundle/":
                    self._send(200, fake.bundle, "application/gzip")
                    return
                self._send(404, {"error": "not found"})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base(self):
        return "http://127.0.0.1:%d" % self.server.server_port

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class SongLabelTests(unittest.TestCase):
    def test_abbreviates_full_song_names_to_title_initials(self):
        self.assertEqual(gp.song_label("Lenny Kravitz - Are You Gonna Go My Way"), "AYGGMW")
        self.assertEqual(gp.song_label("Green Day - When I Come Around"), "WICA")

    def test_abbreviates_bare_titles_and_keeps_contractions_together(self):
        self.assertEqual(gp.song_label("Are You Gonna Go My Way"), "AYGGMW")
        self.assertEqual(gp.song_label("When I Come Around"), "WICA")
        self.assertEqual(gp.song_label("Queen - Don't Stop Me Now"), "DSMN")
        self.assertEqual(gp.song_label("What's My Age Again?"), "WMAA")

    def test_rejects_a_title_with_no_letters_or_digits(self):
        with self.assertRaises(gp.PipelineError):
            gp.song_label("---")


class RemoveDefaultSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.opener = gp._opener()

    def test_removes_default_then_reselects_song_at_shifted_index(self):
        fake = FakeModUI(["Default", LABEL], current=1)
        self.addCleanup(fake.close)
        result = gp._remove_default_snapshot(fake.base, LABEL, self.opener)
        self.assertTrue(result["removed"])
        self.assertEqual(result["removed_index"], 0)
        self.assertEqual(result["removed_names"], ["Default"])
        self.assertEqual(result["song_index"], 0)
        self.assertEqual(result["snapshot_names"], [LABEL])
        self.assertEqual(fake.snapshots, [LABEL])
        self.assertEqual(fake.requests, [("load", 1), ("remove", 0), ("load", 0)])
        self.assertEqual(fake.current, 0)

    def test_removes_stale_legacy_song_snapshot_and_default(self):
        fake = FakeModUI(["Default", SONG, LABEL], current=2)
        self.addCleanup(fake.close)
        result = gp._remove_default_snapshot(fake.base, LABEL, self.opener, stale_names=[SONG])
        self.assertTrue(result["removed"])
        self.assertEqual(result["removed_indices"], [0, 1])
        self.assertEqual(result["removed_names"], ["Default", SONG])
        self.assertEqual(result["snapshot_names"], [LABEL])
        self.assertEqual(fake.snapshots, [LABEL])
        self.assertEqual(fake.requests, [("load", 2), ("remove", 1), ("remove", 0), ("load", 0)])
        self.assertEqual(fake.current, 0)

    def test_noop_when_board_has_no_default_or_stale_name(self):
        fake = FakeModUI([LABEL], current=0)
        self.addCleanup(fake.close)
        result = gp._remove_default_snapshot(fake.base, LABEL, self.opener, stale_names=[SONG])
        self.assertFalse(result["removed"])
        self.assertEqual(result["song_index"], 0)
        self.assertEqual(result["snapshot_names"], [LABEL])
        self.assertEqual(fake.requests, [])
        self.assertEqual(fake.current, 0)

    def test_refuses_board_with_only_default(self):
        fake = FakeModUI(["Default"], current=0)
        self.addCleanup(fake.close)
        with self.assertRaises(gp.PipelineError) as ctx:
            gp._remove_default_snapshot(fake.base, LABEL, self.opener)
        self.assertIn("only the Default snapshot", str(ctx.exception))
        self.assertEqual(fake.snapshots, ["Default"])


class VerifyBundleTests(unittest.TestCase):
    def setUp(self):
        self.opener = gp._opener()

    def _verify(self, snapshots, current, base_levels=None, expected_raises=None, stale_names=()):
        fake = FakeModUI([], 0, bundle=_bundle_tar(snapshots, current))
        self.addCleanup(fake.close)
        if expected_raises is not None:
            with self.assertRaises(gp.PipelineError) as ctx:
                gp._verify_bundle(fake.base, BUNDLE, LABEL, NAM_TARGET, AUDIO_TARGET, self.opener,
                                  base_levels=base_levels, stale_names=stale_names)
            self.assertIn(expected_raises, str(ctx.exception))
            return None
        return gp._verify_bundle(fake.base, BUNDLE, LABEL, NAM_TARGET, AUDIO_TARGET, self.opener,
                                 base_levels=base_levels, stale_names=stale_names)

    def test_accepts_practice_board_without_default(self):
        verified = self._verify([_song_snapshot()], current=0,
                                base_levels={"input_level": 0.0, "output_level": 0.0})
        self.assertEqual(verified["snapshot_index"], 0)
        self.assertEqual(verified["current_snapshot"], 0)
        self.assertEqual(verified["snapshot_names"], [LABEL])
        self.assertEqual(verified["snapshot_count"], 1)
        self.assertEqual(verified["nam_levels"], {"input_level": 0.0, "output_level": 0.0})

    def test_uses_supplied_base_nam_levels(self):
        verified = self._verify([_song_snapshot(nam_levels=(2.5, -1.5))], current=0,
                                base_levels={"input_level": 2.5, "output_level": -1.5})
        self.assertEqual(verified["nam_levels"], {"input_level": 2.5, "output_level": -1.5})

    def test_rejects_bundle_still_holding_default(self):
        self._verify([_default_snapshot(), _song_snapshot()], current=1,
                     expected_raises="Default snapshot")

    def test_rejects_stale_full_song_name_snapshot(self):
        self._verify([_song_snapshot(), _song_snapshot(name=SONG)], current=0,
                     expected_raises="old song snapshot", stale_names=[SONG])

    def test_rejects_current_snapshot_not_song(self):
        self._verify([_song_snapshot()], current=1, expected_raises="current snapshot")


class DesktopSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="practice-board-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.user_files = os.path.join(self.tmp, "user-files")
        self.nam_target = os.path.join(self.user_files, gp.NAM_FOLDER, "Song (Tone3000).nam")
        self.audio_target = os.path.join(self.user_files, gp.AUDIO_FOLDER, "Song - backing.flac")
        os.makedirs(os.path.dirname(self.nam_target), exist_ok=True)
        os.makedirs(os.path.dirname(self.audio_target), exist_ok=True)
        with open(self.nam_target, "w", encoding="utf-8") as fh:
            fh.write("nam")
        with open(self.audio_target, "w", encoding="utf-8") as fh:
            fh.write("flac")

    def test_rewrite_drops_default_and_renames_legacy_song_snapshot(self):
        doc = {"current": 1, "snapshots": [
            _default_snapshot(nam_levels=(2.5, -1.5)),
            _song_snapshot(name=SONG, nam_target=gp.USER_FILES + "/" + gp.NAM_FOLDER + "/old.nam",
                           audio_target=gp.USER_FILES + "/" + gp.AUDIO_FOLDER + "/old.flac"),
        ]}
        info = gp._rewrite_desktop_snapshots(doc, SONG, self.user_files, self.nam_target, self.audio_target)
        self.assertEqual([s["name"] for s in doc["snapshots"]], [LABEL])
        self.assertEqual(doc["current"], 0)
        self.assertEqual(info["snapshot_index"], 0)
        self.assertEqual(info["snapshot_names"], [LABEL])
        self.assertFalse(info["created_snapshot"])
        self.assertEqual(info["nam_levels"], {"input_level": 2.5, "output_level": -1.5})
        song = doc["snapshots"][0]
        nam, _ = gp._snapshot_param(song["data"]["nam"], gp.NAM_MODEL_PARAM)
        audio, _ = gp._snapshot_param(song["data"]["audiofile"], gp.AUDIOFILE_PATH_PARAM)
        self.assertEqual(nam, os.path.normpath(self.nam_target))
        self.assertEqual(audio, os.path.normpath(self.audio_target))
        self.assertTrue(song["data"]["audiofile"]["bypassed"])
        self.assertEqual(song["data"]["audiofile"]["ports"]["enabled"], 0.0)
        self.assertEqual(song["data"]["nam"]["ports"]["input_level"], 2.5)
        self.assertEqual(song["data"]["nam"]["ports"]["output_level"], -1.5)

    def test_rewrite_accepts_board_without_default(self):
        doc = {"current": 0, "snapshots": [_song_snapshot(nam_levels=(1.0, 0.5))]}
        info = gp._rewrite_desktop_snapshots(doc, SONG, self.user_files, self.nam_target, self.audio_target)
        self.assertEqual([s["name"] for s in doc["snapshots"]], [LABEL])
        self.assertEqual(doc["current"], 0)
        self.assertEqual(info["snapshot_index"], 0)
        self.assertFalse(info["created_snapshot"])
        self.assertEqual(info["nam_levels"], {"input_level": 1.0, "output_level": 0.5})

    def test_rewrite_creates_song_from_default_and_drops_default(self):
        doc = {"current": 0, "snapshots": [_default_snapshot(nam_levels=(1.5, -0.5))]}
        info = gp._rewrite_desktop_snapshots(doc, SONG, self.user_files, self.nam_target, self.audio_target)
        self.assertEqual([s["name"] for s in doc["snapshots"]], [LABEL])
        self.assertEqual(doc["current"], 0)
        self.assertTrue(info["created_snapshot"])
        self.assertEqual(info["snapshot_index"], 0)
        self.assertEqual(info["nam_levels"], {"input_level": 1.5, "output_level": -0.5})
        song = doc["snapshots"][0]
        self.assertEqual(song["data"]["nam"]["ports"]["input_level"], 1.5)
        self.assertTrue(song["data"]["audiofile"]["bypassed"])

    def _staged_bundle(self, doc):
        bundle_dir = os.path.join(self.tmp, "bundle")
        os.makedirs(bundle_dir, exist_ok=True)
        arcs = [("capture_1", "nam/input"), ("nam/output", "playback_1"), ("nam/output", "playback_2"),
                ("audiofile/lv2_audio_out_1", "playback_1"), ("audiofile/lv2_audio_out_2", "playback_2")]
        ttl = [
            "@prefix doap: <http://usefulinc.com/ns/doap#> .",
            "@prefix ingen: <http://drobilla.net/ns/ingen#> .",
            "@prefix lv2: <http://lv2plug.in/ns/lv2core#> .",
            '<http://example.org/practice> doap:name "%s" ;' % gp.BOARD_TITLE,
            "    ingen:block <nam>, <audiofile>, <notes> .",
            "<nam> a ingen:Block ; lv2:prototype <%s> ." % gp.NAM_URI,
            "<audiofile> a ingen:Block ; lv2:prototype <%s> ." % gp.AUDIOFILE_URI,
            "<notes> a ingen:Block ; lv2:prototype <%s> ." % gp.NOTES_URI,
            "<%s> a lv2:Plugin ." % gp.NAM_URI,
            "<%s> a lv2:Plugin ." % gp.AUDIOFILE_URI,
            "<%s> a lv2:Plugin ." % gp.NOTES_URI,
        ]
        for src, dst in arcs:
            ttl.append("<%s> ingen:tail <%s> ; ingen:head <%s> ." % (src, src, dst))
        with open(os.path.join(bundle_dir, "Stage_Backing.ttl"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(ttl) + "\n")
        with open(os.path.join(bundle_dir, "addressings.json"), "w", encoding="utf-8") as fh:
            json.dump({}, fh)
        with open(os.path.join(bundle_dir, "snapshots.json"), "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2)
        return bundle_dir

    def test_verify_desktop_bundle_accepts_dropped_default(self):
        doc = {"current": 1, "snapshots": [_default_snapshot(nam_levels=(2.5, -1.5)),
                                           _song_snapshot(nam_target="/home/pistomp/data/user-files/old.nam")]}
        info = gp._rewrite_desktop_snapshots(doc, SONG, self.user_files, self.nam_target, self.audio_target)
        bundle_dir = self._staged_bundle(doc)
        verified = gp._verify_desktop_bundle(bundle_dir, SONG, self.nam_target, self.audio_target, info)
        self.assertEqual(verified["snapshot_names"], [LABEL])
        self.assertEqual(verified["snapshot_name"], LABEL)
        self.assertEqual(verified["snapshot_index"], 0)
        self.assertEqual(verified["current_snapshot"], 0)
        self.assertEqual(verified["nam_ports"], {"input_level": 2.5, "output_level": -1.5, "quality_scale": 1.0})

    def test_verify_desktop_bundle_rejects_default(self):
        doc = {"current": 1, "snapshots": [_default_snapshot(), _song_snapshot()]}
        info = gp._rewrite_desktop_snapshots(doc, SONG, self.user_files, self.nam_target, self.audio_target)
        doc["snapshots"].insert(0, _default_snapshot())
        doc["current"] = 1
        bundle_dir = self._staged_bundle(doc)
        with self.assertRaises(gp.PipelineError) as ctx:
            gp._verify_desktop_bundle(bundle_dir, SONG, self.nam_target, self.audio_target, info)
        self.assertIn("Default snapshot", str(ctx.exception))

    def test_rewrite_replaces_copied_note_and_prunes_stray_snapshot_data(self):
        song = _song_snapshot()
        song["data"]["Eq10"] = {"bypassed": False, "parameters": {}, "ports": {}}
        song["data"]["notes"] = {
            "bypassed": False,
            "parameters": {
                gp.NOTES_TEXT_PARAM: ["Audition/Download the NAM model from tone3000.com", "s"],
                gp.NOTES_FONT_HEIGHT_PARAM: ["25", "i"],
            },
            "ports": {},
        }
        doc = {"current": 0, "snapshots": [song]}
        gp._rewrite_desktop_snapshots(doc, SONG, self.user_files, self.nam_target, self.audio_target)
        staged = doc["snapshots"][0]["data"]
        self.assertEqual(set(staged), {"nam", "audiofile", "notes"})
        note = staged["notes"]
        self.assertFalse(note["bypassed"])
        self.assertEqual(note["parameters"][gp.NOTES_TEXT_PARAM], [gp.STAGE_NOTE_TEXT, "s"])
        self.assertEqual(note["parameters"][gp.NOTES_FONT_HEIGHT_PARAM], [gp.NOTES_FONT_HEIGHT, "i"])
        self.assertNotIn("tone3000", json.dumps(doc))

    def test_verify_desktop_bundle_rejects_copied_nam_note(self):
        doc = {"current": 0, "snapshots": [_song_snapshot()]}
        info = gp._rewrite_desktop_snapshots(doc, SONG, self.user_files, self.nam_target, self.audio_target)
        doc["snapshots"][0]["data"]["notes"]["parameters"][gp.NOTES_TEXT_PARAM][0] = (
            "Download models from tone3000.com and copy them to the File Manager")
        bundle_dir = self._staged_bundle(doc)
        with self.assertRaises(gp.PipelineError) as ctx:
            gp._verify_desktop_bundle(bundle_dir, SONG, self.nam_target, self.audio_target, info)
        self.assertIn("Notes", str(ctx.exception))

    def test_verify_desktop_bundle_rejects_extra_plugin_block(self):
        doc = {"current": 0, "snapshots": [_song_snapshot()]}
        info = gp._rewrite_desktop_snapshots(doc, SONG, self.user_files, self.nam_target, self.audio_target)
        bundle_dir = self._staged_bundle(doc)
        ttl_path = os.path.join(bundle_dir, "Stage_Backing.ttl")
        with open(ttl_path, encoding="utf-8") as fh:
            ttl = fh.read()
        ttl = ttl.replace("<nam>, <audiofile>, <notes>", "<nam>, <audiofile>, <notes>, <Eq10>")
        ttl += "\n<Eq10> a ingen:Block ; lv2:prototype <urn:example:eq10> .\n"
        with open(ttl_path, "w", encoding="utf-8") as fh:
            fh.write(ttl)
        with self.assertRaises(gp.PipelineError) as ctx:
            gp._verify_desktop_bundle(bundle_dir, SONG, self.nam_target, self.audio_target, info)
        self.assertIn("unexpected plugin block", str(ctx.exception))


class StateRenameMigrationTests(unittest.TestCase):
    def test_load_state_rewrites_old_board_names_titles_paths_and_notes(self):
        tmp = tempfile.mkdtemp(prefix="state-rename-")
        self.addCleanup(shutil.rmtree, tmp, True)
        old_state = {
            "version": 1,
            "deploy": {
                "board": gp.LEGACY_BOARD_TITLE,
                "snapshot_name": LABEL,
                "verification": {
                    "ttl_name": "Practice_Backing.pedalboard/Practice_Backing.ttl",
                    "bundle": "C:\\backup\\Practice_Backing.pedalboard",
                },
            },
            "desktop": {
                "board": gp.LEGACY_BOARD_TITLE,
                "bundle": "C:\\Users\\x\\MOD Desktop\\pedalboards\\Practice_Backing.pedalboard",
                "ttl_name": "Practice_Backing.ttl",
                "note": {"text": gp.LEGACY_STAGE_NOTE_TEXT},
            },
            "rehearsal": {
                "deploy": {
                    "board": gp.LEGACY_BAND_BOARD_TITLE,
                    "verification": {
                        "ttl_name": "Rehearsal_Backin.pedalboard/Rehearsal_Backin.ttl",
                        "bundle": gp.LEGACY_BAND_BUNDLE,
                    },
                    "current_before": gp.LEGACY_BOARD_BUNDLE,
                },
                "desktop": {
                    "board": gp.LEGACY_BAND_BOARD_TITLE,
                    "bundle": "C:\\Users\\x\\MOD Desktop\\pedalboards\\Rehearsal_Backing.pedalboard",
                    "ttl_name": "Rehearsal_Backing.ttl",
                    "note": {"text": gp.LEGACY_BAND_NOTE_TEXT},
                },
                "sets": {
                    "whole": {"snapshot_name": "Whole - Rehearsal - " + LABEL},
                },
            },
            "desktop_mirror": {
                "practice": {"note": {"text": gp.LEGACY_STATE_STAGE_NOTE_TEXT}},
                "rehearsal": {"note": {"text": gp.LEGACY_STATE_BAND_NOTE_TEXT}},
            },
            "backing_last": {"path": "backing/song.flac", "sha256": "abc"},
        }
        with open(os.path.join(tmp, "practice.json"), "w", encoding="utf-8") as fh:
            json.dump(old_state, fh)
        loaded = gp._load_state(tmp)
        self.assertEqual(loaded["deploy"]["board"], gp.BOARD_TITLE)
        self.assertEqual(loaded["deploy"]["verification"]["ttl_name"],
                         "Stage_Backing.pedalboard/Stage_Backing.ttl")
        self.assertEqual(loaded["deploy"]["verification"]["bundle"],
                         "C:\\backup\\Stage_Backing.pedalboard")
        self.assertEqual(loaded["desktop"]["board"], gp.BOARD_TITLE)
        self.assertEqual(loaded["desktop"]["bundle"],
                         "C:\\Users\\x\\MOD Desktop\\pedalboards\\Stage_Backing.pedalboard")
        self.assertEqual(loaded["desktop"]["ttl_name"], "Stage_Backing.ttl")
        self.assertEqual(loaded["desktop"]["note"]["text"], gp.STAGE_NOTE_TEXT)
        self.assertEqual(loaded["rehearsal"]["deploy"]["board"], gp.BAND_BOARD_TITLE)
        self.assertEqual(loaded["rehearsal"]["deploy"]["verification"]["ttl_name"],
                         "Band_Backing.pedalboard/Band_Backing.ttl")
        self.assertEqual(loaded["rehearsal"]["deploy"]["verification"]["bundle"],
                         gp.BAND_BUNDLE)
        self.assertEqual(loaded["rehearsal"]["deploy"]["current_before"], gp.BOARD_BUNDLE)
        self.assertEqual(loaded["rehearsal"]["desktop"]["board"], gp.BAND_BOARD_TITLE)
        self.assertEqual(
            loaded["rehearsal"]["desktop"]["bundle"],
            "C:\\Users\\x\\MOD Desktop\\pedalboards\\Band_Backing.pedalboard")
        self.assertEqual(loaded["rehearsal"]["desktop"]["ttl_name"], "Band_Backing.ttl")
        self.assertEqual(loaded["rehearsal"]["desktop"]["note"]["text"], gp.BAND_NOTE_TEXT)
        self.assertEqual(
            loaded["rehearsal"]["sets"]["whole"]["snapshot_name"],
            "Whole - Rehearsal - " + LABEL)
        self.assertEqual(loaded["desktop_mirror"]["practice"]["note"]["text"], gp.STAGE_NOTE_TEXT)
        self.assertEqual(loaded["desktop_mirror"]["rehearsal"]["note"]["text"], gp.BAND_NOTE_TEXT)
        self.assertEqual(loaded["backing_last"],
                         {"path": "backing/song.flac", "sha256": "abc"})
        gp._save_state(tmp, loaded)
        with open(os.path.join(tmp, "practice.json"), encoding="utf-8") as fh:
            saved = json.load(fh)
        self.assertEqual(saved["deploy"]["board"], gp.BOARD_TITLE)
        self.assertEqual(saved["rehearsal"]["desktop"]["note"]["text"], gp.BAND_NOTE_TEXT)


if __name__ == "__main__":
    unittest.main()
