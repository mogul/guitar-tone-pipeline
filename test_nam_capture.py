#!/usr/bin/env python3
"""Host tests for NAM capture metadata checks in the guitar tone pipeline.

ToneAdapt rates the Lenny Kravitz - Are You Gonna Go My Way riff tone
"Distorted" (Gibson Skylark combo, no pedals), yet the Skylark capture chosen
for it (Tone3000 72212 598076) has a NAM gain heuristic of 0.056 and loudness
-19.87 dB, so on the Pi-Stomp and MOD Desktop it stayed nearly clean with no
sustain. Captures are checked locally from their .nam JSON metadata: a low
gain heuristic on a distorted rig, or an amp-only capture without an IR loader
in the chain, raises a warning in add and deploy. The fixtures carry the real
metadata values of the near-linear 72212 598076 capture and the driven 64049
515504 Skylark Coles Center capture.
"""

import contextlib
import io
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

SONG = "Lenny Kravitz - Are You Gonna Go My Way"


def _nam_doc(name="GIBS GA5 SKYLARK CRUNCH", gain=0.056415, loudness=-19.870019,
             gear_type="amp_cab", t3k_gear="amp-cab", tone_type="gisbon ga5", t3k_id=598076):
    return {
        "version": "0.7.0",
        "architecture": "SlimmableContainer",
        "sample_rate": 48000,
        "metadata": {
            "name": name,
            "modeled_by": "analog",
            "gain": gain,
            "loudness": loudness,
            "gear_type": gear_type,
            "t3k_gear": t3k_gear,
            "tone_type": tone_type,
            "t3k_id": t3k_id,
        },
        "config": {"submodels": [{"max_value": 1.0, "model": {"metadata": {}}}]},
    }


def _write_nam(song_dir, filename="capture.nam", **overrides):
    path = os.path.join(song_dir, "tone", filename)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(_nam_doc(**overrides), fh)
    return path


def _write_tone_notes(song_dir, tone="Distorted"):
    path = os.path.join(song_dir, "tone", "tone-notes.md")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(
            "# %s tone notes\n\n"
            "## ToneAdapt rig (free community page, no subscription)\n\n"
            "- Song: %s (%s)\n"
            "- Amp: Gibson Skylark combo amp\n"
            "- Effects: None\n" % (SONG, SONG, tone))
    return path


class NamCaptureInfoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nam-capture-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_reads_drive_loudness_and_cabinet_from_real_metadata(self):
        path = _write_nam(self.tmp)
        info = gp.nam_capture_info(path)
        self.assertTrue(info["available"])
        self.assertEqual(info["name"], "GIBS GA5 SKYLARK CRUNCH")
        self.assertEqual(info["architecture"], "SlimmableContainer")
        self.assertAlmostEqual(info["gain_heuristic"], 0.056415)
        self.assertAlmostEqual(info["loudness_db"], -19.870019)
        self.assertTrue(info["has_cabinet"])
        self.assertTrue(info["near_linear"])
        text = gp.format_nam_capture(info)
        self.assertIn("gain heuristic 0.056 (near-linear)", text)
        self.assertIn("cabinet included, no IR", text)
        self.assertIn("loudness -19.87 dB", text)

    def test_unreadable_or_non_nam_fixture_returns_unavailable_without_raising(self):
        path = os.path.join(self.tmp, "tone", "fixture.nam")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("NAM capture fixture\n")
        info = gp.nam_capture_info(path)
        self.assertFalse(info["available"])
        self.assertIn("metadata unavailable", gp.format_nam_capture(info))
        self.assertEqual(gp.tone_chain_warnings(info, "Distorted"), [])


class NamToneCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nam-tone-check-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_warns_on_near_linear_capture_for_distorted_rig(self):
        _write_tone_notes(self.tmp, "Distorted")
        path = _write_nam(self.tmp)
        info, warnings = gp.check_nam_capture(path, self.tmp)
        self.assertTrue(info["near_linear"])
        self.assertEqual(len(warnings), 1)
        self.assertIn("near-linear", warnings[0])
        self.assertIn("Distorted", warnings[0])
        self.assertNotIn("cabinet", warnings[0])

    def test_accepts_driven_amp_cab_capture_for_distorted_rig(self):
        _write_tone_notes(self.tmp, "Distorted")
        path = _write_nam(
            self.tmp, name="Skylark Coles Center", gain=0.752512, loudness=-14.688481,
            gear_type="amp_cab", t3k_gear="amp-cab", tone_type="tube", t3k_id=515504)
        info, warnings = gp.check_nam_capture(path, self.tmp)
        self.assertFalse(info["near_linear"])
        self.assertTrue(info["has_cabinet"])
        self.assertEqual(warnings, [])

    def test_clean_or_clean_to_mean_rig_does_not_raise_near_linear_warning(self):
        path = _write_nam(self.tmp)
        for tone in ("Clean", "Clean to Mean"):
            _write_tone_notes(self.tmp, tone)
            _info, warnings = gp.check_nam_capture(path, self.tmp)
            self.assertEqual(warnings, [], tone)

    def test_warns_on_amp_only_capture_because_chain_has_no_ir_loader(self):
        _write_tone_notes(self.tmp, "Distorted")
        path = _write_nam(
            self.tmp, name="Skylark Head", gain=0.65, loudness=-15.0,
            gear_type="amp", t3k_gear="amp", t3k_id=515505)
        info, warnings = gp.check_nam_capture(path, self.tmp)
        self.assertFalse(info["has_cabinet"])
        self.assertEqual(len(warnings), 1)
        self.assertIn("no speaker cabinet", warnings[0])
        self.assertIn("IR", warnings[0])


class AddSongNamCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nam-add-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_add_writes_and_prints_capture_warning_in_tone_notes(self):
        def fake_download(tone_id, model_id, dest_dir, filename):
            path = os.path.join(dest_dir, filename)
            os.makedirs(dest_dir, exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(_nam_doc(), fh)
            model = {"id": model_id, "name": "GIBS GA5 SKYLARK CRUNCH",
                     "model_url": "model_%s.nam" % model_id, "architecture_version": 2}
            return path, model

        def fake_query(table, params):
            if table == "tones":
                return [{"id": "72212", "title": "GIBSON GA5 SKYLARK 1964", "gear": "amp"}]
            return [{"id": "598076", "name": "GIBS GA5 SKYLARK CRUNCH",
                     "model_url": "model_598076.nam", "architecture_version": 2}]

        rig = {"artist": "Lenny Kravitz", "song": "Are You Gonna Go My Way",
               "tone": "Distorted", "guitar": "1953 Gibson Les Paul Goldtop conversion",
               "pickups": "Original PAF-style humbuckers", "amp": "Gibson Skylark combo amp",
               "effects": "None", "knobs": {"Gain": "6.5"}}
        out = io.StringIO()
        with mock.patch.object(gp, "toneadapt_lookup", return_value=rig), \
                mock.patch.object(gp, "t3k_query", side_effect=fake_query), \
                mock.patch.object(gp, "download_model", side_effect=fake_download), \
                contextlib.redirect_stdout(out):
            gp.add_song(SONG, "https://www.toneadapt.com/community/example", ["72212:598076"], [], self.tmp)
        notes_path = os.path.join(self.tmp, SONG, "tone", "tone-notes.md")
        with open(notes_path, encoding="utf-8") as fh:
            notes = fh.read()
        self.assertIn("- NAM check: GIBS GA5 SKYLARK CRUNCH", notes)
        self.assertIn("## Tone check", notes)
        self.assertIn("near-linear", notes)
        self.assertIn("Tone warning:", out.getvalue())


class DeployNamCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nam-deploy-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.song_dir = os.path.join(self.tmp, "songs", SONG)
        _write_tone_notes(self.song_dir, "Distorted")
        self.nam = _write_nam(self.song_dir, "AYGGMW.nam")
        self.backing = os.path.join(self.song_dir, "backing", "backing.flac")
        os.makedirs(os.path.dirname(self.backing), exist_ok=True)
        with open(self.backing, "wb") as fh:
            fh.write(b"fLaC fixture\n")
        state = {
            "version": 1,
            "nam": {"path": "tone/AYGGMW.nam", "file": "AYGGMW.nam"},
            "backing": {"flac|guitar": {
                "path": "backing/backing.flac", "file": "backing.flac", "format": "flac",
                "omit": ["guitar"],
            }},
            "backing_last": {"key": "flac|guitar", "path": "backing/backing.flac",
                             "format": "flac", "omit": ["guitar"]},
        }
        with open(os.path.join(self.song_dir, "practice.json"), "w", encoding="utf-8") as fh:
            json.dump(state, fh)

    def _run_deploy(self):
        args = type("Args", (), {
            "song": SONG,
            "songs_dir": os.path.join(self.tmp, "songs"),
            "nam": None,
            "backing": None,
            "pistomp": "http://pistomp.invalid:8081",
            "backups_dir": os.path.join(self.tmp, "backups"),
            "dry_run": False,
        })()
        nam_target = gp.USER_FILES + "/" + gp.NAM_FOLDER + "/AYGGMW.nam"
        audio_target = gp.USER_FILES + "/" + gp.AUDIO_FOLDER + "/backing.flac"

        def fake_json(opener, method, url, payload=None, timeout=60, ok=(200, 201)):
            if url == "http://pistomp.invalid:8081/pedalboard/list":
                return [{"title": gp.BOARD_TITLE, "bundle": gp.BOARD_BUNDLE, "broken": False}]
            raise AssertionError("unexpected JSON request %s %s" % (method, url))

        def fake_request(opener, method, url, data=None, headers=None, timeout=60):
            if url == "http://pistomp.invalid:8081/pedalboard/current":
                return 200, {}, b""
            if url == "http://pistomp.invalid:8081/pedalboard/save":
                return 200, {}, json.dumps({"ok": True, "bundlepath": gp.BOARD_BUNDLE}).encode("utf-8")
            raise AssertionError("unexpected request %s %s" % (method, url))

        verified = {
            "snapshot_index": 0,
            "nam_path": nam_target,
            "audio_path": audio_target,
            "audio_ports": {"enabled": 0.0, "volume": 100.0, "host_sync": 0.0, "loop_mode": 1.0},
            "nam_levels": {"input_level": 0.0, "output_level": 0.0},
            "ttl_name": "Practice_Backing.ttl",
            "addressings_json_keys": ["/bpm"],
        }
        patches = [
            mock.patch.object(gp, "_json_request", side_effect=fake_json),
            mock.patch.object(gp, "_request", side_effect=fake_request),
            mock.patch.object(gp, "_upload_user_file", return_value=("uploaded", "http://upload.invalid")),
            mock.patch.object(gp, "_read_base_nam_levels", return_value={"input_level": 0.0, "output_level": 0.0}),
            mock.patch.object(gp, "_materialize_snapshot", return_value={
                "snapshot_index": 0, "updated_existing": False, "midi_learn": "saved",
                "audio_outputs": {"length": 1.0, "num_channels": 2}}),
            mock.patch.object(gp, "_remove_default_snapshot", return_value={
                "removed": False, "removed_names": [], "song_index": 0}),
            mock.patch.object(gp, "_verify_bundle", return_value=verified),
            mock.patch.object(gp, "_run_fresh_backup", return_value={
                "dir": os.path.join(self.tmp, "backup"), "boards": 1, "archive_sha256": "abc"}),
            mock.patch.object(gp, "_mirror_practice_to_desktop", return_value={"status": "mirrored"}),
        ]
        out = io.StringIO()
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            with contextlib.redirect_stdout(out):
                gp.cmd_deploy(args)
        return out.getvalue()

    def test_deploy_prints_and_records_near_linear_capture_warning(self):
        out = self._run_deploy()
        self.assertIn("NAM capture check: GIBS GA5 SKYLARK CRUNCH", out)
        self.assertIn("Tone warning:", out)
        self.assertIn("near-linear", out)
        with open(os.path.join(self.song_dir, "practice.json"), encoding="utf-8") as fh:
            saved = json.load(fh)
        verification = saved["deploy"]["verification"]
        self.assertTrue(verification["nam_capture"]["near_linear"])
        self.assertEqual(len(verification["tone_warnings"]), 1)
        self.assertIn("near-linear", verification["tone_warnings"][0])


if __name__ == "__main__":
    unittest.main()
