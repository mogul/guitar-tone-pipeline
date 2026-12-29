#!/usr/bin/env python3
"""Host tests for mirroring Pi-Stomp Pi boards to MOD Desktop."""

import contextlib
import copy
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import guitar_pipeline as gp

SONG = "Green Day - When I Come Around"
WHOLE = "Whole - Rehearsal - WICA"
INTRO = "Intro - Rehearsal - WICA"
VERSE = "Verse - Rehearsal - WICA"


def _write(path, text, binary=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mode = "wb" if binary else "w"
    kwargs = {} if binary else {"encoding": "utf-8"}
    with open(path, mode, **kwargs) as fh:
        fh.write(text)


def _make_install(root, include_audiofile=True, include_audiofile_plus=False):
    nam_ttl = os.path.join(root, "plugins", "neural_amp_modeler.lv2", "neural_amp_modeler.ttl")
    _write(nam_ttl, "<http://github.com/mikeoliphant/neural-amp-modeler-lv2> lv2:minorVersion 2 .\n")
    nam_manifest = os.path.join(root, "plugins", "neural_amp_modeler.lv2", "manifest.ttl")
    _write(nam_manifest, "<%s> a lv2:Plugin .\n" % gp.NAM_URI)
    carla_manifest = os.path.join(root, "plugins", "carla-files.lv2", "manifest.ttl")
    lines = ["<%s> a lv2:Parameter ." % "http://kxstudio.sf.net/carla/file/audio"]
    if include_audiofile:
        lines.append("<%s> a lv2:Plugin ." % gp.AUDIOFILE_URI)
    if include_audiofile_plus:
        lines.append("<%s> a lv2:Plugin ." % gp.AUDIOFILE_PLUS_URI)
    _write(carla_manifest, "\n".join(lines) + "\n")
    notes_manifest = os.path.join(root, "plugins", "notes.lv2", "manifest.ttl")
    _write(notes_manifest, "<%s> a lv2:Plugin .\n" % gp.NOTES_URI)
    return root


def _make_data(root):
    for rel in ("pedalboards", "user-files/NAM Models", "user-files/Audio Tracks"):
        os.makedirs(os.path.join(root, rel), exist_ok=True)
    return root


def _practice_ttl():
    arcs = [
        ("capture_1", "nam/input"),
        ("nam/output", "playback_1"),
        ("nam/output", "playback_2"),
        ("audiofile/lv2_audio_out_1", "playback_1"),
        ("audiofile/lv2_audio_out_2", "playback_2"),
    ]
    lines = [
        "@prefix lv2: <http://lv2plug.in/ns/lv2core#> .",
        "@prefix doap: <http://usefulinc.com/ns/doap#> .",
        "@prefix ingen: <http://drobilla.net/ns/ingen#> .",
        "<>",
        '    doap:name "Stage Backing" ;',
        "    ingen:block <nam> , <audiofile> ;",
        "    ingen:arc _:b1 , _:b2 , _:b3 , _:b4 , _:b5 .",
        "<nam> a ingen:Block ; lv2:prototype <%s> ." % gp.NAM_URI,
        "<audiofile> a ingen:Block ; lv2:prototype <%s> ." % gp.AUDIOFILE_URI,
        "<%s> a lv2:Plugin ." % gp.NAM_URI,
        "<%s> a lv2:Plugin ." % gp.AUDIOFILE_URI,
    ]
    for index, (src, dst) in enumerate(arcs, start=1):
        lines.append("_:b%d ingen:tail <%s> ; ingen:head <%s> ." % (index, src, dst))
    return "\n".join(lines) + "\n"


def _practice_snapshot(name, nam_path, audio_path, levels=(0.0, 0.0)):
    return {
        "name": name,
        "data": {
            "nam": {
                "bypassed": False,
                "parameters": {gp.NAM_MODEL_PARAM: [nam_path, "p"]},
                "ports": {"input_level": levels[0], "output_level": levels[1], "quality_scale": 1.0},
            },
            "audiofile": {
                "bypassed": True,
                "parameters": {gp.AUDIOFILE_PATH_PARAM: [audio_path, "p"]},
                "ports": {"volume": 100.0, "host_sync": 0.0, "loop_mode": 1.0, "enabled": 0.0},
            },
        },
    }


def _practice_source(root, song_dir):
    bundle = os.path.join(root, "source", gp.DESKTOP_BUNDLE_NAME)
    _write(os.path.join(bundle, "Stage_Backing.ttl"), _practice_ttl())
    _write(os.path.join(bundle, "addressings.json"), json.dumps({"/bpm": []}))
    doc = {
        "current": 0,
        "snapshots": [
            _practice_snapshot(
                "Default",
                gp.USER_FILES + "/" + gp.NAM_FOLDER + "/Default.nam",
                gp.USER_FILES + "/" + gp.AUDIO_FOLDER + "/Default.flac",
                levels=(1.5, -0.5)),
            _practice_snapshot(
                "AYGGMW",
                gp.USER_FILES + "/" + gp.NAM_FOLDER + "/Lenny.nam",
                gp.USER_FILES + "/" + gp.AUDIO_FOLDER + "/Lenny.flac"),
            _practice_snapshot(
                "WICA",
                gp.USER_FILES + "/" + gp.NAM_FOLDER + "/old.nam",
                gp.USER_FILES + "/" + gp.AUDIO_FOLDER + "/old.flac"),
        ],
    }
    _write(os.path.join(bundle, "snapshots.json"), json.dumps(doc, indent=2))
    return os.path.join(root, "source")


def _rehearsal_snapshot(name, plus_ports=True):
    data = {
        "nam": {
            "bypassed": False,
            "parameters": {gp.NAM_MODEL_PARAM: [gp.USER_FILES + "/" + gp.NAM_FOLDER + "/old.nam", "p"]},
            "ports": {"input_level": 0.0, "output_level": 0.0, "quality_scale": 1.0},
        }
    }
    ports = {"lv2_freewheel": 0.0, "loop_mode": 1.0, "host_sync": 0.0, "volume": 100.0, "enabled": 0.0}
    if plus_ports:
        ports.update({
            "seek": 0.0, "loop_start": 0.0, "loop_end": 100.0, "keep_loop_on_track": 0.0,
            "quad_channels": 0.0, "view_start": 0.0, "view_end": 100.0, "lv2_cv_out_1": 0.0,
        })
    for role in gp.REHEARSAL_PLAYER_NAMES:
        data[role] = {
            "bypassed": False,
            "parameters": {gp.AUDIOFILE_PATH_PARAM: [
                gp.USER_FILES + "/" + gp.AUDIO_FOLDER + "/old-%s.flac" % role, "p"]},
            "ports": dict(ports),
        }
    data["cycler"] = {"bypassed": False, "parameters": {}, "ports": {"tag": 2.0}}
    data["announcer"] = {"bypassed": False, "parameters": {}, "ports": {"volume": 0.5}}
    return {"name": name, "data": data}


def _rehearsal_ttl():
    lines = [
        "@prefix doap: <http://usefulinc.com/ns/doap#> .",
        "@prefix ingen: <http://drobilla.net/ns/ingen#> .",
        "@prefix lv2: <http://lv2plug.in/ns/lv2core#> .",
        "@prefix pedal: <http://moddevices.com/ns/modpedal#> .",
        "",
        "_:b1",
        "    ingen:tail <capture_1> ;",
        "    ingen:head <nam/input> .",
        "",
        "_:b2",
        "    ingen:tail <nam/output> ;",
        "    ingen:head <playback_1> .",
        "",
        "_:b3",
        "    ingen:tail <nam/output> ;",
        "    ingen:head <playback_2> .",
    ]
    arc_index = 4
    for role in gp.REHEARSAL_PLAYER_NAMES:
        lines += [
            "",
            "_:b%d" % arc_index,
            "    ingen:tail <%s/lv2_audio_out_1> ;" % role,
            "    ingen:head <playback_1> .",
            "",
            "_:b%d" % (arc_index + 1),
            "    ingen:tail <%s/lv2_audio_out_2> ;" % role,
            "    ingen:head <playback_2> .",
        ]
        arc_index += 2
    lines += [
        "",
        "_:b12",
        "    ingen:tail <announcer/out_l> ;",
        "    ingen:head <playback_1> .",
        "",
        "_:b13",
        "    ingen:tail <announcer/out_r> ;",
        "    ingen:head <playback_2> .",
        "",
        "<nam>",
        "    lv2:port <nam/input> , <nam/output> , <nam/input_level> , <nam/output_level> , <nam/quality_scale> , <nam/:bypass> ;",
        "    lv2:prototype <%s> ;" % gp.NAM_URI,
        "    a ingen:Block .",
    ]
    for role in gp.REHEARSAL_PLAYER_NAMES:
        lines += [
            "",
            "<%s>" % role,
            "    lv2:port <%s/lv2_audio_out_1> , <%s/lv2_audio_out_2> , <%s/lv2_freewheel> , <%s/loop_mode> , <%s/host_sync> , <%s/volume> , <%s/enabled> , <%s/seek> , <%s/loop_start> , <%s/loop_end> , <%s/keep_loop_on_track> , <%s/quad_channels> , <%s/lv2_cv_out_1> ;" % (
                role, role, role, role, role, role, role, role, role, role, role, role, role),
            "    lv2:prototype <%s> ;" % gp.AUDIOFILE_PLUS_URI,
            "    a ingen:Block .",
            "",
            "<%s/seek>" % role,
            "    a lv2:InputPort ;",
            "    lv2:symbol \"seek\" .",
            "",
            "<%s/enabled>" % role,
            "    a lv2:InputPort ;",
            "    lv2:symbol \"enabled\" .",
        ]
    lines += [
        "",
        "<cycler>",
        "    lv2:port <cycler/next> , <cycler/run> , <cycler/seek> ;",
        "    lv2:prototype <urn:mogul:stem-cycler> ;",
        "    a ingen:Block .",
        "",
        "<announcer>",
        "    lv2:port <announcer/run> , <announcer/out_l> , <announcer/out_r> ;",
        "    lv2:prototype <urn:mogul:stem-announcer> ;",
        "    a ingen:Block .",
        "",
        "<announcer/out_l>",
        "    a lv2:AudioPort .",
        "",
        "<>",
        '    doap:name "Band Backing" ;',
        "    pedal:addressings <addressings.json> ;",
        "    pedal:screenshot <screenshot.png> ;",
        "    pedal:thumbnail <thumbnail.png> ;",
        "    ingen:arc _:b1 ,",
        "              _:b2 ,",
        "              _:b3 ,",
        "              _:b4 ,",
        "              _:b5 ,",
        "              _:b6 ,",
        "              _:b7 ,",
        "              _:b8 ,",
        "              _:b9 ,",
        "              _:b10 ,",
        "              _:b11 ,",
        "              _:b12 ,",
        "              _:b13 ;",
        "    ingen:block <nam> ,",
        "                <drums> ,",
        "                <bass> ,",
        "                <vocals> ,",
        "                <click> ,",
        "                <cycler> ,",
        "                <announcer> ;",
        "    lv2:port <:bpb> ,",
        "             <:bpm> ;",
        "    a lv2:Plugin , ingen:Graph , pedal:Pedalboard .",
    ]
    return "\n".join(lines) + "\n"


def _rehearsal_source(root):
    bundle = os.path.join(root, "rehearsal_source")
    _write(os.path.join(bundle, "Band_Backing.ttl"), _rehearsal_ttl())
    _write(os.path.join(bundle, "manifest.ttl"), (
        "@prefix ingen: <http://drobilla.net/ns/ingen#> .\n"
        "@prefix lv2: <http://lv2plug.in/ns/lv2core#> .\n"
        "@prefix pedal: <http://moddevices.com/ns/modpedal#> .\n\n"
        "<Band_Backing.ttl> lv2:prototype ingen:GraphPrototype ;\n"
        "    a lv2:Plugin , ingen:Graph , pedal:Pedalboard .\n"))
    _write(os.path.join(bundle, "screenshot.png"), b"\x89PNG screenshot", binary=True)
    _write(os.path.join(bundle, "thumbnail.png"), b"\x89PNG thumbnail", binary=True)
    _write(os.path.join(bundle, "effect-0", "effect.ttl"), (
        "<> lv2:appliesTo <%s> .\n" % gp.STEM_CYCLER_URI))
    _write(os.path.join(bundle, "addressings.json"), json.dumps({
        "/bpm": [],
        "/cv/graph/cycler/run": {
            "name": "Run", "addrs": [
                {"instance": "/graph/announcer", "port": "run"},
                {"instance": "/graph/click", "port": "enabled"},
            ]},
        "/cv/graph/cycler/seek": {
            "name": "Seek", "addrs": [{"instance": "/graph/click", "port": "seek"}]},
    }, indent=2))
    snapshots = [
        _rehearsal_snapshot("Default", plus_ports=False),
        _rehearsal_snapshot("Whole - Rehearsal - AYGGMW"),
        _rehearsal_snapshot("Whole - Rehearsal - When I Come Around"),
        _rehearsal_snapshot("Whole - Rehearsal - WICA"),
        _rehearsal_snapshot("Intro - Rehearsal - WICA"),
    ]
    _write(os.path.join(bundle, "snapshots.json"), json.dumps(
        {"current": 0, "snapshots": snapshots}, indent=2))
    return bundle


def _rehearsal_state(song_dir):
    def entry(key, kind, title, click_name, click_rel):
        return {
            "key": key,
            "kind": kind,
            "snapshot_name": title,
            "snapshot_token": 1,
            "files": {
                "drums": {"file": "Drums.flac", "path": "rehearsal/source/Drums.flac"},
                "bass": {"file": "Bass.flac", "path": "rehearsal/source/Bass.flac"},
                "vocals": {"file": "Vocals.flac", "path": "rehearsal/source/Vocals.flac"},
                "click": {"file": click_name, "path": click_rel},
            },
        }

    return {
        "song": SONG,
        "job_id": "job-wica-1",
        "nam_levels": {"input_level": 1.25, "output_level": -0.75},
        "sets": {
            "whole": entry("whole", "whole", WHOLE, "Click whole.flac", "rehearsal/whole/click.flac"),
            "section:Intro": entry("section:Intro", "section", INTRO, "Click Intro.flac", "rehearsal/section-Intro/click.flac"),
            "section:Verse": entry("section:Verse", "section", VERSE, "Click Verse.flac", "rehearsal/section-Verse/click.flac"),
        },
    }


def _make_song(root, rehearsal=True):
    song_dir = os.path.join(root, "songs", SONG)
    nam = os.path.join(song_dir, "tone", "Green Day - When I Come Around (Tone3000 96546 807422).nam")
    backing = os.path.join(song_dir, "backing", "Green Day - When I Come Around - backing (no guitar).flac")
    _write(nam, json.dumps({
        "version": "0.7.0", "architecture": "SlimmableContainer", "sample_rate": 48000,
        "metadata": {"name": "Marshall SLP1959 DOOKIE/CRUNCH MOD", "gain": 0.786798,
                     "loudness": -14.502982, "gear_type": "amp_cab", "t3k_gear": "amp-cab"},
        "config": {"submodels": []},
    }))
    _write(backing, b"fLaC backing fixture\n", binary=True)
    state = {
        "version": 3,
        "job_id": "job-wica-1",
        "nam": {"path": "tone/Green Day - When I Come Around (Tone3000 96546 807422).nam",
                "file": "Green Day - When I Come Around (Tone3000 96546 807422).nam"},
        "backing": {"flac|guitar": {
            "path": "backing/Green Day - When I Come Around - backing (no guitar).flac",
            "file": "Green Day - When I Come Around - backing (no guitar).flac",
            "format": "flac", "bytes": 20,
            "sha256": hashlib.sha256(b"fLaC backing fixture\n").hexdigest(),
            "stems": ["drums", "bass", "vocals"], "omitted": ["guitar"], "job_id": "job-wica-1",
        }},
        "backing_last": {
            "key": "flac|guitar", "path": "backing/Green Day - When I Come Around - backing (no guitar).flac",
            "format": "flac", "omit": ["guitar"],
        },
    }
    if rehearsal:
        state["rehearsal"] = _rehearsal_state(song_dir)
        for rel in ("rehearsal/source/Drums.flac", "rehearsal/source/Bass.flac",
                    "rehearsal/source/Vocals.flac", "rehearsal/whole/click.flac",
                    "rehearsal/section-Intro/click.flac", "rehearsal/section-Verse/click.flac"):
            _write(os.path.join(song_dir, rel), b"fLaC " + rel.encode("utf-8") + b"\n", binary=True)
    _write(os.path.join(song_dir, "practice.json"), json.dumps(state, indent=2))
    return song_dir, state


class DesktopCapabilitiesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="desktop-mirror-cap-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.install = _make_install(os.path.join(self.tmp, "install"))
        self.data = _make_data(os.path.join(self.tmp, "data"))

    def _args(self, **overrides):
        values = {"mod_desktop_dir": self.install, "mod_data_dir": self.data}
        values.update(overrides)
        return type("Args", (), values)()

    def test_finds_install_plugins_and_data_folders(self):
        caps = gp._desktop_capabilities(self._args())
        self.assertTrue(caps["available"])
        self.assertIn(gp.NAM_URI, caps["uris"])
        self.assertIn(gp.AUDIOFILE_URI, caps["uris"])
        self.assertEqual(caps["paths"]["pedalboards"], os.path.join(self.data, "pedalboards"))

    def test_rejects_missing_install_or_plugins_or_folders(self):
        caps = gp._desktop_capabilities(self._args(mod_desktop_dir=os.path.join(self.tmp, "missing")))
        self.assertFalse(caps["available"])
        self.assertIn("install folder not found", caps["reason"])
        no_audio = _make_install(os.path.join(self.tmp, "no-audio"), include_audiofile=False)
        caps = gp._desktop_capabilities(self._args(mod_desktop_dir=no_audio))
        self.assertFalse(caps["available"])
        self.assertIn("no Audio File plugin", caps["reason"])
        caps = gp._desktop_capabilities(self._args(mod_data_dir=os.path.join(self.tmp, "missing-data")))
        self.assertFalse(caps["available"])
        self.assertIn("data folder not found", caps["reason"])

    def test_accepts_audiofile_plus_only_install(self):
        plus_install = _make_install(os.path.join(self.tmp, "plus"), include_audiofile=False,
                                     include_audiofile_plus=True)
        caps = gp._desktop_capabilities(self._args(mod_desktop_dir=plus_install))
        self.assertTrue(caps["available"])
        self.assertIn(gp.AUDIOFILE_PLUS_URI, caps["uris"])


class RehearsalDesktopMirrorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="desktop-mirror-rehearsal-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.install = _make_install(os.path.join(self.tmp, "install"))
        self.data = _make_data(os.path.join(self.tmp, "data"))
        self.song_dir, self.state = _make_song(self.tmp, rehearsal=True)
        self.source = _rehearsal_source(self.tmp)
        self.user_files = os.path.join(self.data, "user-files")
        self.nam_target = os.path.join(
            self.user_files, gp.NAM_FOLDER,
            "Green Day - When I Come Around (Tone3000 96546 807422).nam")
        self.args = type("Args", (), {
            "song": SONG,
            "songs_dir": os.path.join(self.tmp, "songs"),
            "nam": None,
            "rehearsal_bundle_source": self.source,
            "pistomp": "http://pistomp.invalid:8081",
            "mod_url": "http://127.0.0.1:9",
            "mod_desktop_dir": self.install,
            "mod_data_dir": self.data,
            "user_files": None,
            "pedalboards_dir": None,
        })()

    def test_adapt_keeps_supported_plugins_and_rebuilds_song_snapshots(self):
        source_files = gp._read_bundle_tree(self.source)
        out, info = gp._desktop_adapt_rehearsal_bundle(
            source_files, {gp.NAM_URI, gp.AUDIOFILE_URI}, SONG,
            self.state["rehearsal"], self.user_files, self.nam_target,
            self.state["rehearsal"]["nam_levels"])
        ttl = out[gp.DESKTOP_BAND_TTL_NAME].decode("utf-8")
        self.assertNotIn(gp.STEM_CYCLER_URI, ttl)
        self.assertNotIn(gp.ANNOUNCER_URI, ttl)
        self.assertNotIn(gp.AUDIOFILE_PLUS_URI, ttl)
        self.assertEqual(info["removed_instances"], ["announcer", "cycler"])
        self.assertEqual(info["converted_instances"], ["bass", "click", "drums", "vocals"])
        self.assertEqual(info["kept_instances"], ["bass", "click", "drums", "nam", "vocals"])
        self.assertEqual(info["blocks"], ["nam", "drums", "bass", "vocals", "click", "notes"])
        self.assertEqual(gp._ttl_plugin_instances(gp._ttl_split(ttl)), {
            "nam": gp.NAM_URI,
            "drums": gp.AUDIOFILE_URI,
            "bass": gp.AUDIOFILE_URI,
            "vocals": gp.AUDIOFILE_URI,
            "click": gp.AUDIOFILE_URI,
            "notes": gp.NOTES_URI,
        })
        self.assertIn("<notes>", ttl)
        self.assertIn("<%s>" % gp.NOTES_URI, ttl)
        self.assertNotIn("Audition/Download", ttl)
        self.assertEqual(len(gp._ttl_arc_pairs(gp._ttl_split(ttl))), 11)
        compact = " ".join(ttl.split())
        self.assertNotIn("ingen:tail <announcer/out_l>", compact)
        self.assertNotIn("<drums/seek>", ttl)
        self.assertIn("<drums/enabled>", ttl)
        for role in gp.REHEARSAL_PLAYER_NAMES:
            self.assertIn("ingen:tail <%s/lv2_audio_out_1> ; ingen:head <playback_1> ." % role, compact)
            self.assertIn("ingen:tail <%s/lv2_audio_out_2> ; ingen:head <playback_2> ." % role, compact)
        addr = json.loads(out["addressings.json"])
        self.assertEqual(addr, {"/bpm": []})
        self.assertEqual(info["dropped_addressings"], [
            "/cv/graph/cycler/run", "/cv/graph/cycler/seek"])
        self.assertNotIn("effect-0/effect.ttl", out)
        doc = json.loads(out["snapshots.json"])
        names = [snap["name"] for snap in doc["snapshots"]]
        self.assertEqual(names, [
            "Whole - Rehearsal - AYGGMW", WHOLE, INTRO, VERSE])
        self.assertEqual(doc["current"], names.index(WHOLE))
        whole = doc["snapshots"][names.index(WHOLE)]
        self.assertEqual(set(whole["data"]), set(("nam",) + gp.REHEARSAL_PLAYER_NAMES + ("notes",)))
        self.assertEqual(whole["data"]["notes"]["parameters"][gp.NOTES_TEXT_PARAM],
                         [gp.BAND_NOTE_TEXT, "s"])
        self.assertEqual(whole["data"]["notes"]["parameters"][gp.NOTES_FONT_HEIGHT_PARAM],
                         [gp.NOTES_FONT_HEIGHT, "i"])
        self.assertFalse(whole["data"]["notes"]["bypassed"])
        for snap in doc["snapshots"]:
            self.assertEqual(snap["data"]["notes"]["parameters"][gp.NOTES_TEXT_PARAM][0],
                             gp.BAND_NOTE_TEXT)
        note_text = whole["data"]["notes"]["parameters"][gp.NOTES_TEXT_PARAM][0]
        self.assertIn("BAND BACKING", note_text)
        self.assertIn("drums, bass, vocals and click", note_text)
        self.assertIn("Each player: On/Off", note_text)
        self.assertIn("Section snapshots swap only the click file; stems start at 0.", note_text)
        self.assertLessEqual(len(note_text), 450)
        self.assertNotIn("tone3000", note_text.lower())
        self.assertNotEqual(note_text, gp.STAGE_NOTE_TEXT)
        self.assertEqual(whole["data"]["nam"]["bypassed"], False)
        self.assertEqual(whole["data"]["nam"]["ports"]["input_level"], 1.25)
        self.assertEqual(whole["data"]["nam"]["ports"]["output_level"], -0.75)
        self.assertEqual(whole["data"]["nam"]["parameters"][gp.NAM_MODEL_PARAM][0],
                         os.path.normpath(self.nam_target))
        self.assertTrue(whole["data"]["drums"]["bypassed"])
        self.assertEqual(whole["data"]["drums"]["ports"]["enabled"], 0.0)
        self.assertNotIn("seek", whole["data"]["drums"]["ports"])
        self.assertTrue(whole["data"]["click"]["parameters"][gp.AUDIOFILE_PATH_PARAM][0].endswith(
            os.path.join(gp.AUDIO_FOLDER, "Click whole.flac")))
        intro = doc["snapshots"][names.index(INTRO)]
        self.assertTrue(intro["data"]["click"]["parameters"][gp.AUDIOFILE_PATH_PARAM][0].endswith(
            os.path.join(gp.AUDIO_FOLDER, "Click Intro.flac")))
        ay = doc["snapshots"][names.index("Whole - Rehearsal - AYGGMW")]
        self.assertEqual(ay["data"]["drums"]["bypassed"], True)
        self.assertNotIn("seek", ay["data"]["drums"]["ports"])
        self.assertTrue(ay["data"]["nam"]["parameters"][gp.NAM_MODEL_PARAM][0].startswith(self.user_files))

    def test_adapt_prunes_available_stray_blocks_and_replaces_copied_note(self):
        polluted = os.path.join(self.tmp, "polluted_rehearsal")
        shutil.copytree(self.source, polluted)
        ttl_path = os.path.join(polluted, "Band_Backing.ttl")
        with open(ttl_path, encoding="utf-8") as fh:
            ttl = fh.read()
        ttl = ttl.replace("    ingen:block <nam> ,",
                          "    ingen:block <nam> ,\n                <Eq10> ,\n                <notes> ,")
        ttl = ttl.replace("              _:b13 ;", "              _:b13 ,\n              _:b14 ;")
        stray_blocks = (
            "<Eq10>\n    lv2:prototype <urn:example:eq10> ;\n    a ingen:Block .\n\n"
            "<Eq10/input>\n    a lv2:AudioPort ,\n        lv2:InputPort .\n\n"
            "<notes>\n    lv2:prototype <%s> ;\n    a ingen:Block .\n\n"
            "<notes/:bypass>\n    a lv2:ControlPort ,\n        lv2:InputPort ."
            % gp.NOTES_URI)
        ttl = stray_blocks + "\n\n" + ttl.replace(
            "_:b13\n    ingen:tail <announcer/out_r> ;\n    ingen:head <playback_2> .",
            "_:b13\n    ingen:tail <announcer/out_r> ;\n    ingen:head <playback_2> .\n\n"
            "_:b14\n    ingen:tail <capture_1> ;\n    ingen:head <Eq10/input> .")
        with open(ttl_path, "w", encoding="utf-8") as fh:
            fh.write(ttl)
        snap_path = os.path.join(polluted, "snapshots.json")
        with open(snap_path, encoding="utf-8") as fh:
            snap_doc = json.load(fh)
        for snap in snap_doc["snapshots"]:
            snap["data"]["Eq10"] = {"bypassed": False, "parameters": {}, "ports": {}}
            snap["data"]["notes"] = {
                "bypassed": False,
                "parameters": {
                    gp.NOTES_TEXT_PARAM: [
                        "To use the Neural Amp Modeler, download from tone3000.com", "s"],
                    gp.NOTES_FONT_HEIGHT_PARAM: ["25", "i"],
                },
                "ports": {},
            }
        with open(snap_path, "w", encoding="utf-8") as fh:
            json.dump(snap_doc, fh, indent=2)
        source_files = gp._read_bundle_tree(polluted)
        out, info = gp._desktop_adapt_rehearsal_bundle(
            source_files, {gp.NAM_URI, gp.AUDIOFILE_URI, "urn:example:eq10", gp.NOTES_URI}, SONG,
            self.state["rehearsal"], self.user_files, self.nam_target,
            self.state["rehearsal"]["nam_levels"])
        self.assertIn("Eq10", info["removed_instances"])
        self.assertIn("notes", info["removed_instances"])
        ttl = out[gp.DESKTOP_BAND_TTL_NAME].decode("utf-8")
        self.assertEqual(gp._ttl_plugin_instances(gp._ttl_split(ttl)), {
            "nam": gp.NAM_URI,
            "drums": gp.AUDIOFILE_URI,
            "bass": gp.AUDIOFILE_URI,
            "vocals": gp.AUDIOFILE_URI,
            "click": gp.AUDIOFILE_URI,
            "notes": gp.NOTES_URI,
        })
        self.assertEqual(len(gp._ttl_arc_pairs(gp._ttl_split(ttl))), 11)
        self.assertNotIn("Eq10", ttl)
        self.assertNotIn("tone3000", ttl)
        doc = json.loads(out["snapshots.json"])
        for snap in doc["snapshots"]:
            self.assertEqual(set(snap["data"]), set(("nam",) + gp.REHEARSAL_PLAYER_NAMES + ("notes",)))
            self.assertEqual(snap["data"]["notes"]["parameters"][gp.NOTES_TEXT_PARAM],
                             [gp.BAND_NOTE_TEXT, "s"])
            self.assertNotIn("tone3000", json.dumps(snap))

    def test_verify_rejects_unconverted_plus_ports_or_missing_connection(self):
        source_files = gp._read_bundle_tree(self.source)
        out, info = gp._desktop_adapt_rehearsal_bundle(
            source_files, {gp.NAM_URI, gp.AUDIOFILE_URI}, SONG,
            self.state["rehearsal"], self.user_files, self.nam_target,
            self.state["rehearsal"]["nam_levels"])
        target = os.path.join(self.data, "pedalboards", gp.DESKTOP_BAND_BUNDLE_NAME)
        gp._write_desktop_bundle(out, target)
        for entry in gp._rehearsal_set_entries(self.state["rehearsal"]):
            for role in gp.REHEARSAL_PLAYER_NAMES:
                info_file = entry["files"][role]
                local = os.path.join(self.song_dir, info_file["path"])
                dest = os.path.join(self.user_files, gp.AUDIO_FOLDER, info_file["file"])
                gp._copy_desktop_user_file(local, dest)
        gp._copy_desktop_user_file(
            os.path.join(self.song_dir, self.state["nam"]["path"]), self.nam_target)
        paths = {"user_files": self.user_files, "pedalboards": os.path.join(self.data, "pedalboards")}
        verified = gp._verify_desktop_rehearsal_bundle(
            target, SONG, self.nam_target,
            self.state["rehearsal"]["nam_levels"], self.state["rehearsal"], paths,
            {gp.NAM_URI, gp.AUDIOFILE_URI})
        self.assertEqual(verified["snapshot_names"][-3:], [WHOLE, INTRO, VERSE])
        self.assertEqual(verified["current"], verified["song_snapshots"][WHOLE])
        ttl_path = os.path.join(target, gp.DESKTOP_BAND_TTL_NAME)
        with open(ttl_path, encoding="utf-8") as fh:
            original = fh.read()
        dropped = original.replace(
            "_:b4\n    ingen:tail <drums/lv2_audio_out_1> ;\n    ingen:head <playback_1> .", "")
        self.assertNotEqual(dropped, original)
        with open(ttl_path, "w", encoding="utf-8") as fh:
            fh.write(dropped)
        with self.assertRaises(gp.PipelineError) as ctx:
            gp._verify_desktop_rehearsal_bundle(
                target, SONG, self.nam_target,
                self.state["rehearsal"]["nam_levels"], self.state["rehearsal"], paths,
                {gp.NAM_URI, gp.AUDIOFILE_URI})
        self.assertIn("missing connection drums/lv2_audio_out_1 -> playback_1", str(ctx.exception))

    def test_keeps_audiofile_plus_instances_when_desktop_has_plus(self):
        source_files = gp._read_bundle_tree(self.source)
        out, info = gp._desktop_adapt_rehearsal_bundle(
            source_files, {gp.NAM_URI, gp.AUDIOFILE_PLUS_URI}, SONG,
            self.state["rehearsal"], self.user_files, self.nam_target,
            self.state["rehearsal"]["nam_levels"])
        self.assertEqual(info["converted_instances"], [])
        self.assertEqual(info["removed_instances"], ["announcer", "cycler"])
        self.assertIn(gp.AUDIOFILE_PLUS_URI, out[gp.DESKTOP_BAND_TTL_NAME].decode("utf-8"))
        doc = json.loads(out["snapshots.json"])
        whole = doc["snapshots"][doc["current"]]
        self.assertIn("seek", whole["data"]["drums"]["ports"])

    def test_mirror_stages_board_files_and_state_without_running_desktop(self):
        record = gp._mirror_rehearsal_to_desktop(self.args, self.song_dir, SONG, self.state)
        self.assertEqual(record["status"], "mirrored")
        self.assertEqual(record["nam_capture"]["name"], "Marshall SLP1959 DOOKIE/CRUNCH MOD")
        self.assertEqual(record["tone_warnings"], [])
        target = os.path.join(self.data, "pedalboards", gp.DESKTOP_BAND_BUNDLE_NAME)
        self.assertTrue(os.path.isdir(target))
        self.assertEqual(record["bundle"], os.path.normpath(target))
        self.assertEqual(record["bundle_action"], "written")
        self.assertTrue(os.path.isfile(os.path.join(target, gp.DESKTOP_BAND_TTL_NAME)))
        self.assertTrue(os.path.isfile(os.path.join(target, "snapshots.json")))
        self.assertFalse(record["live"]["available"])
        self.assertEqual(record["removed_instances"], ["announcer", "cycler"])
        for entry in gp._rehearsal_set_entries(self.state["rehearsal"]):
            for role in gp.REHEARSAL_PLAYER_NAMES:
                info = entry["files"][role]
                staged = os.path.join(self.user_files, gp.AUDIO_FOLDER, info["file"])
                self.assertTrue(os.path.isfile(staged))
                with open(staged, "rb") as fh:
                    staged_bytes = fh.read()
                with open(os.path.join(self.song_dir, info["path"]), "rb") as fh:
                    source_bytes = fh.read()
                self.assertEqual(staged_bytes, source_bytes)
        with open(os.path.join(self.song_dir, "practice.json"), encoding="utf-8") as fh:
            saved = json.load(fh)
        self.assertEqual(saved["rehearsal"]["desktop"]["status"], "mirrored")
        self.assertEqual(saved["desktop_mirror"]["rehearsal"]["status"], "mirrored")
        second = gp._mirror_rehearsal_to_desktop(self.args, self.song_dir, SONG, saved)
        self.assertEqual(second["status"], "mirrored")
        self.assertEqual(second["bundle_action"], "unchanged")

    def test_mirror_skips_without_supported_desktop_or_files(self):
        self.args.mod_desktop_dir = os.path.join(self.tmp, "no-desktop")
        record = gp._mirror_rehearsal_to_desktop(self.args, self.song_dir, SONG, self.state)
        self.assertEqual(record["status"], "skipped")
        self.assertIn("install folder not found", record["reason"])
        self.assertFalse(os.path.exists(os.path.join(
            self.data, "pedalboards", gp.DESKTOP_BAND_BUNDLE_NAME)))
        with open(os.path.join(self.song_dir, "practice.json"), encoding="utf-8") as fh:
            saved = json.load(fh)
        self.assertEqual(saved["rehearsal"]["desktop"]["status"], "skipped")

    def test_mirror_records_failure_and_writes_nothing_when_bundle_source_missing(self):
        self.args.rehearsal_bundle_source = os.path.join(self.tmp, "missing-bundle")
        record = gp._mirror_rehearsal_to_desktop(self.args, self.song_dir, SONG, self.state)
        self.assertEqual(record["status"], "failed")
        self.assertIn("not found", record["error"])
        with open(os.path.join(self.song_dir, "practice.json"), encoding="utf-8") as fh:
            saved = json.load(fh)
        self.assertEqual(saved["rehearsal"]["desktop"]["status"], "failed")

    def test_cmd_rehearsal_mirrors_the_deployed_sets(self):
        args = type("Args", (), {
            "song": SONG,
            "songs_dir": os.path.join(self.tmp, "songs"),
            "job": "job-wica-1",
            "sections": "sections.json",
            "section": [],
            "nam": None,
            "dry_run": False,
            "prune_uploads_only": False,
            "rollback": False,
            "stemdeck": "http://stemdeck.invalid:8000",
            "pistomp": "http://pistomp.invalid:8081",
            "rehearsal_bundle_source": self.source,
            "mod_url": "http://127.0.0.1:9",
            "mod_desktop_dir": self.install,
            "mod_data_dir": self.data,
            "user_files": None,
            "pedalboards_dir": None,
        })()
        sections = [{"name": "Intro", "start": 0.0, "end": 10.0},
                    {"name": "Verse", "start": 10.0, "end": 20.0}]
        expected_entries = {key: copy.deepcopy(value)
                            for key, value in self.state["rehearsal"]["sets"].items()}

        def fake_assemble(song_dir, song_title, state, job_id, stem_info, plan,
                          section=None, ffmpeg=None, ffprobe=None):
            key = "whole" if section is None else "section:" + section["name"]
            return copy.deepcopy(expected_entries[key])

        def fake_deploy(song_dir, song_title, state, entries, args, nam_path,
                        base, file_base, hostname, opener):
            return {
                "board": gp.BAND_BOARD_TITLE,
                "bundle": gp.BAND_BUNDLE,
                "snapshots": [{"name": e["snapshot_name"]} for e in entries],
                "nam_target": gp.USER_FILES + "/" + gp.NAM_FOLDER + "/" + os.path.basename(nam_path),
                "verification": {"snapshot_names": [e["snapshot_name"] for e in entries]},
                "nam_levels": {"input_level": 1.25, "output_level": -0.75},
            }

        def fake_json(opener, method, url, payload=None, timeout=60, ok=(200, 201)):
            if url.endswith("/beats"):
                return {"bars": []}
            if url.startswith("http://127.0.0.1:9"):
                raise gp.PipelineError("cannot reach %s" % url)
            raise AssertionError("unexpected JSON request %s %s" % (method, url))

        patches = [
            mock.patch.object(gp, "_get_job", return_value={"status": "done", "duration": 180.0}),
            mock.patch.object(gp, "_read_sections_doc", return_value={}),
            mock.patch.object(gp, "_rehearsal_sections_ordered", return_value=sections),
            mock.patch.object(gp, "_bar_grid", return_value=[(0, 0, 4, 4)]),
            mock.patch.object(gp, "_json_request", side_effect=fake_json),
            mock.patch.object(gp, "_ensure_export_stems", return_value={
                "sample_rate": 44100, "channels": 2, "frames": 1000}),
            mock.patch.object(gp, "_plan_rehearsal_set", return_value={}),
            mock.patch.object(gp, "_assemble_rehearsal_set", side_effect=fake_assemble),
            mock.patch.object(gp, "_deploy_rehearsal", side_effect=fake_deploy),
        ]
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            gp.cmd_rehearsal(args)
        with open(os.path.join(self.song_dir, "practice.json"), encoding="utf-8") as fh:
            saved = json.load(fh)
        self.assertEqual(saved["rehearsal"]["deploy"]["board"], gp.BAND_BOARD_TITLE)
        self.assertEqual(saved["rehearsal"]["desktop"]["status"], "mirrored")
        target = os.path.join(self.data, "pedalboards", gp.DESKTOP_BAND_BUNDLE_NAME)
        self.assertTrue(os.path.isfile(os.path.join(target, gp.DESKTOP_BAND_TTL_NAME)))
        with open(os.path.join(target, "snapshots.json"), encoding="utf-8") as fh:
            names = [snap["name"] for snap in json.load(fh)["snapshots"]]
        self.assertEqual(names[-3:], [WHOLE, INTRO, VERSE])


class DesktopBoardLookupTests(unittest.TestCase):
    def test_finds_rehearsal_board_by_bundle_path_not_practice_title(self):
        boards = [
            {"title": gp.BOARD_TITLE, "bundle": os.path.join("C:\\data", gp.DESKTOP_BUNDLE_NAME)},
            {"title": gp.BAND_BOARD_TITLE, "bundle": os.path.join("C:\\data", gp.DESKTOP_BAND_BUNDLE_NAME)},
        ]
        target = os.path.join("C:\\data", gp.DESKTOP_BAND_BUNDLE_NAME)
        board = gp._desktop_find_board(boards, target)
        self.assertEqual(board["title"], gp.BAND_BOARD_TITLE)
        self.assertIsNone(gp._desktop_find_board([boards[0]], target))
        practice = gp._desktop_find_board(
            [{"title": "Stage Backing", "bundle": os.path.join("C:\\data", gp.DESKTOP_BUNDLE_NAME)}],
            os.path.join("C:\\data", gp.DESKTOP_BUNDLE_NAME))
        self.assertEqual(practice["title"], gp.BOARD_TITLE)


class DesktopBundleWriteTests(unittest.TestCase):
    def test_updates_loaded_bundle_folder_in_place_when_rename_is_denied(self):
        tmp = tempfile.mkdtemp(prefix="desktop-bundle-write-")
        self.addCleanup(shutil.rmtree, tmp, True)
        target = os.path.join(tmp, "Stage_Backing.pedalboard")
        os.makedirs(target)
        _write(os.path.join(target, "old.txt"), "old")
        _write(os.path.join(target, "Stage_Backing.ttl"), "old ttl")
        real_replace = os.replace

        def fake_replace(src, dst):
            if os.path.normcase(os.path.abspath(src)) == os.path.normcase(os.path.abspath(target)):
                raise PermissionError(13, "Access is denied", src)
            return real_replace(src, dst)

        with mock.patch.object(gp.os, "replace", side_effect=fake_replace):
            gp._write_desktop_bundle({
                "Stage_Backing.ttl": b"new ttl",
                "snapshots.json": b"{\"snapshots\": []}",
            }, target)
        self.assertEqual(sorted(os.listdir(target)), ["Stage_Backing.ttl", "snapshots.json"])
        with open(os.path.join(target, "Stage_Backing.ttl"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "new ttl")
        with open(os.path.join(target, "snapshots.json"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "{\"snapshots\": []}")
        leftovers = [name for name in os.listdir(tmp) if name != "Stage_Backing.pedalboard"]
        self.assertEqual(leftovers, [])


class PracticeDesktopMirrorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="desktop-mirror-practice-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.install = _make_install(os.path.join(self.tmp, "install"))
        self.data = _make_data(os.path.join(self.tmp, "data"))
        self.song_dir, self.state = _make_song(self.tmp, rehearsal=False)
        self.source = _practice_source(self.tmp, self.song_dir)
        self.args = type("Args", (), {
            "song": SONG,
            "songs_dir": os.path.join(self.tmp, "songs"),
            "nam": None,
            "backing": None,
            "bundle_source": self.source,
            "pistomp": "http://pistomp.invalid:8081",
            "mod_url": "http://127.0.0.1:9",
            "mod_desktop_dir": self.install,
            "mod_data_dir": self.data,
            "user_files": None,
            "pedalboards_dir": None,
        })()

    def test_practice_mirror_stages_song_snapshot_and_record(self):
        record = gp._mirror_practice_to_desktop(self.args, self.song_dir, SONG, self.state)
        self.assertEqual(record["status"], "mirrored")
        bundle = os.path.join(self.data, "pedalboards", gp.DESKTOP_BUNDLE_NAME)
        with open(os.path.join(bundle, "snapshots.json"), encoding="utf-8") as fh:
            doc = json.load(fh)
        self.assertEqual([s["name"] for s in doc["snapshots"]], ["AYGGMW", "WICA"])
        self.assertEqual(doc["current"], 1)
        for snap in doc["snapshots"]:
            self.assertEqual(set(snap["data"]), {"nam", "audiofile", "notes"})
            self.assertEqual(snap["data"]["notes"]["parameters"][gp.NOTES_TEXT_PARAM],
                             [gp.STAGE_NOTE_TEXT, "s"])
        note_text = doc["snapshots"][0]["data"]["notes"]["parameters"][gp.NOTES_TEXT_PARAM][0]
        self.assertIn("STAGE BACKING", note_text)
        self.assertIn("Audio File: pick the track under Tracks", note_text)
        self.assertIn("Snapshots pick the song.", note_text)
        self.assertLessEqual(len(note_text), 450)
        self.assertNotIn("tone3000", note_text.lower())
        self.assertNotEqual(note_text, gp.BAND_NOTE_TEXT)
        with open(os.path.join(bundle, "Stage_Backing.ttl"), encoding="utf-8") as fh:
            ttl = fh.read()
        self.assertEqual(gp._ttl_plugin_instances(gp._ttl_split(ttl)), {
            "nam": gp.NAM_URI, "audiofile": gp.AUDIOFILE_URI, "notes": gp.NOTES_URI})
        self.assertEqual(len(gp._ttl_arc_pairs(gp._ttl_split(ttl))), 5)
        self.assertTrue(os.path.isfile(os.path.join(
            self.data, "user-files", gp.NAM_FOLDER,
            "Green Day - When I Come Around (Tone3000 96546 807422).nam")))
        self.assertTrue(os.path.isfile(os.path.join(
            self.data, "user-files", gp.AUDIO_FOLDER,
            "Green Day - When I Come Around - backing (no guitar).flac")))
        with open(os.path.join(self.song_dir, "practice.json"), encoding="utf-8") as fh:
            saved = json.load(fh)
        self.assertEqual(saved["desktop"]["snapshot_name"], "WICA")
        self.assertEqual(saved["desktop"]["snapshot_index"], 1)
        self.assertEqual(saved["desktop"]["removed_instances"], [])
        self.assertEqual(saved["desktop"]["blocks"], ["nam", "audiofile", "notes"])
        self.assertEqual(saved["desktop"]["note"]["text"], gp.STAGE_NOTE_TEXT)
        self.assertEqual(saved["desktop"]["nam_capture"]["name"], "Marshall SLP1959 DOOKIE/CRUNCH MOD")
        self.assertFalse(saved["desktop"]["nam_capture"]["near_linear"])
        self.assertEqual(saved["desktop"]["tone_warnings"], [])
        self.assertEqual(saved["desktop_mirror"]["practice"]["status"], "mirrored")
        self.assertFalse(saved["desktop"]["live"]["available"])

    def test_practice_mirror_prunes_stray_blocks_and_replaces_copied_note(self):
        polluted = os.path.join(self.tmp, "polluted-practice")
        shutil.copytree(self.source, polluted)
        bundle_src = os.path.join(polluted, gp.DESKTOP_BUNDLE_NAME)
        ttl_path = os.path.join(bundle_src, "Stage_Backing.ttl")
        with open(ttl_path, encoding="utf-8") as fh:
            ttl = fh.read()
        ttl = ttl.replace(
            "    ingen:block <nam> , <audiofile> ;",
            "    ingen:block <nam> , <audiofile> , <Eq10> , <notes> ;")
        ttl = ttl.replace(
            "    ingen:arc _:b1 , _:b2 , _:b3 , _:b4 , _:b5 .",
            "    ingen:arc _:b1 , _:b2 , _:b3 , _:b4 , _:b5 , _:b6 , _:b7 .")
        ttl += ("\n<Eq10> a ingen:Block ; lv2:prototype <urn:example:eq10> .\n"
                "<Eq10/input> a lv2:AudioPort , lv2:InputPort .\n"
                "<notes> a ingen:Block ; lv2:prototype <%s> .\n"
                "_:b6 ingen:tail <capture_1> ; ingen:head <Eq10/input> .\n"
                "_:b7 ingen:tail <notes/out> ; ingen:head <playback_1> .\n" % gp.NOTES_URI)
        with open(ttl_path, "w", encoding="utf-8") as fh:
            fh.write(ttl)
        snap_path = os.path.join(bundle_src, "snapshots.json")
        with open(snap_path, encoding="utf-8") as fh:
            snap_doc = json.load(fh)
        for snap in snap_doc["snapshots"]:
            snap["data"]["Eq10"] = {"bypassed": False, "parameters": {}, "ports": {}}
            snap["data"]["notes"] = {
                "bypassed": False,
                "parameters": {
                    gp.NOTES_TEXT_PARAM: ["Audition/Download from tone3000.com", "s"],
                    gp.NOTES_FONT_HEIGHT_PARAM: ["25", "i"],
                },
                "ports": {},
            }
        with open(snap_path, "w", encoding="utf-8") as fh:
            json.dump(snap_doc, fh, indent=2)
        addr_path = os.path.join(bundle_src, "addressings.json")
        with open(addr_path, "w", encoding="utf-8") as fh:
            json.dump({"/bpm": [], "/cv/graph/Eq10/level": {
                "name": "Stray", "addrs": [{"instance": "/graph/Eq10", "port": "level"}]}}, fh)
        args = copy.copy(self.args)
        args.bundle_source = polluted
        record = gp._mirror_practice_to_desktop(args, self.song_dir, SONG, self.state)
        self.assertEqual(record["status"], "mirrored")
        bundle = os.path.join(self.data, "pedalboards", gp.DESKTOP_BUNDLE_NAME)
        with open(os.path.join(bundle, "Stage_Backing.ttl"), encoding="utf-8") as fh:
            staged_ttl = fh.read()
        self.assertEqual(gp._ttl_plugin_instances(gp._ttl_split(staged_ttl)), {
            "nam": gp.NAM_URI, "audiofile": gp.AUDIOFILE_URI, "notes": gp.NOTES_URI})
        self.assertEqual(gp._ttl_arc_pairs(gp._ttl_split(staged_ttl)), [
            ("capture_1", "nam/input"),
            ("nam/output", "playback_1"),
            ("nam/output", "playback_2"),
            ("audiofile/lv2_audio_out_1", "playback_1"),
            ("audiofile/lv2_audio_out_2", "playback_2"),
        ])
        self.assertNotIn("Eq10", staged_ttl)
        self.assertNotIn("tone3000", staged_ttl)
        with open(os.path.join(bundle, "snapshots.json"), encoding="utf-8") as fh:
            staged_doc = json.load(fh)
        for snap in staged_doc["snapshots"]:
            self.assertEqual(set(snap["data"]), {"nam", "audiofile", "notes"})
            self.assertEqual(snap["data"]["notes"]["parameters"][gp.NOTES_TEXT_PARAM],
                             [gp.STAGE_NOTE_TEXT, "s"])
            self.assertNotIn("tone3000", json.dumps(snap))
        with open(os.path.join(bundle, "addressings.json"), encoding="utf-8") as fh:
            self.assertEqual(sorted(json.load(fh)), ["/bpm"])
        with open(os.path.join(self.song_dir, "practice.json"), encoding="utf-8") as fh:
            saved = json.load(fh)
        self.assertIn("Eq10", saved["desktop"]["removed_instances"])
        self.assertIn("notes", saved["desktop"]["removed_instances"])
        self.assertEqual(saved["desktop"]["note"]["text"], gp.STAGE_NOTE_TEXT)

    def test_practice_mirror_accepts_legacy_bundle_source_and_writes_new_ttl(self):
        legacy_root = os.path.join(self.tmp, "legacy-source")
        legacy_bundle = os.path.join(
            legacy_root, "data", ".pedalboards", gp.LEGACY_DESKTOP_BUNDLE_NAME)
        shutil.copytree(self.source, legacy_root)
        src_bundle = os.path.join(legacy_root, gp.DESKTOP_BUNDLE_NAME)
        os.makedirs(os.path.dirname(legacy_bundle), exist_ok=True)
        os.rename(src_bundle, legacy_bundle)
        old_ttl_path = os.path.join(legacy_bundle, "Stage_Backing.ttl")
        with open(old_ttl_path, encoding="utf-8") as fh:
            old_ttl = fh.read()
        with open(old_ttl_path, "w", encoding="utf-8") as fh:
            fh.write(old_ttl.replace(
                'doap:name "Stage Backing"', 'doap:name "Practice Backing"'))
        os.rename(old_ttl_path, os.path.join(legacy_bundle, "Practice_Backing.ttl"))
        args = copy.copy(self.args)
        args.bundle_source = legacy_root
        record = gp._mirror_practice_to_desktop(args, self.song_dir, SONG, self.state)
        self.assertEqual(record["status"], "mirrored")
        target = os.path.join(self.data, "pedalboards", gp.DESKTOP_BUNDLE_NAME)
        self.assertTrue(os.path.isfile(os.path.join(target, gp.DESKTOP_STAGE_TTL_NAME)))
        self.assertFalse(os.path.exists(os.path.join(target, gp.LEGACY_DESKTOP_TTL_NAME)))
        with open(os.path.join(target, gp.DESKTOP_STAGE_TTL_NAME), encoding="utf-8") as fh:
            new_ttl = fh.read()
        self.assertIn('doap:name "Stage Backing"', new_ttl)
        self.assertNotIn("Practice Backing", new_ttl)
        with open(os.path.join(target, "manifest.ttl"), encoding="utf-8") as fh:
            manifest = fh.read()
        self.assertIn("<%s>" % gp.DESKTOP_STAGE_TTL_NAME, manifest)

    def test_practice_mirror_skips_when_desktop_unavailable(self):
        self.args.mod_desktop_dir = os.path.join(self.tmp, "no-desktop")
        record = gp._mirror_practice_to_desktop(self.args, self.song_dir, SONG, self.state)
        self.assertEqual(record["status"], "skipped")
        self.assertFalse(os.path.exists(os.path.join(
            self.data, "pedalboards", gp.DESKTOP_BUNDLE_NAME)))
        with open(os.path.join(self.song_dir, "practice.json"), encoding="utf-8") as fh:
            saved = json.load(fh)
        self.assertEqual(saved["desktop_mirror"]["practice"]["status"], "skipped")

    def test_practice_mirror_records_failure_when_bundle_write_is_denied(self):
        with mock.patch.object(gp, "_write_desktop_bundle", side_effect=PermissionError("access denied")):
            record = gp._mirror_practice_to_desktop(self.args, self.song_dir, SONG, self.state)
        self.assertEqual(record["status"], "failed")
        self.assertIn("access denied", record["error"])
        with open(os.path.join(self.song_dir, "practice.json"), encoding="utf-8") as fh:
            saved = json.load(fh)
        self.assertEqual(saved["desktop_mirror"]["practice"]["status"], "failed")
        self.assertNotIn("desktop", saved)

    def test_cmd_deploy_mirrors_the_saved_practice_snapshot(self):
        args = type("Args", (), {
            "song": SONG,
            "songs_dir": os.path.join(self.tmp, "songs"),
            "nam": None,
            "backing": None,
            "bundle_source": self.source,
            "pistomp": "http://pistomp.invalid:8081",
            "backups_dir": os.path.join(self.tmp, "backups"),
            "mod_url": "http://127.0.0.1:9",
            "mod_desktop_dir": self.install,
            "mod_data_dir": self.data,
            "user_files": None,
            "pedalboards_dir": None,
            "dry_run": False,
        })()
        nam_path = os.path.join(self.song_dir, self.state["nam"]["path"])
        backing_path = os.path.join(self.song_dir, self.state["backing_last"]["path"])
        nam_target = gp.USER_FILES + "/" + gp.NAM_FOLDER + "/" + os.path.basename(nam_path)
        audio_target = gp.USER_FILES + "/" + gp.AUDIO_FOLDER + "/" + os.path.basename(backing_path)

        def fake_json(opener, method, url, payload=None, timeout=60, ok=(200, 201)):
            if url == "http://pistomp.invalid:8081/pedalboard/list":
                return [{"title": gp.BOARD_TITLE, "bundle": gp.BOARD_BUNDLE, "broken": False}]
            if url.startswith("http://127.0.0.1:9"):
                raise gp.PipelineError("cannot reach %s" % url)
            raise AssertionError("unexpected JSON request %s %s" % (method, url))

        def fake_request(opener, method, url, data=None, headers=None, timeout=60):
            if url == "http://pistomp.invalid:8081/pedalboard/current":
                return 200, {}, b""
            if url == "http://pistomp.invalid:8081/pedalboard/save":
                return 200, {}, json.dumps({"ok": True, "bundlepath": gp.BOARD_BUNDLE}).encode("utf-8")
            raise AssertionError("unexpected request %s %s" % (method, url))

        patches = [
            mock.patch.object(gp, "_json_request", side_effect=fake_json),
            mock.patch.object(gp, "_request", side_effect=fake_request),
            mock.patch.object(gp, "_upload_user_file", return_value=("uploaded", "http://upload.invalid")),
            mock.patch.object(gp, "_read_base_nam_levels", return_value={"input_level": 1.5, "output_level": -0.5}),
            mock.patch.object(gp, "_materialize_snapshot", return_value={
                "snapshot_index": 1, "updated_existing": False, "midi_learn": "saved",
                "audio_outputs": {"length": 215.0, "num_channels": 2},
                "nam_echo": "nam echo", "audio_echo": "audio echo"}),
            mock.patch.object(gp, "_remove_default_snapshot", return_value={
                "removed": False, "removed_names": [], "song_index": 1}),
            mock.patch.object(gp, "_verify_bundle", return_value={
                "snapshot_index": 1, "nam_path": nam_target, "audio_path": audio_target,
                "audio_ports": {"enabled": 0.0, "volume": 100.0, "host_sync": 0.0, "loop_mode": 1.0},
                "nam_levels": {"input_level": 1.5, "output_level": -0.5},
                "ttl_name": "Stage_Backing.ttl", "addressings_json_keys": ["/bpm"]}),
            mock.patch.object(gp, "_run_fresh_backup", return_value={
                "dir": os.path.join(self.tmp, "backup"), "boards": 1, "archive_sha256": "abc"}),
        ]
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            gp.cmd_deploy(args)
        with open(os.path.join(self.song_dir, "practice.json"), encoding="utf-8") as fh:
            saved = json.load(fh)
        self.assertEqual(saved["deploy"]["snapshot_name"], "WICA")
        self.assertEqual(saved["desktop"]["snapshot_name"], "WICA")
        self.assertEqual(saved["desktop_mirror"]["practice"]["status"], "mirrored")
        target = os.path.join(self.data, "pedalboards", gp.DESKTOP_BUNDLE_NAME)
        with open(os.path.join(target, "snapshots.json"), encoding="utf-8") as fh:
            doc = json.load(fh)
        self.assertEqual([snap["name"] for snap in doc["snapshots"]], ["AYGGMW", "WICA"])
        self.assertEqual(doc["current"], 1)


class BoardRenameMigrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="desktop-board-rename-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.pedalboards = os.path.join(self.tmp, "pedalboards")
        os.makedirs(self.pedalboards)

    def _old_practice_bundle(self):
        target = os.path.join(self.pedalboards, gp.LEGACY_DESKTOP_BUNDLE_NAME)
        _write(os.path.join(target, "Practice_Backing.ttl"),
               _practice_ttl().replace('doap:name "Stage Backing"', 'doap:name "Practice Backing"'))
        _write(os.path.join(target, "manifest.ttl"),
               gp._desktop_manifest_text(gp.LEGACY_DESKTOP_TTL_NAME))
        _write(os.path.join(target, "screens", "keep.png"), b"png", binary=True)
        _write(os.path.join(target, "snapshots.json"), json.dumps({
            "current": 1,
            "snapshots": [
                _practice_snapshot("AYGGMW", "old.nam", "old.flac"),
                _practice_snapshot("WICA", "old2.nam", "old2.flac"),
            ],
        }, indent=2))
        _write(os.path.join(target, "addressings.json"), '{"/bpm": []}\n')
        return target

    def _old_rehearsal_bundle(self):
        target = os.path.join(self.pedalboards, gp.LEGACY_DESKTOP_BAND_BUNDLE_NAME)
        _write(os.path.join(target, "Rehearsal_Backin.ttl"),
               _rehearsal_ttl().replace('doap:name "Band Backing"', 'doap:name "Rehearsal Backing"'))
        _write(os.path.join(target, "Rehearsal_Backing.ttl"),
               _rehearsal_ttl().replace('doap:name "Band Backing"', 'doap:name "Rehearsal Backing"')
               + "\n# stale duplicate main TTL\n")
        _write(os.path.join(target, "manifest.ttl"),
               gp._desktop_manifest_text("Rehearsal_Backin.ttl"))
        _write(os.path.join(target, "snapshots.json"), json.dumps({
            "current": 0,
            "snapshots": [
                {"name": WHOLE, "data": {"nam": {}}},
                {"name": INTRO, "data": {"nam": {}}},
            ],
        }, indent=2))
        _write(os.path.join(target, "addressings.json"), '{"/bpm": []}\n')
        return target

    def test_migrates_practice_desktop_board_preserving_snapshots(self):
        old_dir = self._old_practice_bundle()
        with open(os.path.join(old_dir, "addressings.json"), "rb") as fh:
            before_addr = fh.read()
        result = gp._migrate_desktop_board_dir(
            self.pedalboards, gp.LEGACY_DESKTOP_BUNDLE_NAME, gp.DESKTOP_BUNDLE_NAME,
            gp.BOARD_TITLE, gp.STAGE_NOTE_TEXT, gp.LEGACY_BOARD_TITLE)
        new_dir = os.path.join(self.pedalboards, gp.DESKTOP_BUNDLE_NAME)
        self.assertEqual(result["status"], "migrated")
        self.assertEqual(result["ttl_name"], gp.DESKTOP_STAGE_TTL_NAME)
        self.assertEqual(result["snapshot_names"], ["AYGGMW", "WICA"])
        self.assertEqual(result["current"], 1)
        self.assertFalse(os.path.exists(old_dir))
        self.assertTrue(os.path.isfile(os.path.join(new_dir, gp.DESKTOP_STAGE_TTL_NAME)))
        self.assertFalse(os.path.exists(os.path.join(new_dir, "Practice_Backing.ttl")))
        with open(os.path.join(new_dir, "addressings.json"), "rb") as fh:
            self.assertEqual(fh.read(), before_addr)
        with open(os.path.join(new_dir, "manifest.ttl"), encoding="utf-8") as fh:
            manifest = fh.read()
        self.assertIn("<%s>" % gp.DESKTOP_STAGE_TTL_NAME, manifest)
        self.assertNotIn("Practice_Backing.ttl", manifest)
        with open(os.path.join(new_dir, gp.DESKTOP_STAGE_TTL_NAME), encoding="utf-8") as fh:
            ttl = fh.read()
        self.assertIn('doap:name "Stage Backing"', ttl)
        self.assertTrue(os.path.isfile(os.path.join(new_dir, "screens", "keep.png")))
        with open(os.path.join(new_dir, "snapshots.json"), encoding="utf-8") as fh:
            doc = json.load(fh)
        self.assertEqual([s["name"] for s in doc["snapshots"]], ["AYGGMW", "WICA"])
        for snap in doc["snapshots"]:
            self.assertEqual(snap["data"]["notes"]["parameters"][gp.NOTES_TEXT_PARAM][0],
                             gp.STAGE_NOTE_TEXT)

    def test_migrates_rehearsal_desktop_board_with_stale_old_ttl(self):
        old_dir = self._old_rehearsal_bundle()
        result = gp._migrate_desktop_board_dir(
            self.pedalboards, gp.LEGACY_DESKTOP_BAND_BUNDLE_NAME, gp.DESKTOP_BAND_BUNDLE_NAME,
            gp.BAND_BOARD_TITLE, gp.BAND_NOTE_TEXT, gp.LEGACY_BAND_BOARD_TITLE)
        new_dir = os.path.join(self.pedalboards, gp.DESKTOP_BAND_BUNDLE_NAME)
        self.assertEqual(result["snapshot_names"], [WHOLE, INTRO])
        self.assertEqual(result["current"], 0)
        self.assertFalse(os.path.exists(old_dir))
        self.assertTrue(os.path.isfile(os.path.join(new_dir, gp.DESKTOP_BAND_TTL_NAME)))
        self.assertFalse(os.path.exists(os.path.join(new_dir, "Rehearsal_Backin.ttl")))
        self.assertFalse(os.path.exists(os.path.join(new_dir, "Rehearsal_Backing.ttl")))
        with open(os.path.join(new_dir, gp.DESKTOP_BAND_TTL_NAME), encoding="utf-8") as fh:
            migrated_ttl = fh.read()
        self.assertIn('doap:name "Band Backing"', migrated_ttl)
        self.assertNotIn("stale duplicate", migrated_ttl)
        with open(os.path.join(new_dir, "manifest.ttl"), encoding="utf-8") as fh:
            manifest = fh.read()
        self.assertIn("<%s>" % gp.DESKTOP_BAND_TTL_NAME, manifest)
        self.assertNotIn("Rehearsal_Backin.ttl", manifest)
        with open(os.path.join(new_dir, "snapshots.json"), encoding="utf-8") as fh:
            doc = json.load(fh)
        self.assertEqual([s["name"] for s in doc["snapshots"]], [WHOLE, INTRO])
        for snap in doc["snapshots"]:
            self.assertEqual(snap["data"]["notes"]["parameters"][gp.NOTES_TEXT_PARAM][0],
                             gp.BAND_NOTE_TEXT)

    def test_legacy_named_source_adapts_to_new_practice_title_and_note(self):
        backup = os.path.join(self.tmp, "backup")
        legacy_dir = os.path.join(backup, "data", ".pedalboards", gp.LEGACY_DESKTOP_BUNDLE_NAME)
        _write(os.path.join(legacy_dir, "Practice_Backing.ttl"),
               _practice_ttl().replace('doap:name "Stage Backing"', 'doap:name "Practice Backing"'))
        _write(os.path.join(legacy_dir, "snapshots.json"),
               json.dumps({"current": 0, "snapshots": [{"name": "WICA", "data": {}}]}))
        _write(os.path.join(legacy_dir, "addressings.json"), "{}")
        args = type("Args", (), {"bundle_source": backup})()
        src, found = gp._load_desktop_bundle_source(args, os.path.join(self.tmp, "work"))
        self.assertEqual(src, backup)
        self.assertEqual(os.path.basename(found), gp.LEGACY_DESKTOP_BUNDLE_NAME)
        main_name, ttl_text = gp._desktop_practice_ttl(gp._read_bundle_tree(found))
        self.assertEqual(main_name, "Practice_Backing.ttl")
        rewritten, info = gp._desktop_clean_practice_ttl(ttl_text)
        self.assertIn('doap:name "Stage Backing"', rewritten)
        self.assertNotIn("Practice Backing", rewritten)
        self.assertIn("STAGE BACKING", info["note"]["text"])
        self.assertEqual(info["note"]["text"], gp.STAGE_NOTE_TEXT)

    def test_fetch_pistomp_bundle_falls_back_to_legacy_bundle_path(self):
        calls = []

        def fake_request(opener, method, url, data=None, headers=None, timeout=60):
            calls.append(url)
            if "Stage_Backing" in url:
                return 404, {}, b""
            return 200, {}, b"archive-bytes"

        with mock.patch.object(gp, "_request", side_effect=fake_request):
            url, data = gp._fetch_pistomp_bundle(
                "http://pistomp.invalid",
                (gp.BOARD_BUNDLE, gp.LEGACY_BOARD_BUNDLE), None, 30)
        self.assertEqual(data, b"archive-bytes")
        self.assertIn("Practice_Backing.pedalboard", url)
        self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
