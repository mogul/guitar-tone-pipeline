#!/usr/bin/env python3
"""Host tests for the Rehearsal Backing assembly helpers and export guards.

The stem export uses the real StemDeck API in the live run; these tests use
real ffmpeg/ffprobe audio fixtures and a real recorded beat grid from the
Are You Gonna Go My Way job so timing, FLAC metadata, click shape and loop
percentages come from an actual reading rather than synthetic values.
"""

import array
import io
import json
import math
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import guitar_pipeline as gp

# Recorded from GET /api/jobs/b00ad1446e4c/beats: 30 real beat times with a
# 5-beat pickup and meter changes at beats 21 (3/4) and 27 (4/4).
REAL_BEATS = [
    0.375004, 0.851078, 1.327152, 1.803226, 2.269455, 2.735685, 3.201915,
    3.693196, 4.168759, 4.658405, 5.13499, 5.621335, 6.086176, 6.572344,
    7.04813, 7.527196, 8.008406, 8.487418, 8.963402, 9.440792, 9.921821,
    10.415401, 10.880437, 11.366774, 11.844262, 12.311326, 12.790312,
    13.260865, 13.750783, 14.228429,
]
REAL_GRID_DOC = {
    "version": 1,
    "duration": 14.7,
    "bpm": 128.489,
    "bars": [
        {"beat": 5, "beats_per_bar": 4},
        {"beat": 21, "beats_per_bar": 3},
        {"beat": 27, "beats_per_bar": 4},
    ],
    "beats": REAL_BEATS,
}
SONG_TITLE = "Lenny Kravitz - Are You Gonna Go My Way"
SONG_LABEL = "AYGGMW"
SAMPLE_RATE = 44100
CHANNELS = 2
FRAMES = int(round(REAL_GRID_DOC["duration"] * SAMPLE_RATE))


def _ffmpeg():
    try:
        return gp._find_media_tool("ffmpeg")
    except gp.PipelineError:
        return None


def _ffprobe():
    try:
        return gp._find_media_tool("ffprobe")
    except gp.PipelineError:
        return None


def _write_tone_flac(path, frames, sample_rate=SAMPLE_RATE, channels=CHANNELS, freq=440.0, level=0.2):
    def writer(stdin):
        chunk_frames = 4096
        done = 0
        while done < frames:
            count = min(chunk_frames, frames - done)
            buf = bytearray(count * channels * 4)
            for i in range(count):
                sample = int(level * 2147483647 * math.sin(2.0 * math.pi * freq * (done + i) / sample_rate))
                for ch in range(channels):
                    pos = (i * channels + ch) * 4
                    buf[pos:pos + 4] = sample.to_bytes(4, "little", signed=True)
            stdin.write(buf)
            done += count
    gp._encode_flac(path, sample_rate, channels, "s32le", writer, ffmpeg=_ffmpeg())


def _decode_raw(path, sample_fmt="s32le", sample_rate=SAMPLE_RATE, channels=CHANNELS):
    cmd = [_ffmpeg(), "-v", "error", "-i", path, "-f", sample_fmt,
           "-ar", str(sample_rate), "-ac", str(channels), "pipe:1"]
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0:
        raise AssertionError(proc.stderr.decode("utf-8", "replace"))
    return proc.stdout


class _FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, size=-1):
        if size is None or size < 0:
            out, self.payload = self.payload, b""
            return out
        out, self.payload = self.payload[:size], self.payload[size:]
        return out


class _FakeOpener:
    def __init__(self, payload=None, error=None):
        self.payload = payload
        self.error = error

    def open(self, req, timeout=600):
        if self.error is not None:
            raise self.error
        return _FakeResponse(self.payload)


def _probes_for(temp_dir, frames=FRAMES, sample_rate=SAMPLE_RATE, channels=CHANNELS):
    probes = {}
    for role, freq in (("drums", 220.0), ("bass", 110.0), ("vocals", 330.0)):
        path = os.path.join(temp_dir, "source-%s.flac" % role)
        _write_tone_flac(path, frames, sample_rate, channels, freq=freq)
        info = gp._probe_flac(path, _ffprobe(), label=role)
        info.update({"stem": role, "path": path, "file": os.path.basename(path),
                     "bytes": os.path.getsize(path), "sha256": gp._sha256_file(path)})
        probes[role] = info
    return probes


class GridCountInTests(unittest.TestCase):
    def setUp(self):
        self.grid = gp._bar_grid(REAL_GRID_DOC, REAL_GRID_DOC["duration"])

    def test_whole_song_countin_uses_first_full_bar_after_pickup(self):
        plan = gp._plan_rehearsal_set(SONG_TITLE, self.grid, SAMPLE_RATE, CHANNELS, 1000000)
        bar = plan["bar"]
        self.assertEqual(bar["start_beat"], 5)
        self.assertEqual(bar["meter"], 4)
        expected_length = REAL_BEATS[9] - REAL_BEATS[5]
        self.assertAlmostEqual(bar["start_seconds"], REAL_BEATS[5], places=6)
        self.assertAlmostEqual(bar["length_seconds"], expected_length, places=6)
        self.assertEqual(plan["guard_frames"], int(round(0.25 * SAMPLE_RATE)))
        self.assertEqual(plan["leadin_frames"], int(round(expected_length * SAMPLE_RATE)))
        expected_offsets = [int(round((REAL_BEATS[5 + i] - REAL_BEATS[5]) * SAMPLE_RATE)) for i in range(4)]
        self.assertEqual(plan["click_offsets_frames"], expected_offsets)

    def test_irregular_meter_section_uses_its_grid_bar_beats(self):
        section = {"name": "Bridge", "start": REAL_BEATS[21], "end": REAL_BEATS[27]}
        plan = gp._plan_rehearsal_set(SONG_TITLE, self.grid, SAMPLE_RATE, CHANNELS, 1000000, section)
        bar = plan["bar"]
        self.assertEqual(bar["start_beat"], 21)
        self.assertEqual(bar["meter"], 3)
        expected_length = REAL_BEATS[24] - REAL_BEATS[21]
        self.assertAlmostEqual(bar["length_seconds"], expected_length, places=6)
        expected_offsets = [int(round((REAL_BEATS[21 + i] - REAL_BEATS[21]) * SAMPLE_RATE)) for i in range(3)]
        self.assertEqual(plan["click_offsets_frames"], expected_offsets)
        self.assertEqual(plan["music_start_frame"], int(round(REAL_BEATS[21] * SAMPLE_RATE)))
        self.assertEqual(plan["music_end_frame"], int(round(REAL_BEATS[27] * SAMPLE_RATE)))

    def test_section_frames_and_separate_click_and_stem_loop_percentages(self):
        start = REAL_BEATS[21]
        end = REAL_BEATS[27]
        section = {"name": "Bridge", "start": start, "end": end}
        plan = gp._plan_rehearsal_set(SONG_TITLE, self.grid, SAMPLE_RATE, CHANNELS, 1000000, section)
        guard = int(round(0.25 * SAMPLE_RATE))
        leadin = int(round((REAL_BEATS[24] - REAL_BEATS[21]) * SAMPLE_RATE))
        start_frame = int(round(start * SAMPLE_RATE))
        end_frame = int(round(end * SAMPLE_RATE))
        music = end_frame - start_frame
        pre_roll = guard + leadin
        click_total = pre_roll + music
        self.assertEqual(plan["pre_roll_frames"], pre_roll)
        self.assertAlmostEqual(plan["pre_roll_seconds"], pre_roll / float(SAMPLE_RATE), places=9)
        self.assertEqual(plan["click_frames"], click_total)
        self.assertEqual(plan["stem_frames"], 1000000)
        self.assertEqual(plan["music_frames"], music)
        self.assertEqual(plan["click_loop_start_percent"], round(100.0 * pre_roll / click_total, 9))
        self.assertEqual(plan["click_loop_end_percent"], 100.0)
        self.assertEqual(plan["stem_loop_start_percent"], round(100.0 * start_frame / 1000000, 9))
        self.assertEqual(plan["stem_loop_end_percent"], round(100.0 * end_frame / 1000000, 9))


class ExportGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="rehearsal-export-test-")
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_missing_stem_is_rejected_before_writing(self):
        job = {"stems": [{"name": "drums"}, {"name": "bass"}, {"name": "guitar"}]}
        state = {}
        with self.assertRaises(gp.PipelineError) as ctx:
            gp._ensure_export_stems(
                self.dir, SONG_TITLE, state, "job-1", job, "http://127.0.0.1:1", _FakeOpener(),
                ffprobe=_ffprobe())
        self.assertIn("missing rehearsal stem(s) vocals", str(ctx.exception))
        self.assertFalse(os.path.exists(os.path.join(self.dir, "rehearsal")))

    def test_empty_stem_response_is_rejected(self):
        dest = os.path.join(self.dir, "drums.flac")
        with self.assertRaises(gp.PipelineError) as ctx:
            gp._export_stem_flac("http://127.0.0.1:8000", "job-1", "drums", dest,
                                 _FakeOpener(payload=b""), ffprobe=_ffprobe())
        self.assertIn("empty file", str(ctx.exception))
        self.assertFalse(os.path.exists(dest))

    def test_http_error_on_stem_export_is_rejected(self):
        dest = os.path.join(self.dir, "drums.flac")
        err = urllib.error.HTTPError("http://127.0.0.1:8000/x", 404, "Not Found", {}, io.BytesIO(b"missing"))
        with self.assertRaises(gp.PipelineError) as ctx:
            gp._export_stem_flac("http://127.0.0.1:8000", "job-1", "drums", dest,
                                 _FakeOpener(error=err), ffprobe=_ffprobe())
        self.assertIn("HTTP 404", str(ctx.exception))
        self.assertFalse(os.path.exists(dest))

    def test_mp3_response_is_rejected(self):
        mp3_path = os.path.join(self.dir, "fake.mp3")
        proc = subprocess.run(
            [_ffmpeg(), "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=0.2",
             "-c:a", "libmp3lame", mp3_path], capture_output=True)
        if proc.returncode != 0:
            proc = subprocess.run(
                [_ffmpeg(), "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=0.2",
                 "-c:a", "mp2", mp3_path], capture_output=True)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        with open(mp3_path, "rb") as fh:
            payload = fh.read()
        dest = os.path.join(self.dir, "drums.flac")
        with self.assertRaises(gp.PipelineError) as ctx:
            gp._export_stem_flac("http://127.0.0.1:8000", "job-1", "drums", dest,
                                 _FakeOpener(payload=payload), ffprobe=_ffprobe())
        self.assertIn("not FLAC", str(ctx.exception))
        self.assertFalse(os.path.exists(dest))

    def test_non_flac_destination_is_rejected(self):
        dest = os.path.join(self.dir, "drums.mp3")
        with self.assertRaises(gp.PipelineError) as ctx:
            gp._export_stem_flac("http://127.0.0.1:8000", "job-1", "drums", dest,
                                 _FakeOpener(payload=b"x"), ffprobe=_ffprobe())
        self.assertIn("non-FLAC destination", str(ctx.exception))

    def test_mismatched_stem_rates_and_frames_are_rejected_without_resampling(self):
        probes = _probes_for(self.dir)
        probes["drums"].update(gp._probe_flac(probes["drums"]["path"], _ffprobe()))
        rate_path = os.path.join(self.dir, "rate.flac")
        _write_tone_flac(rate_path, 1000, sample_rate=48000)
        rate_probe = gp._probe_flac(rate_path, _ffprobe())
        with self.assertRaises(gp.PipelineError) as ctx:
            gp._validate_stem_probes({"drums": probes["drums"], "bass": rate_probe,
                                      "vocals": probes["vocals"]})
        self.assertIn("mismatched sample rates", str(ctx.exception))

        short_path = os.path.join(self.dir, "short.flac")
        _write_tone_flac(short_path, 1000, sample_rate=SAMPLE_RATE)
        short_probe = gp._probe_flac(short_path, _ffprobe())
        with self.assertRaises(gp.PipelineError) as ctx:
            gp._validate_stem_probes({"drums": probes["drums"], "bass": probes["bass"],
                                      "vocals": short_probe})
        self.assertIn("mismatched frame counts", str(ctx.exception))
        self.assertIn("refusing to pad or resample", str(ctx.exception))


class AssemblyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if _ffmpeg() is None or _ffprobe() is None:
            raise unittest.SkipTest("ffmpeg/ffprobe not found for rehearsal audio tests")
        cls.tmp = tempfile.TemporaryDirectory(prefix="rehearsal-assembly-test-")
        cls.song_dir = os.path.join(cls.tmp.name, "song")
        os.makedirs(cls.song_dir)
        cls.probes = _probes_for(cls.tmp.name)
        rate, channels, frames = gp._validate_stem_probes(cls.probes)
        cls.stem_info = {"probes": cls.probes, "sample_rate": rate, "channels": channels, "frames": frames}
        cls.grid = gp._bar_grid(REAL_GRID_DOC, REAL_GRID_DOC["duration"])

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_whole_song_assembly_files_frames_click_and_record(self):
        state = {"rehearsal": {}}
        plan = gp._plan_rehearsal_set(SONG_TITLE, self.grid, SAMPLE_RATE, CHANNELS, FRAMES)
        entry = gp._assemble_rehearsal_set(
            self.song_dir, SONG_TITLE, state, "job-test", self.stem_info, plan,
            ffmpeg=_ffmpeg(), ffprobe=_ffprobe())
        guard = int(round(0.25 * SAMPLE_RATE))
        leadin = int(round((REAL_BEATS[9] - REAL_BEATS[5]) * SAMPLE_RATE))
        pre_roll = guard + leadin
        click_total = pre_roll + FRAMES
        expected_click_loop = round(100.0 * pre_roll / click_total, 9)
        self.assertEqual(entry["snapshot_name"], "Whole - Rehearsal - " + SONG_LABEL)
        self.assertEqual(entry["pre_roll_frames"], pre_roll)
        self.assertAlmostEqual(entry["pre_roll_seconds"], pre_roll / float(SAMPLE_RATE), places=9)
        self.assertEqual(entry["music_frames"], FRAMES)
        self.assertEqual(entry["stem_frames"], FRAMES)
        self.assertEqual(entry["click_frames"], click_total)
        self.assertEqual(entry["click_loop_start_percent"], expected_click_loop)
        self.assertEqual(entry["click_loop_end_percent"], 100.0)
        self.assertEqual(entry["stem_loop_start_percent"], 0.0)
        self.assertEqual(entry["stem_loop_end_percent"], 100.0)
        self.assertEqual(set(entry["files"]), {"drums", "bass", "vocals", "click"})
        for role, meta in entry["files"].items():
            path = os.path.join(self.song_dir, meta["path"])
            self.assertTrue(os.path.isfile(path), path)
            info = gp._probe_flac(path, _ffprobe(), label=role)
            want_frames = click_total if role == "click" else FRAMES
            self.assertEqual(info["frames"], want_frames)
            self.assertEqual(info["sample_rate"], SAMPLE_RATE)
            self.assertEqual(info["channels"], CHANNELS)
            self.assertEqual(meta["frames"], want_frames)
            self.assertEqual(meta["sha256"], gp._sha256_file(path))
        # The shared stems are the exported full-length files byte for byte;
        # no sliced stem copies are written under the set directory.
        for role in ("drums", "bass", "vocals"):
            self.assertEqual(entry["files"][role]["sha256"], self.probes[role]["sha256"])
            self.assertEqual(entry["files"][role]["file"],
                             gp.clean_name(SONG_TITLE) + " - rehearsal - " + role + ".flac")
            self.assertFalse(os.path.commonpath([
                os.path.abspath(os.path.join(self.song_dir, entry["files"][role]["path"])),
                os.path.abspath(os.path.join(self.song_dir, "rehearsal", "whole")),
            ]) == os.path.abspath(os.path.join(self.song_dir, "rehearsal", "whole")))
        # Click is silent in the guard and music, and sounds in the lead-in
        # with an accented downbeat.
        click_pcm = _decode_raw(os.path.join(self.song_dir, entry["files"]["click"]["path"]),
                                sample_fmt="s16le")
        click_samples = array.array("h")
        click_samples.frombytes(click_pcm)
        channel_samples = [click_samples[i] for i in range(0, len(click_samples), CHANNELS)]
        self.assertEqual(max(abs(v) for v in channel_samples[:guard]), 0)
        lead = channel_samples[guard:guard + leadin]
        self.assertGreater(max(abs(v) for v in lead), 1000)
        self.assertEqual(max(abs(v) for v in channel_samples[pre_roll:]), 0)
        offsets = [int(round((REAL_BEATS[5 + i] - REAL_BEATS[5]) * SAMPLE_RATE)) for i in range(4)]
        window = 1500
        beat_peaks = [max(abs(v) for v in lead[offset:offset + window]) for offset in offsets]
        self.assertGreater(beat_peaks[0], beat_peaks[1], "downbeat should be accented")
        self.assertGreater(beat_peaks[1], 500)
        saved = state["rehearsal"]["sets"]["whole"]
        self.assertEqual(saved["files"]["drums"]["frames"], FRAMES)
        self.assertEqual(saved["files"]["click"]["frames"], click_total)
        self.assertEqual(saved["pre_roll_frames"], pre_roll)
        self.assertEqual(saved["click_loop_start_percent"], expected_click_loop)
        self.assertEqual(saved["stem_loop_start_percent"], 0.0)
        self.assertEqual(saved["stem_loop_end_percent"], 100.0)
        self.assertEqual(saved["guard_frames"], guard)
        self.assertEqual(saved["leadin_frames"], leadin)

    def test_section_assembly_shares_full_stems_and_keeps_whole_set(self):
        state = {"rehearsal": {}}
        whole_plan = gp._plan_rehearsal_set(SONG_TITLE, self.grid, SAMPLE_RATE, CHANNELS, FRAMES)
        whole_entry = gp._assemble_rehearsal_set(
            self.song_dir, SONG_TITLE, state, "job-test", self.stem_info, whole_plan,
            ffmpeg=_ffmpeg(), ffprobe=_ffprobe())
        section = {"name": "Bridge", "start": REAL_BEATS[21], "end": REAL_BEATS[27]}
        plan = gp._plan_rehearsal_set(SONG_TITLE, self.grid, SAMPLE_RATE, CHANNELS, FRAMES, section)
        entry = gp._assemble_rehearsal_set(
            self.song_dir, SONG_TITLE, state, "job-test", self.stem_info, plan, section=section,
            ffmpeg=_ffmpeg(), ffprobe=_ffprobe())
        guard = int(round(0.25 * SAMPLE_RATE))
        leadin = int(round((REAL_BEATS[24] - REAL_BEATS[21]) * SAMPLE_RATE))
        start_frame = int(round(REAL_BEATS[21] * SAMPLE_RATE))
        end_frame = int(round(REAL_BEATS[27] * SAMPLE_RATE))
        music = end_frame - start_frame
        pre_roll = guard + leadin
        click_total = pre_roll + music
        self.assertEqual(entry["snapshot_name"], "Bridge - Rehearsal - " + SONG_LABEL)
        self.assertEqual(entry["pre_roll_frames"], pre_roll)
        self.assertEqual(entry["music_frames"], music)
        self.assertEqual(entry["stem_frames"], FRAMES)
        self.assertEqual(entry["click_frames"], click_total)
        self.assertEqual(entry["click_loop_start_percent"],
                         round(100.0 * pre_roll / click_total, 9))
        self.assertEqual(entry["click_loop_end_percent"], 100.0)
        self.assertEqual(entry["stem_loop_start_percent"],
                         round(100.0 * start_frame / FRAMES, 9))
        self.assertEqual(entry["stem_loop_end_percent"],
                         round(100.0 * end_frame / FRAMES, 9))
        click_meta = entry["files"]["click"]
        click_info = gp._probe_flac(os.path.join(self.song_dir, click_meta["path"]),
                                    _ffprobe(), label="click")
        self.assertEqual(click_info["frames"], click_total)
        # All three stems point at the same shared full-length files as the
        # whole set rather than sliced section copies.
        section_dir = os.path.join(self.song_dir, "rehearsal", "section-Bridge")
        self.assertEqual(os.listdir(section_dir), [click_meta["file"]])
        for role in ("drums", "bass", "vocals"):
            self.assertEqual(entry["files"][role]["path"], whole_entry["files"][role]["path"])
            self.assertEqual(entry["files"][role]["file"], whole_entry["files"][role]["file"])
            self.assertEqual(entry["files"][role]["sha256"], self.probes[role]["sha256"])
            self.assertEqual(entry["files"][role]["frames"], FRAMES)
        self.assertIn("whole", state["rehearsal"]["sets"])
        self.assertIn("section:Bridge", state["rehearsal"]["sets"])

    def test_rehearsal_names_use_rehearsing_wording_and_song_abbreviation(self):
        self.assertEqual(gp.REHEARSAL_BOARD_TITLE, "Rehearsal Backing")
        self.assertEqual(gp._rehearsal_snapshot_name(SONG_TITLE),
                         "Whole - Rehearsal - " + SONG_LABEL)
        self.assertEqual(gp._rehearsal_snapshot_name(SONG_TITLE, "Chorus x6"),
                         "Chorus x6 - Rehearsal - " + SONG_LABEL)
        self.assertEqual(gp._rehearsal_snapshot_name("Green Day - When I Come Around"),
                         "Whole - Rehearsal - WICA")
        for title in (gp._rehearsal_snapshot_name(SONG_TITLE),
                      gp._rehearsal_snapshot_name(SONG_TITLE, "Chorus x6")):
            self.assertIn("Rehearsal", title)
            self.assertNotIn("stem backing", title.lower())
            self.assertNotIn("Lenny Kravitz", title)

    def test_rehearsal_snapshot_membership_matches_new_and_legacy_song_names(self):
        self.assertTrue(gp._rehearsal_song_snapshot("Whole - Rehearsal - " + SONG_LABEL, SONG_TITLE))
        self.assertTrue(gp._rehearsal_song_snapshot("Chorus x6 - Rehearsal - " + SONG_LABEL, SONG_TITLE))
        self.assertTrue(gp._rehearsal_song_snapshot("Whole - Rehearsal - " + SONG_TITLE, SONG_TITLE))
        self.assertTrue(gp._rehearsal_song_snapshot("Chorus x6 - Rehearsal - " + SONG_TITLE, SONG_TITLE))
        self.assertTrue(gp._rehearsal_song_snapshot("Rehearsal - " + SONG_TITLE, SONG_TITLE))
        self.assertFalse(gp._rehearsal_song_snapshot("Whole - Rehearsal - Other Song", SONG_TITLE))
        self.assertFalse(gp._rehearsal_song_snapshot("Chorus x6 - Rehearsal - WICA", SONG_TITLE))

    def test_sections_sort_by_start_and_suffix_duplicate_names(self):
        raw = [
            {"name": "Verse x16", "start": 88.99, "end": 119.203},
            {"name": "Intro x16", "start": 0.0, "end": 33.082},
            {"name": "Interlude x8", "start": 176.905, "end": 193.238},
            {"name": "Verse x16", "start": 33.082, "end": 62.773},
            {"name": "Interlude x8", "start": 74.241, "end": 88.99},
        ]
        ordered = gp._rehearsal_sections_ordered(raw)
        self.assertEqual(
            [(item["name"], item["original_name"]) for item in ordered],
            [("Intro x16", "Intro x16"),
             ("Verse x16", "Verse x16"),
             ("Interlude x8", "Interlude x8"),
             ("Verse x16 (2)", "Verse x16"),
             ("Interlude x8 (2)", "Interlude x8")])
        self.assertEqual([item["start"] for item in ordered], sorted(item["start"] for item in raw))
        with self.assertRaises(gp.PipelineError) as ctx:
            gp._find_named_section(ordered, "Verse x16")
        self.assertIn("ambiguous", str(ctx.exception))
        self.assertEqual(gp._find_named_section(ordered, "Verse x16 (2)")["start"], 88.99)
        self.assertEqual(gp._find_named_section(ordered, "interlude x8")["start"], 74.241)

    def test_per_song_tag_is_reused_across_old_and_new_snapshots(self):
        song = SONG_TITLE
        state = {"rehearsal": {}}
        tags_by_name = {
            "Rehearsal - " + song: 1,
            "Rehearsal - " + song + " - Chorus x6": 4,
            "Whole - Rehearsal - Other Song": 9,
        }
        self.assertEqual(
            gp._choose_rehearsal_song_tag({}, song, tags_by_name, {1, 4, 9}, state), 1)
        self.assertEqual(
            gp._choose_rehearsal_song_tag({}, song, {"Chorus x7 - Rehearsal - " + song: 5},
                                          {5}, state), 5)
        self.assertEqual(
            gp._choose_rehearsal_song_tag(
                {}, song, {"Whole - Rehearsal - " + SONG_LABEL: 6}, {6}, state), 6)
        self.assertEqual(
            gp._choose_rehearsal_song_tag({"song_tag": 3}, song, tags_by_name, {1, 4, 9}, state), 3)
        fresh = gp._choose_rehearsal_song_tag({}, "Fresh Song", {}, {7, 8}, state)
        self.assertNotIn(fresh, (0, 7, 8))
        self.assertTrue(1 <= fresh <= 127)

    def test_cycler_tag_allocation_picks_unused_nonzero_value(self):
        state = {"rehearsal": {"snapshot_tags": {
            "Rehearsal - " + SONG_TITLE: 1,
            "Rehearsal - " + SONG_TITLE + " - Bridge": 2,
        }}}
        tag = gp._allocate_cycler_tag(state, {0, 1, 2})
        self.assertNotIn(tag, (0, 1, 2))
        self.assertTrue(1 <= tag <= 127)


class RehearsalLoadWaitTests(unittest.TestCase):
    def test_waits_until_every_player_length_matches_set_frames(self):
        entry = {"snapshot_name": "Whole - Rehearsal - Test Song",
                 "total_frames": 88200, "sample_rate": 44100}
        calls = []

        def fake_read(base, settle=0.25):
            calls.append(base)
            length = 2.0 if len(calls) >= 2 else 1.0
            players = {name: {"outputs": {"length": length}}
                       for name in ("drums", "bass", "vocals", "click")}
            if len(calls) == 2:
                players["vocals"]["outputs"]["length"] = 1.0
            return {"players": players}

        old_read = gp._read_rehearsal_live
        old_sleep = gp.time.sleep
        gp._read_rehearsal_live = fake_read
        gp.time.sleep = lambda _seconds: None
        try:
            lengths = gp._wait_rehearsal_files_loaded("http://test", entry, timeout=5.0)
        finally:
            gp._read_rehearsal_live = old_read
            gp.time.sleep = old_sleep
        self.assertEqual(len(calls), 3)
        self.assertEqual(lengths, {"drums": 2.0, "bass": 2.0, "vocals": 2.0, "click": 2.0})

    def test_waits_for_other_song_paths_and_stable_lengths(self):
        targets = {name: "/other/%s.flac" % name for name in ("drums", "bass", "vocals", "click")}
        now = [0.0]
        calls = []

        def fake_read(base, settle=0.25):
            calls.append(now[0])
            players = {}
            for name in targets:
                path = "/old/%s.flac" % name if len(calls) <= 2 else targets[name]
                players[name] = {
                    "outputs": {"length": 123.4},
                    "parameters": {gp.AUDIOFILE_PATH_PARAM: ("1", path)},
                }
            return {"players": players}

        old_read = gp._read_rehearsal_live
        old_time = gp.time.time
        old_sleep = gp.time.sleep
        gp._read_rehearsal_live = fake_read
        gp.time.time = lambda: now[0]
        gp.time.sleep = lambda seconds: now.__setitem__(0, now[0] + seconds)
        try:
            lengths = gp._wait_rehearsal_player_lengths(
                "http://test", targets=targets, timeout=5.0, stable_seconds=0.5)
        finally:
            gp._read_rehearsal_live = old_read
            gp.time.time = old_time
            gp.time.sleep = old_sleep
        self.assertEqual(len(calls), 6)
        self.assertEqual(lengths, {name: 123.4 for name in targets})

    def test_settles_other_song_snapshot_with_expected_seconds(self):
        entry = {"snapshot_name": "Whole - Rehearsal - Other Song",
                 "total_frames": 0, "loop_start_percent": 2.0, "loop_end_percent": 100.0}
        now = [0.0]
        calls = []
        applied = []

        def fake_read(base, settle=0.25):
            calls.append(now[0])
            players = {name: {"outputs": {"length": 123.4},
                              "ports": {"loop_start": 2.0, "loop_end": 100.0,
                                        "volume": 100.0, "seek": 100.0}}
                       for name in ("drums", "bass", "vocals", "click")}
            return {"players": players}

        old_read = gp._read_rehearsal_live
        old_apply = gp._apply_rehearsal_player_settings
        old_time = gp.time.time
        old_sleep = gp.time.sleep
        gp._read_rehearsal_live = fake_read
        gp._apply_rehearsal_player_settings = lambda s, o, instance, *_args: applied.append(instance)
        gp.time.time = lambda: now[0]
        gp.time.sleep = lambda seconds: now.__setitem__(0, now[0] + seconds)
        try:
            result = gp._settle_rehearsal_player_settings(
                "http://test", "sender", "observer", entry, "enabled",
                stable_seconds=0.5, timeout=5.0, expected_seconds=123.4)
        finally:
            gp._read_rehearsal_live = old_read
            gp._apply_rehearsal_player_settings = old_apply
            gp.time.time = old_time
            gp.time.sleep = old_sleep
        self.assertIsNotNone(result)
        self.assertEqual(len(calls), 3)
        self.assertEqual(applied, [])

    def test_reapplies_settings_when_loop_start_resets_and_waits_for_stability(self):
        entry = {"snapshot_name": "Whole - Rehearsal - Test Song",
                 "total_frames": 44100, "sample_rate": 44100,
                 "loop_start_percent": 1.25, "loop_end_percent": 100.0}
        now = [0.0]
        calls = []
        applied = []

        def fake_read(base, settle=0.25):
            calls.append(base)
            loop_start = 0.0 if len(calls) == 1 else 1.25
            players = {name: {"outputs": {"length": 1.0},
                              "ports": {"loop_start": loop_start, "loop_end": 100.0,
                                        "volume": 100.0, "seek": 100.0}}
                       for name in ("drums", "bass", "vocals", "click")}
            return {"players": players}

        old_read = gp._read_rehearsal_live
        old_apply = gp._apply_rehearsal_player_settings
        old_time = gp.time.time
        old_sleep = gp.time.sleep
        gp._read_rehearsal_live = fake_read
        gp._apply_rehearsal_player_settings = lambda s, o, instance, *_args: applied.append(instance)
        gp.time.time = lambda: now[0]
        gp.time.sleep = lambda seconds: now.__setitem__(0, now[0] + seconds)
        try:
            gp._settle_rehearsal_player_settings(
                "http://test", "sender", "observer", entry, "enabled",
                stable_seconds=0.5, timeout=5.0)
        finally:
            gp._read_rehearsal_live = old_read
            gp._apply_rehearsal_player_settings = old_apply
            gp.time.time = old_time
            gp.time.sleep = old_sleep
        self.assertEqual(applied, [instance for _role, instance in gp.REHEARSAL_PLAYERS])
        self.assertEqual(len(calls), 4)

    def test_reapplies_settings_when_seek_resets_after_file_load(self):
        entry = {"snapshot_name": "Verse x16 - Rehearsal - Test Song",
                 "total_frames": 44100, "sample_rate": 44100,
                 "loop_start_percent": 6.5, "loop_end_percent": 100.0}
        now = [0.0]
        calls = []
        applied = []

        def fake_read(base, settle=0.25):
            calls.append(base)
            seek = 0.0 if len(calls) == 1 else 100.0
            players = {name: {"outputs": {"length": 1.0},
                              "ports": {"loop_start": 6.5, "loop_end": 100.0,
                                        "volume": 100.0, "seek": seek}}
                       for name in ("drums", "bass", "vocals", "click")}
            return {"players": players}

        old_read = gp._read_rehearsal_live
        old_apply = gp._apply_rehearsal_player_settings
        old_time = gp.time.time
        old_sleep = gp.time.sleep
        gp._read_rehearsal_live = fake_read
        gp._apply_rehearsal_player_settings = lambda s, o, instance, *_args: applied.append(instance)
        gp.time.time = lambda: now[0]
        gp.time.sleep = lambda seconds: now.__setitem__(0, now[0] + seconds)
        try:
            gp._settle_rehearsal_player_settings(
                "http://test", "sender", "observer", entry, "enabled",
                stable_seconds=0.5, timeout=5.0)
        finally:
            gp._read_rehearsal_live = old_read
            gp._apply_rehearsal_player_settings = old_apply
            gp.time.time = old_time
            gp.time.sleep = old_sleep
        self.assertEqual(applied, [instance for _role, instance in gp.REHEARSAL_PLAYERS])
        self.assertEqual(len(calls), 4)

    def test_settles_snapshot_zero_after_final_load_before_save(self):
        events = []

        class FakeWS:
            def __init__(self, host, port):
                events.append(("ws", host, port))

            def close(self):
                events.append(("close",))

        originals = (gp._ui_host_port, gp._WebSocket, gp.time.sleep,
                     gp._wait_rehearsal_files_loaded, gp._apply_rehearsal_player_settings,
                     gp._settle_rehearsal_player_settings, gp._modui_param_set)
        gp._ui_host_port = lambda base: ("127.0.0.1", 8765)
        gp._WebSocket = FakeWS
        gp.time.sleep = lambda seconds: None
        gp._wait_rehearsal_files_loaded = lambda base, entry: events.append(
            ("wait", entry["snapshot_name"]))
        gp._apply_rehearsal_player_settings = lambda s, o, instance, *_args: events.append(
            ("apply", instance))
        gp._settle_rehearsal_player_settings = lambda base, s, o, entry, cv, **kw: events.append(
            ("settle", entry["snapshot_name"], cv, kw.get("expected_seconds")))
        gp._modui_param_set = lambda s, o, port, value: events.append(("param", port, value))
        try:
            gp._settle_snapshot_zero_after_load(
                "http://test",
                {"snapshot_name": "Chorus x6 - Rehearsal - Test Song",
                 "loop_start_percent": 4.5, "loop_end_percent": 100.0,
                 "total_frames": 44100, "sample_rate": 44100, "tag": 5, "targets": {}},
                "enabled")
        finally:
            (gp._ui_host_port, gp._WebSocket, gp.time.sleep,
             gp._wait_rehearsal_files_loaded, gp._apply_rehearsal_player_settings,
             gp._settle_rehearsal_player_settings, gp._modui_param_set) = originals
        stages = [event[0] for event in events]
        applies = [index for index, stage in enumerate(stages) if stage == "apply"]
        self.assertLess(stages.index("wait"), min(applies))
        self.assertLess(max(applies), stages.index("settle"))
        self.assertIn(("settle", "Chorus x6 - Rehearsal - Test Song", "enabled", None), events)
        self.assertIn(("param", gp.STEM_CYCLER_INSTANCE + "/tag", 5.0), events)
        self.assertIn(("param", gp.STEM_CYCLER_INSTANCE + "/next", 0.5), events)
        for flip in gp.STEM_CYCLER_FLIPS:
            self.assertIn(("param", gp.STEM_CYCLER_INSTANCE + "/" + flip, 0.5), events)
        tag_events = [event for event in events
                      if event[0] == "param" and event[1] == gp.STEM_CYCLER_INSTANCE + "/tag"]
        self.assertEqual(tag_events, [("param", gp.STEM_CYCLER_INSTANCE + "/tag", 6.0),
                                      ("param", gp.STEM_CYCLER_INSTANCE + "/tag", 5.0)])
        params = [event for event in events if event[0] == "param"]
        next_index = params.index(("param", gp.STEM_CYCLER_INSTANCE + "/next", 0.5))
        self.assertLess(params.index(tag_events[-1]), next_index)
        self.assertLess(params.index(("param", gp.STEM_CYCLER_INSTANCE + "/flip_vocals", 0.5)),
                        params.index(tag_events[0]))

    def test_settles_other_song_snapshot_zero_with_its_stored_tag_and_lengths(self):
        events = []

        class FakeWS:
            def __init__(self, host, port):
                pass

            def close(self):
                pass

        originals = (gp._ui_host_port, gp._WebSocket, gp.time.sleep,
                     gp._wait_rehearsal_player_lengths, gp._apply_rehearsal_player_settings,
                     gp._settle_rehearsal_player_settings, gp._modui_param_set)
        gp._ui_host_port = lambda base: ("127.0.0.1", 8765)
        gp._WebSocket = FakeWS
        gp.time.sleep = lambda seconds: None
        gp._wait_rehearsal_player_lengths = lambda base, targets=None: (
            events.append(("lengths", targets)) or
            {"drums": 123.4, "bass": 123.4, "vocals": 123.4, "click": 123.4})
        gp._apply_rehearsal_player_settings = lambda s, o, instance, *_args: events.append(
            ("apply", instance))
        gp._settle_rehearsal_player_settings = lambda base, s, o, entry, cv, **kw: events.append(
            ("settle", entry["snapshot_name"], cv, kw.get("expected_seconds")))
        gp._modui_param_set = lambda s, o, port, value: events.append(("param", port, value))
        try:
            gp._settle_snapshot_zero_after_load(
                "http://test",
                {"snapshot_name": "Whole - Rehearsal - Other Song",
                 "loop_start_percent": 2.0, "loop_end_percent": 100.0,
                 "total_frames": 0, "sample_rate": 44100.0, "tag": 9,
                 "targets": {"drums": "/other/drums.flac"}},
                "enabled")
        finally:
            (gp._ui_host_port, gp._WebSocket, gp.time.sleep,
             gp._wait_rehearsal_player_lengths, gp._apply_rehearsal_player_settings,
             gp._settle_rehearsal_player_settings, gp._modui_param_set) = originals
        self.assertIn(("lengths", {"drums": "/other/drums.flac"}), events)
        self.assertIn(("settle", "Whole - Rehearsal - Other Song", "enabled",
                       {"drums": 123.4, "bass": 123.4, "vocals": 123.4, "click": 123.4}), events)
        self.assertIn(("param", gp.STEM_CYCLER_INSTANCE + "/tag", 9.0), events)


class SnapshotZeroOwnerTests(unittest.TestCase):
    def test_owner_reads_non_whole_current_song_entry(self):
        entries = [
            {"kind": "whole", "snapshot_name": "Whole - Rehearsal - Current Song",
             "click_loop_start_percent": 1.0, "click_loop_end_percent": 100.0,
             "stem_loop_start_percent": 0.0, "stem_loop_end_percent": 100.0,
             "click_frames": 1100, "stem_frames": 1000, "pre_roll_seconds": 0.1,
             "sample_rate": 1000, "tag": 2, "targets": {"drums": "/whole/drums.flac"}},
            {"kind": "section", "snapshot_name": "Chorus x6 - Rehearsal - Current Song",
             "click_loop_start_percent": 3.0, "click_loop_end_percent": 100.0,
             "stem_loop_start_percent": 9.0, "stem_loop_end_percent": 50.0,
             "click_frames": 600, "stem_frames": 1000, "pre_roll_seconds": 0.25,
             "snapshot_token": 5, "sample_rate": 1000, "tag": 2,
             "targets": {"drums": "/section/drums.flac"}},
        ]
        owner = gp._snapshot_zero_owner(
            "http://test", "/bundle", {0: "Chorus x6 - Rehearsal - Current Song"}, entries, None)
        self.assertEqual(owner["loops"], {
            "drums": (9.0, 50.0), "bass": (9.0, 50.0), "vocals": (9.0, 50.0), "click": (3.0, 100.0)})
        self.assertEqual(owner["frames"], {
            "drums": 1000, "bass": 1000, "vocals": 1000, "click": 600})
        self.assertEqual(owner["loop_start_percent"], 9.0)
        self.assertEqual(owner["total_frames"], 1000)
        self.assertEqual(owner["pre_roll_seconds"], 0.25)
        self.assertEqual(owner["snapshot_token"], 5)
        self.assertEqual(owner["targets"], {"drums": "/section/drums.flac"})
        whole = gp._snapshot_zero_owner(
            "http://test", "/bundle", {0: "Whole - Rehearsal - Current Song"}, entries, None)
        self.assertEqual(whole["loop_start_percent"], 0.0)
        self.assertEqual(whole["total_frames"], 1000)
        self.assertEqual(whole["loops"]["click"], (1.0, 100.0))

    def test_owner_reads_other_song_snapshot_zero_from_saved_bundle(self):
        data = {"cycler": {"ports": {"tag": 9.0, "next": 0.5, "pre_roll": 0.75, "snapshot": 4.0}}}
        targets = {}
        for name in ("drums", "bass", "vocals", "click"):
            path = "/other/%s.flac" % name
            targets[name] = path
            data[name] = {
                "parameters": {gp.AUDIOFILE_PATH_PARAM: [path, "p"]},
                "ports": {"loop_start": 4.5, "loop_end": 100.0, "volume": 100.0},
            }
        payload_doc = {"snapshots": [
            {"name": "Whole - Rehearsal - Other Song", "data": data},
            {"name": "Chorus x6 - Rehearsal - Current Song", "data": {}},
        ]}
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w:gz") as tf:
            blob = json.dumps(payload_doc).encode("utf-8")
            info = tarfile.TarInfo("bundle/snapshots.json")
            info.size = len(blob)
            tf.addfile(info, io.BytesIO(blob))
        opener = _PackBundleOpener(out.getvalue())
        entries = [{"kind": "whole", "snapshot_name": "Chorus x6 - Rehearsal - Current Song",
                    "loop_start_percent": 9.0, "loop_end_percent": 100.0,
                    "total_frames": 500, "sample_rate": 1000, "tag": 2,
                    "targets": {"drums": "/current/drums.flac"}}]
        owner = gp._snapshot_zero_owner(
            "http://test", "/bundle", {0: "Whole - Rehearsal - Other Song"}, entries, opener)
        self.assertEqual(owner["snapshot_name"], "Whole - Rehearsal - Other Song")
        self.assertEqual(owner["loops"], {
            "drums": (4.5, 100.0), "bass": (4.5, 100.0), "vocals": (4.5, 100.0), "click": (4.5, 100.0)})
        self.assertEqual(owner["loop_start_percent"], 4.5)
        self.assertEqual(owner["loop_end_percent"], 100.0)
        self.assertEqual(owner["tag"], 9)
        self.assertEqual(owner["pre_roll_seconds"], 0.75)
        self.assertEqual(owner["snapshot_token"], 4)
        self.assertEqual(owner["total_frames"], 0)
        self.assertEqual(owner["targets"], targets)


if __name__ == "__main__":
    unittest.main(verbosity=2)


class _RehearsalRecordingResponse:
    def __init__(self, status, payload):
        self.status = status
        self.headers = {}
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, size=-1):
        if size is None or size < 0:
            out, self.payload = self.payload, b""
            return out
        out, self.payload = self.payload[:size], self.payload[size:]
        return out


class _RehearsalRecordingOpener:
    def __init__(self, refuse_enabled_at=None):
        self.refuse_enabled_at = refuse_enabled_at
        self.calls = []

    def open(self, req, timeout=600):
        data = req.data.decode("utf-8", "replace") if req.data else ""
        self.calls.append((req.full_url, data))
        if req.full_url.endswith("/pedalboard/cv_addressing_plugin_port/add"):
            return _RehearsalRecordingResponse(200, b'{"ok": true}')
        if "/effect/parameter/address/" in req.full_url:
            target = req.full_url.split("/effect/parameter/address/", 1)[1]
            if self.refuse_enabled_at and target == self.refuse_enabled_at:
                return _RehearsalRecordingResponse(200, b"false")
            return _RehearsalRecordingResponse(200, b"true")
        return _RehearsalRecordingResponse(404, b"not found")


class GridBarListTests(unittest.TestCase):
    def test_partial_and_short_bars_only_emit_actual_beats(self):
        beats = [round(0.5 * i, 6) for i in range(10)]
        doc = {
            "duration": 5.0,
            "bars": [{"beat": 0, "beats_per_bar": 4}, {"beat": 6, "beats_per_bar": 4}],
            "beats": beats,
        }
        grid = gp._bar_grid(doc, doc["duration"])
        bars = gp._grid_bar_list(grid)
        by_start = {bar["start_beat"]: bar for bar in bars}
        self.assertEqual(sorted(by_start), [0, 4, 6])
        self.assertEqual(by_start[4]["meter"], 2)
        self.assertEqual(len(by_start[4]["click_offsets_seconds"]), 2)
        self.assertEqual(by_start[6]["meter"], 4)
        self.assertEqual(len(by_start[6]["click_offsets_seconds"]), 4)
        for bar in bars:
            self.assertLessEqual(len(bar["click_offsets_seconds"]), bar["meter"])
            for offset in bar["click_offsets_seconds"]:
                self.assertGreaterEqual(offset, 0.0)
                self.assertLessEqual(offset, bar["length_seconds"] + 1e-6)

    def test_trailing_partial_bar_uses_available_beats(self):
        beats = REAL_BEATS[:10]
        doc = {
            "duration": REAL_BEATS[9] + 0.4,
            "bars": [{"beat": 0, "beats_per_bar": 4}, {"beat": 8, "beats_per_bar": 4}],
            "beats": beats,
        }
        grid = gp._bar_grid(doc, doc["duration"])
        bars = gp._grid_bar_list(grid)
        last = bars[-1]
        self.assertEqual(last["start_beat"], 8)
        self.assertEqual(last["meter"], 2)
        self.assertEqual(len(last["click_offsets_seconds"]), 2)
        self.assertEqual(last["click_offsets_seconds"],
                         [0.0, round(beats[9] - beats[8], 6)])


class ExportReusePathTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="rehearsal-reuse-test-")
        self.song_dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_reused_probe_source_path_is_absolute_while_record_stays_relative(self):
        rel_dir = "rehearsal/source"
        os.makedirs(os.path.join(self.song_dir, *rel_dir.split("/")))
        job_id = "job-reuse"
        exports = {}
        for role, freq in (("drums", 220.0), ("bass", 110.0), ("vocals", 330.0)):
            rel = "%s/%s - %s.flac" % (rel_dir, gp.clean_name(SONG_TITLE), role)
            dest = os.path.join(self.song_dir, *rel.split("/"))
            _write_tone_flac(dest, 2000, freq=freq)
            probe = gp._probe_flac(dest, _ffprobe(), label=role)
            exports[role] = {
                "path": rel, "file": os.path.basename(dest), "job_id": job_id,
                "bytes": os.path.getsize(dest), "sha256": gp._sha256_file(dest),
                "frames": probe["frames"], "sample_rate": probe["sample_rate"],
                "channels": probe["channels"], "bits": probe["bits"], "duration": probe["duration"],
                "codec": probe["codec"], "export_url": "http://127.0.0.1:8000/x",
            }
        state = {"rehearsal": {"exports": exports}}
        job = {"stems": [{"name": "drums"}, {"name": "bass"}, {"name": "vocals"}]}
        info = gp._ensure_export_stems(
            self.song_dir, SONG_TITLE, state, job_id, job, "http://127.0.0.1:1", _FakeOpener(payload=b""),
            ffprobe=_ffprobe())
        for role in ("drums", "bass", "vocals"):
            expected_abs = os.path.join(self.song_dir, exports[role]["path"])
            self.assertTrue(os.path.isabs(info["probes"][role]["path"]))
            self.assertEqual(os.path.normcase(info["probes"][role]["path"]), os.path.normcase(expected_abs))
            self.assertEqual(state["rehearsal"]["exports"][role]["path"], exports[role]["path"])
            self.assertFalse(os.path.isabs(state["rehearsal"]["exports"][role]["path"]))
        self.assertEqual(info["frames"], 2000)


class CvFallbackTests(unittest.TestCase):
    def test_fallback_maps_run_to_bypass_and_keeps_seek_and_gate_maps(self):
        opener = _RehearsalRecordingOpener(refuse_enabled_at="/graph/bass/enabled")
        mode = gp._setup_rehearsal_cv("http://pistomp.invalid", opener)
        self.assertEqual(mode, "bypass")
        active = {}
        for url, data in opener.calls:
            if "/effect/parameter/address/" not in url:
                continue
            target = url.split("/effect/parameter/address/", 1)[1]
            payload = json.loads(data)
            if payload.get("uri") == "null":
                active.pop(target, None)
            elif target == opener.refuse_enabled_at:
                continue
            else:
                active[target] = payload
        self.assertEqual(len(active), 16)
        for inst, run_uri, seek_uri in (
                ("click", "/cv/graph/cycler/run", "/cv/graph/cycler/seek"),
                ("drums", "/cv/graph/cycler/stem_run", "/cv/graph/cycler/stem_seek"),
                ("bass", "/cv/graph/cycler/stem_run", "/cv/graph/cycler/stem_seek"),
                ("vocals", "/cv/graph/cycler/stem_run", "/cv/graph/cycler/stem_seek")):
            bypass = active["/graph/%s/:bypass" % inst]
            self.assertEqual(bypass["uri"], run_uri)
            self.assertEqual((bypass["minimum"], bypass["maximum"]), (0.0, 1.0))
            self.assertEqual(bypass["operationalMode"], "=")
            self.assertNotIn("/graph/%s/enabled" % inst, active)
            seek = active["/graph/%s/seek" % inst]
            self.assertEqual(seek["uri"], seek_uri)
            self.assertEqual((seek["minimum"], seek["maximum"]), (0.0, 100.0))
        loop_map = active["/graph/click/loop_start"]
        self.assertEqual(loop_map["uri"], "/cv/graph/cycler/click_loop")
        self.assertEqual((loop_map["minimum"], loop_map["maximum"]), (0.0, 100.0))
        for gate, inst in (("gate_bass", "bass"), ("gate_drums", "drums"), ("gate_vocals", "vocals")):
            volume = active["/graph/%s/volume" % inst]
            self.assertEqual(volume["uri"], "/cv/graph/cycler/" + gate)
            self.assertEqual((volume["minimum"], volume["maximum"]), (0.0, 100.0))
        for port in gp.ANNOUNCER_INPUTS:
            mapping = active["/graph/announcer/" + port]
            self.assertEqual(mapping["uri"], "/cv/graph/cycler/" + port)
            self.assertEqual((mapping["minimum"], mapping["maximum"]), (0.0, 1.0))
            self.assertEqual(mapping["operationalMode"], "=")
        self.assertNotIn("/graph/announcer/:bypass", active)
        # The enabled map for drums succeeded before bass was refused and must
        # be cleared rather than left beside the fallback bypass map.
        self.assertTrue(any(url.endswith("/graph/drums/enabled") and json.loads(data).get("uri") == "null"
                            for url, data in opener.calls if "/effect/parameter/address/" in url))
        maps = gp._rehearsal_cv_maps("enabled")
        self.assertTrue(all(
            port == ("run" if instance == gp.ANNOUNCER_INSTANCE else "enabled")
            for source, _l, instance, port, *_rest in maps if source in ("run", "stem_run")))
        enabled_sources = {instance: source for source, _l, instance, port, *_rest in maps
                           if port == "enabled"}
        self.assertEqual(enabled_sources, {
            "/graph/click": "run", "/graph/drums": "stem_run",
            "/graph/bass": "stem_run", "/graph/vocals": "stem_run"})


def _fallback_bundle_bytes(title="Whole - Rehearsal - Test Song", cv_mode="bypass", bypassed=True, seek=100.0,
                           leading_snapshots=None, flips=None, ttl_flips=None,
                           announcer_volume=100.0, announcer_bypassed=False, include_announcer=True,
                           ttl_announcer=True, announcer_arcs=True):
    names = ("drums", "bass", "vocals", "click")
    targets = {name: "/home/pistomp/data/user-files/Audio Tracks/test-%s.flac" % name for name in names}
    nam_target = "/home/pistomp/data/user-files/NAM Models/test.nam"
    player_ports = {
        "host_sync": 0.0, "loop_mode": 1.0, "keep_loop_on_track": 0.0, "volume": 100.0,
        "enabled": 0.0 if bypassed else 1.0, "seek": seek, "loop_start": 12.5, "loop_end": 100.0,
    }
    data = {"nam": {"parameters": {gp.NAM_MODEL_PARAM: nam_target},
                   "ports": {"input_level": 0.0, "output_level": 0.0}}}
    for name in names:
        ports = dict(player_ports)
        if name == "click":
            ports["loop_start"] = 4.0
        data[name] = {"parameters": {gp.AUDIOFILE_PATH_PARAM: targets[name]},
                      "ports": ports, "bypassed": bypassed}
    flip_ports = {"flip_bass": 0.5, "flip_drums": 0.5, "flip_vocals": 0.5}
    if flips:
        flip_ports.update(flips)
    data["cycler"] = {"ports": dict(
        {"tag": 7.0, "next": 0.5, "pre_roll": 0.25, "snapshot": 1.0, "click_loop": 4.0}, **flip_ports)}
    if include_announcer:
        data["announcer"] = {
            "ports": {"run": 0.0, "gate_bass": 1.0, "gate_drums": 1.0,
                      "gate_vocals": 1.0, "volume": announcer_volume},
            "bypassed": announcer_bypassed,
        }
    snapshots = {"snapshots": list(leading_snapshots or []) + [
        {"name": title, "data": data},
    ]}
    addresses = {}
    for source, label, instance, port, minimum, maximum, _value in gp._rehearsal_cv_maps(cv_mode):
        uri = "/cv/graph/cycler/" + source
        item = addresses.setdefault(uri, {"name": label, "addrs": []})
        item["addrs"].append({"instance": instance.replace("/graph/", "", 1), "port": port,
                              "minimum": minimum, "maximum": maximum, "operational_mode": "="})
    ttl_lines = [
        '<Rehearsal_Backing.pedalboard> a ingen:Pedalboard; doap:name "Rehearsal Backing" .',
        '<nam> lv2:prototype <%s> .' % gp.NAM_URI,
        '<cycler> lv2:prototype <%s> .' % gp.STEM_CYCLER_URI,
    ]
    if ttl_announcer:
        ttl_lines.append('<announcer> lv2:prototype <%s> .' % gp.ANNOUNCER_URI)
    for name in names:
        ttl_lines.append('<%s> lv2:prototype <%s> .' % (name, gp.AUDIOFILE_PLUS_URI))
    arcs = [("capture_1", "nam/input"), ("nam/output", "playback_1"), ("nam/output", "playback_2")]
    for name in names:
        arcs.append((name + "/lv2_audio_out_1", "playback_1"))
        arcs.append((name + "/lv2_audio_out_2", "playback_2"))
    if announcer_arcs:
        arcs.append(("announcer/out_l", "playback_1"))
        arcs.append(("announcer/out_r", "playback_2"))
    for src, dst in arcs:
        ttl_lines.append("ingen:tail <%s> ; ingen:head <%s> ." % (src, dst))
    ttl_lines.append(
        "<cycler/next> midi:binding [ midi:channel 13 ; midi:controllerNumber 61 ; ] .")
    ttl_flip_ports = {"flip_bass": 0.5, "flip_drums": 0.5, "flip_vocals": 0.5}
    if ttl_flips:
        ttl_flip_ports.update(ttl_flips)
    for flip, value in ttl_flip_ports.items():
        ttl_lines.append("<cycler/%s> ingen:value %s ; a lv2:ControlPort ." % (flip, "%f" % value))
    ttl = "\n".join(ttl_lines).encode("utf-8")
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tf:
        for rel, payload in (
            ("Rehearsal_Backing.pedalboard/snapshots.json", json.dumps(snapshots).encode("utf-8")),
            ("Rehearsal_Backing.pedalboard/addressings.json", json.dumps(addresses).encode("utf-8")),
            ("Rehearsal_Backing.pedalboard/Rehearsal_Backing.ttl", ttl),
        ):
            info = tarfile.TarInfo(rel)
            info.size = len(payload)
            tf.addfile(info, io.BytesIO(payload))
    entry = {"snapshot_name": title, "snapshot_index": 0, "targets": targets,
             "click_loop_start_percent": 4.0, "click_loop_end_percent": 100.0,
             "stem_loop_start_percent": 12.5, "stem_loop_end_percent": 100.0,
             "pre_roll_seconds": 0.25, "snapshot_token": 1, "tag": 7}
    return out.getvalue(), entry, nam_target, {"input_level": 0.0, "output_level": 0.0}


class _PackBundleOpener:
    def __init__(self, payload):
        self.payload = payload

    def open(self, req, timeout=600):
        return _RehearsalRecordingResponse(200, self.payload)


class CvFallbackVerifyTests(unittest.TestCase):
    def test_verify_accepts_fallback_bundle_and_rejects_wrong_bypass_expectation(self):
        payload, entry, nam_target, levels = _fallback_bundle_bytes(cv_mode="bypass", bypassed=True)
        opener = _PackBundleOpener(payload)
        verified = gp._verify_rehearsal_bundle(
            "http://pistomp.invalid", "/home/pistomp/data/.pedalboards/Rehearsal_Backing.pedalboard",
            [entry], nam_target, levels, opener, cv_mode="bypass")
        self.assertEqual(verified["cv_mode"], "bypass")
        self.assertIn("/cv/graph/cycler/run", verified["cycler_cv_maps"])
        with self.assertRaises(gp.PipelineError) as ctx:
            gp._verify_rehearsal_bundle(
                "http://pistomp.invalid", "/home/pistomp/data/.pedalboards/Rehearsal_Backing.pedalboard",
                [entry], nam_target, levels, _PackBundleOpener(payload), cv_mode="enabled")
        self.assertIn("bypassed is True, expected False", str(ctx.exception))

    def test_verify_accepts_enabled_mode_bundle(self):
        payload, entry, nam_target, levels = _fallback_bundle_bytes(
            cv_mode="enabled", bypassed=False)
        verified = gp._verify_rehearsal_bundle(
            "http://pistomp.invalid", "/home/pistomp/data/.pedalboards/Rehearsal_Backing.pedalboard",
            [entry], nam_target, levels, _PackBundleOpener(payload), cv_mode="enabled")
        self.assertEqual(verified["cv_mode"], "enabled")

    def test_verify_accepts_another_song_snapshot_before_current_song(self):
        payload, entry, nam_target, levels = _fallback_bundle_bytes(
            cv_mode="enabled", bypassed=False,
            leading_snapshots=[{"name": "Whole - Rehearsal - First Song", "data": {}}])
        verified = gp._verify_rehearsal_bundle(
            "http://pistomp.invalid", "/home/pistomp/data/.pedalboards/Rehearsal_Backing.pedalboard",
            [entry], nam_target, levels, _PackBundleOpener(payload), cv_mode="enabled")
        self.assertEqual(verified["snapshot_names"][0], "Whole - Rehearsal - First Song")
        self.assertIn(entry["snapshot_name"], verified["snapshots"])

    def test_verify_rejects_legacy_full_title_snapshot_for_same_song(self):
        payload, entry, nam_target, levels = _fallback_bundle_bytes(
            title="Whole - Rehearsal - AYGGMW", cv_mode="enabled", bypassed=False,
            leading_snapshots=[{"name": "Whole - Rehearsal - " + SONG_TITLE, "data": {}}])
        entry["song"] = SONG_TITLE
        with self.assertRaises(gp.PipelineError) as ctx:
            gp._verify_rehearsal_bundle(
                "http://pistomp.invalid", "/home/pistomp/data/.pedalboards/Rehearsal_Backing.pedalboard",
                [entry], nam_target, levels, _PackBundleOpener(payload), cv_mode="enabled")
        self.assertIn("old-format snapshot", str(ctx.exception))
        self.assertIn("Lenny Kravitz - Are You Gonna Go My Way", str(ctx.exception))

    def test_verify_rejects_snapshot_seek_zero(self):
        payload, entry, nam_target, levels = _fallback_bundle_bytes(cv_mode="enabled", bypassed=False, seek=0.0)
        with self.assertRaises(gp.PipelineError) as ctx:
            gp._verify_rehearsal_bundle(
                "http://pistomp.invalid", "/home/pistomp/data/.pedalboards/Rehearsal_Backing.pedalboard",
                [entry], nam_target, levels, _PackBundleOpener(payload), cv_mode="enabled")
        self.assertIn("seek is 0.0, expected 100.0", str(ctx.exception))

    def test_verify_rejects_wrong_pre_roll(self):
        payload, entry, nam_target, levels = _fallback_bundle_bytes(cv_mode="enabled", bypassed=False)
        entry["pre_roll_seconds"] = 0.5
        with self.assertRaises(gp.PipelineError) as ctx:
            gp._verify_rehearsal_bundle(
                "http://pistomp.invalid", "/home/pistomp/data/.pedalboards/Rehearsal_Backing.pedalboard",
                [entry], nam_target, levels, _PackBundleOpener(payload), cv_mode="enabled")
        self.assertIn("cycler pre_roll is 0.25, expected 0.5", str(ctx.exception))

    def test_verify_rejects_wrong_snapshot_token(self):
        payload, entry, nam_target, levels = _fallback_bundle_bytes(cv_mode="enabled", bypassed=False)
        entry["snapshot_token"] = 2
        with self.assertRaises(gp.PipelineError) as ctx:
            gp._verify_rehearsal_bundle(
                "http://pistomp.invalid", "/home/pistomp/data/.pedalboards/Rehearsal_Backing.pedalboard",
                [entry], nam_target, levels, _PackBundleOpener(payload), cv_mode="enabled")
        self.assertIn("cycler snapshot is 1.0, expected 2", str(ctx.exception))

    def test_verify_rejects_snapshot_flip_left_at_old_default(self):
        payload, entry, nam_target, levels = _fallback_bundle_bytes(
            cv_mode="enabled", bypassed=False, flips={"flip_drums": 0.0})
        with self.assertRaises(gp.PipelineError) as ctx:
            gp._verify_rehearsal_bundle(
                "http://pistomp.invalid", "/home/pistomp/data/.pedalboards/Rehearsal_Backing.pedalboard",
                [entry], nam_target, levels, _PackBundleOpener(payload), cv_mode="enabled")
        self.assertIn("cycler flip_drums is 0.0, expected 0.5", str(ctx.exception))

    def test_verify_rejects_ttl_flip_left_at_old_default(self):
        payload, entry, nam_target, levels = _fallback_bundle_bytes(
            cv_mode="enabled", bypassed=False, ttl_flips={"flip_bass": 0.0})
        with self.assertRaises(gp.PipelineError) as ctx:
            gp._verify_rehearsal_bundle(
                "http://pistomp.invalid", "/home/pistomp/data/.pedalboards/Rehearsal_Backing.pedalboard",
                [entry], nam_target, levels, _PackBundleOpener(payload), cv_mode="enabled")
        self.assertIn("TTL cycler/flip_bass is '0.000000', expected 0.5", str(ctx.exception))


class LiveHelperStateTests(unittest.TestCase):
    def _live(self, enabled, bypass, volumes, seek):
        def player(name):
            return {"ports": {"enabled": enabled[name], ":bypass": bypass[name],
                              "volume": volumes[name], "seek": seek[name],
                              "loop_mode": 1.0, "host_sync": 0.0},
                    "outputs": {"length": 217.0, "position": 0.0},
                    "parameters": {}}
        return {"players": {name: player(name) for name in ("drums", "bass", "vocals", "click")},
                "cycler": {"ports": {}, "outputs": {}}}

    def test_state_zero_reads_enabled_off_and_volume_one_hundred(self):
        import test_rehearsal_live as live
        self.assertEqual(live._expected_volumes(0),
                         {"drums": 100.0, "bass": 100.0, "vocals": 100.0, "click": 100.0})
        sample = self._live(
            {"drums": 0.0, "bass": 0.0, "vocals": 0.0, "click": 0.0},
            {"drums": 0.0, "bass": 0.0, "vocals": 0.0, "click": 0.0},
            {"drums": 100.0, "bass": 100.0, "vocals": 100.0, "click": 100.0},
            {"drums": 100.0, "bass": 100.0, "vocals": 100.0, "click": 100.0})
        bits, view = live._state_from_live(sample, "enabled")
        self.assertEqual(bits, 0)
        live._assert_player_state(sample, 0, "host sample", "enabled")

    def test_spread_report_ignores_single_monitor_feedback_spike(self):
        import test_rehearsal_live as live
        samples = [
            {"spread": {"spread_frames": 90.0}},
            {"spread": {"spread_frames": 6468.14}},
            {"spread": {"spread_frames": 120.0}},
        ]
        report = live._spread_report(samples, 4410.0)
        self.assertTrue(report["ok"])
        self.assertEqual(report["max_spread_frames"], 120.0)
        self.assertEqual(report["max_sample_spread_frames"], 6468.14)
        self.assertEqual(report["isolated_spike_frames"], [6468.14])
        self.assertEqual(report["sustained_spread_frames"], [])

    def test_spread_report_fails_sustained_or_edge_spikes(self):
        import test_rehearsal_live as live
        sustained = [
            {"spread": {"spread_frames": 90.0}},
            {"spread": {"spread_frames": 5000.0}},
            {"spread": {"spread_frames": 6000.0}},
            {"spread": {"spread_frames": 110.0}},
        ]
        report = live._spread_report(sustained, 4410.0)
        self.assertFalse(report["ok"])
        self.assertEqual(report["sustained_spread_frames"], [5000.0, 6000.0])
        self.assertEqual(report["isolated_spike_frames"], [])
        edge = [{"spread": {"spread_frames": 5000.0}}, {"spread": {"spread_frames": 100.0}}]
        report = live._spread_report(edge, 4410.0)
        self.assertFalse(report["ok"])
        self.assertEqual(report["sustained_spread_frames"], [5000.0])
        self.assertEqual(live._spread_report([], 4410.0)["ok"], False)

    def test_bypass_mode_reads_bypass_off_and_accepts_state_zero(self):
        import test_rehearsal_live as live
        sample = self._live(
            {"drums": 0.0, "bass": 0.0, "vocals": 0.0, "click": 0.0},
            {"drums": 1.0, "bass": 1.0, "vocals": 1.0, "click": 1.0},
            {"drums": 100.0, "bass": 100.0, "vocals": 100.0, "click": 100.0},
            {"drums": 100.0, "bass": 100.0, "vocals": 100.0, "click": 100.0})
        bits, _view = live._state_from_live(sample, "bypass")
        self.assertEqual(bits, 0)
        live._assert_player_state(sample, 0, "host bypass sample", "bypass")
        playing = self._live(
            {"drums": 0.0, "bass": 0.0, "vocals": 0.0, "click": 0.0},
            {"drums": 0.0, "bass": 0.0, "vocals": 0.0, "click": 0.0},
            {"drums": 100.0, "bass": 100.0, "vocals": 100.0, "click": 100.0},
            {"drums": 100.0, "bass": 100.0, "vocals": 100.0, "click": 0.0})
        live._assert_player_state(playing, 7, "host bypass play", "bypass")

    def test_state_output_wins_during_pre_roll_and_settle(self):
        import test_rehearsal_live as live
        sample = self._live(
            {"drums": 0.0, "bass": 0.0, "vocals": 0.0, "click": 0.0},
            {"drums": 0.0, "bass": 0.0, "vocals": 0.0, "click": 0.0},
            {"drums": 100.0, "bass": 100.0, "vocals": 100.0, "click": 100.0},
            {"drums": 0.0, "bass": 0.0, "vocals": 0.0, "click": 0.0})
        sample["cycler"]["outputs"] = {"state": 1.0}
        bits, _view = live._state_from_live(sample, "enabled")
        self.assertEqual(bits, 7)
        sample["cycler"]["outputs"] = {"state": 2.0}
        bits, _view = live._state_from_live(sample, "enabled")
        self.assertEqual(bits, 6)
        sample["cycler"]["outputs"] = {"state": 0.0}
        bits, _view = live._state_from_live(sample, "enabled")
        self.assertEqual(bits, 0)

    def test_file_manager_listing_parses_and_unescapes_names(self):
        from unittest import mock
        body = (
            b'<a href="/download/file/Audio%20Tracks/.gitkeep">.gitkeep</a>'
            b'<a href="/download/file/Audio%20Tracks/Song%20-%20rehearsal%20-%20click.flac">Song - rehearsal - click.flac</a>'
            b'<a href="/download/file/Other/x.flac">Other</a>')
        with mock.patch.object(gp, "_request", return_value=(200, b"", body)):
            names = gp._list_user_files("http://pistomp.invalid:8081", "Audio Tracks", object())
        self.assertEqual(names, [".gitkeep", "Song - rehearsal - click.flac"])

    def test_file_manager_delete_posts_confirmation_url_and_checks_removal(self):
        from unittest import mock
        calls = []

        def fake_request(opener, method, url, **kwargs):
            calls.append((method, url))
            return 200, b"", b"ok"

        with mock.patch.object(gp, "_request", fake_request),                 mock.patch.object(gp, "_file_manager_head", return_value=(404, None, "url")):
            gp._delete_user_file(
                "http://pistomp.invalid:8081", "Audio Tracks", "Song (2).flac", object())
        self.assertEqual(calls, [(
            "POST",
            "http://pistomp.invalid:8081/remove/Audio%20Tracks/Song%20%282%29.flac",
        )])
        with mock.patch.object(gp, "_request", fake_request),                 mock.patch.object(gp, "_file_manager_head", return_value=(200, 12, "url")):
            with self.assertRaises(gp.PipelineError):
                gp._delete_user_file(
                    "http://pistomp.invalid:8081", "Audio Tracks", "Song (2).flac", object())

    def test_parser_reads_bypass_from_add_message_without_param_set(self):
        import test_rehearsal_live as live

        def messages(bypassed, seek):
            rows = []
            for inst in ("drums", "bass", "vocals", "click"):
                rows.append("add /graph/%s urn:danmigdev:audiofile-plus 0.0 0.0 %d 4.2 0 label 0 1" % (inst, bypassed))
                rows.append("param_set /graph/%s volume 100.0" % inst)
                rows.append("param_set /graph/%s enabled 0.0" % inst)
                rows.append("param_set /graph/%s loop_mode 1.0" % inst)
                rows.append("param_set /graph/%s host_sync 0.0" % inst)
                inst_seek = seek if inst == "click" else 100.0
                rows.append("param_set /graph/%s seek %.1f" % (inst, inst_seek))
            return rows

        stopped = gp._parse_rehearsal_state(messages(1, 100.0))
        self.assertEqual(stopped["players"]["drums"]["ports"][":bypass"], 1.0)
        bits, _view = live._state_from_live(stopped, "bypass")
        self.assertEqual(bits, 0)
        live._assert_player_state(stopped, 0, "fresh bypass socket", "bypass")
        playing = gp._parse_rehearsal_state(messages(0, 0.0))
        self.assertEqual(playing["players"]["drums"]["ports"][":bypass"], 0.0)
        live._assert_player_state(playing, 7, "fresh bypass playing socket", "bypass")
      


class RehearsalPlayerSnapshotTests(unittest.TestCase):
    def _pair(self):
        class Observer:
            def __init__(self):
                self.messages = []

        class Sender:
            def __init__(self, observer):
                self.observer = observer
                self.sent = []

            def send_text(self, text):
                self.sent.append(text)
                if text.startswith("param_set "):
                    _cmd, port, value = text.split(" ", 2)
                    inst, sym = port.rsplit("/", 1)
                    self.observer.messages.append(
                        "param_set %s %s %f" % (inst, sym, float(value)))
                elif text.startswith("patch_set "):
                    _cmd, inst, uri, vtype, value = text.split(" ", 4)
                    self.observer.messages.append(
                        "patch_set %s 1 %s %s %s" % (inst, uri, vtype, value))

        observer = Observer()
        return Sender(observer), observer

    def test_each_player_gets_own_file_and_parks_volume_after_path_load(self):
        targets = {
            "drums": "/home/pistomp/data/user-files/Audio Tracks/song - rehearsal - drums.flac",
            "bass": "/home/pistomp/data/user-files/Audio Tracks/song - rehearsal - bass.flac",
            "vocals": "/home/pistomp/data/user-files/Audio Tracks/song - rehearsal - vocals.flac",
            "click": "/home/pistomp/data/user-files/Audio Tracks/song - rehearsal - click.flac",
        }
        for role, instance in gp.REHEARSAL_PLAYERS:
            sender, observer = self._pair()
            gp._configure_rehearsal_player(
                sender, observer, role, instance, targets, 12.5, 100.0, "enabled")
            paths = [t for t in sender.sent if t.startswith("patch_set ")]
            self.assertEqual(len(paths), 1, role)
            self.assertTrue(paths[0].endswith(targets[role]), paths[0])
            path_index = sender.sent.index(paths[0])
            after = sender.sent[path_index + 1:]
            self.assertIn("param_set %s/seek 100" % instance, after, role)
            self.assertIn("param_set %s/volume 100" % instance, after, role)
            self.assertNotIn("enabled", " ".join(sender.sent), role)
            self.assertIn("param_set %s/volume 100" % instance, after, role)
            self.assertEqual(sender.sent[-1], "param_set %s/:bypass 0" % instance)

    def test_bypass_mode_leaves_player_bypassed_after_path_load(self):
        sender, observer = self._pair()
        targets = {name: "/files/%s.flac" % name for name, _inst in gp.REHEARSAL_PLAYERS}
        gp._configure_rehearsal_player(
            sender, observer, "vocals", "/graph/vocals", targets, 15.5, 100.0, "bypass")
        self.assertEqual(sender.sent[-1], "param_set /graph/vocals/:bypass 1")
        path_index = next(i for i, t in enumerate(sender.sent) if t.startswith("patch_set "))
        self.assertIn("param_set /graph/vocals/volume 100", sender.sent[path_index + 1:])
        self.assertNotIn("enabled", " ".join(sender.sent))


class WebSocketEchoTests(unittest.TestCase):
    def test_loop_echoes_data_ready_counter_for_mod_ui_meter_ready_gate(self):
        import base64
        import hashlib
        import socket
        import struct
        import threading
        import time

        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]
        observed = {}

        def serve():
            conn, _addr = server.accept()
            request = b""
            while b"\r\n\r\n" not in request:
                request += conn.recv(4096)
            key = None
            for line in request.decode("ascii").split("\r\n"):
                if line.lower().startswith("sec-websocket-key:"):
                    key = line.split(":", 1)[1].strip()
            accept = base64.b64encode(hashlib.sha1(
                (key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()).decode("ascii")
            conn.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                          "Connection: Upgrade\r\nSec-WebSocket-Accept: %s\r\n\r\n" % accept).encode("ascii"))
            payload = b"data_ready 7"
            conn.sendall(bytes([0x81, len(payload)]) + payload)
            conn.settimeout(3.0)
            try:
                header = conn.recv(2)
                if len(header) == 2 and (header[1] & 0x7F) < 126:
                    mask = conn.recv(4)
                    body = conn.recv(header[1] & 0x7F)
                    observed["echo"] = bytes(b ^ mask[i % 4] for i, b in enumerate(body))
            finally:
                conn.close()

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        ws = gp._WebSocket("127.0.0.1", port)
        try:
            deadline = time.time() + 2.0
            while "echo" not in observed and time.time() < deadline:
                time.sleep(0.01)
            self.assertIn("data_ready 7", ws.messages)
            self.assertEqual(observed.get("echo"), b"data_ready 7")
        finally:
            ws.close()
            server.close()


def _cycler_info(version="1.0", state=False, flips=False, gui=False, new_ports=False):
    control_in = [{"symbol": "next"}, {"symbol": "tag"}]
    if flips:
        control_in += [{"symbol": "flip_bass"}, {"symbol": "flip_drums"}, {"symbol": "flip_vocals"}]
    if new_ports:
        control_in += [{"symbol": "pre_roll"}, {"symbol": "snapshot"}, {"symbol": "click_loop"}]
    control_out = [{"symbol": "state"}] if state else []
    cv_out = [{"symbol": "run"}, {"symbol": "seek"}]
    if new_ports:
        cv_out += [{"symbol": "stem_run"}, {"symbol": "stem_seek"}, {"symbol": "click_loop_cv"}]
    gui_info = {
        "resourcesDirectory": "", "iconTemplate": "", "settingsTemplate": "",
        "javascript": "", "stylesheet": "", "monitoredOutputs": [],
    }
    if gui:
        gui_info.update({
            "resourcesDirectory": "/home/pistomp/.lv2/stem-cycler.lv2/modgui",
            "iconTemplate": "/home/pistomp/.lv2/stem-cycler.lv2/modgui/icon.html",
            "settingsTemplate": "/home/pistomp/.lv2/stem-cycler.lv2/modgui/settings.html",
            "javascript": "/home/pistomp/.lv2/stem-cycler.lv2/modgui/javascript.js",
            "stylesheet": "/home/pistomp/.lv2/stem-cycler.lv2/modgui/stylesheet.css",
            "monitoredOutputs": ["state"],
        })
    return {
        "valid": True, "uri": gp.STEM_CYCLER_URI,
        "binary": "/home/pistomp/.lv2/stem-cycler.lv2/stem-cycler.so",
        "version": version, "gui": gui_info,
        "ports": {
            "control": {"input": control_in, "output": control_out},
            "cv": {"input": [], "output": cv_out},
        },
    }


class _CyclerInstallOpener:
    def __init__(self, before, after):
        self.before = before
        self.after = after
        self.installed = False
        self.calls = []

    def open(self, req, timeout=600):
        self.calls.append((req.method, req.full_url, req.data))
        if "/effect/install/" in req.full_url and req.method == "POST":
            self.installed = True
            payload = {"ok": True, "result": {"ok": True, "installed": [gp.STEM_CYCLER_URI]}}
            return _RehearsalRecordingResponse(200, json.dumps(payload).encode("utf-8"))
        if "/effect/get" in req.full_url:
            info = self.after if self.installed else self.before
            return _RehearsalRecordingResponse(200, json.dumps(info).encode("utf-8"))
        return _RehearsalRecordingResponse(404, b"not found")


class CyclerNeutralTests(unittest.TestCase):
    def test_park_flips_writes_neutral_for_every_flip(self):
        events = []
        originals = (gp._modui_param_set, gp.time.sleep)
        gp._modui_param_set = lambda s, o, port, value: events.append((port, value))
        gp.time.sleep = lambda seconds: None
        try:
            gp._park_cycler_flips("sender", "observer")
        finally:
            gp._modui_param_set, gp.time.sleep = originals
        self.assertEqual(events, [(gp.STEM_CYCLER_INSTANCE + "/" + flip, 0.5)
                                  for flip in gp.STEM_CYCLER_FLIPS])

    def test_reset_cycler_state_moves_tag_away_and_back(self):
        events = []
        originals = (gp._modui_param_set, gp.time.sleep)
        gp._modui_param_set = lambda s, o, port, value: events.append((port, value))
        gp.time.sleep = lambda seconds: events.append(("sleep", seconds))
        try:
            gp._reset_cycler_state("sender", "observer", 9)
            gp._reset_cycler_state("sender", "observer", 0)
        finally:
            gp._modui_param_set, gp.time.sleep = originals
        self.assertEqual(events, [
            (gp.STEM_CYCLER_INSTANCE + "/tag", 10.0), ("sleep", 0.15),
            (gp.STEM_CYCLER_INSTANCE + "/tag", 9.0),
            (gp.STEM_CYCLER_INSTANCE + "/tag", 1.0), ("sleep", 0.15),
            (gp.STEM_CYCLER_INSTANCE + "/tag", 0.0),
        ])

    def test_park_cycler_for_new_snapshot_bounces_the_live_tag(self):
        events = []
        originals = (gp._read_rehearsal_live, gp._modui_param_set, gp.time.sleep)
        gp._read_rehearsal_live = lambda base, settle=0.25: (
            events.append(("read", base)) or {"cycler": {"ports": {"tag": 1.0}}})
        gp._modui_param_set = lambda s, o, port, value: events.append((port, value))
        gp.time.sleep = lambda seconds: events.append(("sleep", seconds))
        try:
            gp._park_cycler_for_snapshot("http://test", "sender", "observer")
        finally:
            gp._read_rehearsal_live, gp._modui_param_set, gp.time.sleep = originals
        self.assertEqual(events, [
            ("read", "http://test"),
            (gp.STEM_CYCLER_INSTANCE + "/tag", 2.0), ("sleep", 0.15),
            (gp.STEM_CYCLER_INSTANCE + "/tag", 1.0), ("sleep", 0.25),
        ])

    def test_park_cycler_for_existing_snapshot_uses_its_tag_without_rereading(self):
        events = []
        originals = (gp._read_rehearsal_live, gp._modui_param_set, gp.time.sleep)
        gp._read_rehearsal_live = lambda base, settle=0.25: events.append(("read", base))
        gp._modui_param_set = lambda s, o, port, value: events.append((port, value))
        gp.time.sleep = lambda seconds: events.append(("sleep", seconds))
        try:
            gp._park_cycler_for_snapshot("http://test", "sender", "observer", tag=9.0)
        finally:
            gp._read_rehearsal_live, gp._modui_param_set, gp.time.sleep = originals
        self.assertEqual(events, [
            (gp.STEM_CYCLER_INSTANCE + "/tag", 10.0), ("sleep", 0.15),
            (gp.STEM_CYCLER_INSTANCE + "/tag", 9.0), ("sleep", 0.25),
        ])

    def test_park_cycler_without_a_live_tag_sends_nothing(self):
        events = []
        originals = (gp._read_rehearsal_live, gp._modui_param_set, gp.time.sleep)
        gp._read_rehearsal_live = lambda base, settle=0.25: (
            events.append(("read", base)) or {"cycler": {"ports": {}}})
        gp._modui_param_set = lambda s, o, port, value: events.append((port, value))
        gp.time.sleep = lambda seconds: events.append(("sleep", seconds))
        try:
            gp._park_cycler_for_snapshot("http://test", "sender", "observer")
        finally:
            gp._read_rehearsal_live, gp._modui_param_set, gp.time.sleep = originals
        self.assertEqual(events, [("read", "http://test")])


class StemCyclerInstallTests(unittest.TestCase):
    def test_missing_predicate_requires_state_flips_new_ports_version_and_gui(self):
        self.assertEqual(gp._stem_cycler_missing(_cycler_info("1.0")),
                         ["port state", "port stem_run", "port stem_seek", "port click_loop_cv",
                          "port flip_bass", "port flip_drums", "port flip_vocals",
                          "port pre_roll", "port snapshot", "port click_loop",
                          "version 1.4.0 (got '1.0')",
                          "gui resourcesDirectory", "gui iconTemplate",
                          "gui settingsTemplate", "gui javascript", "gui stylesheet",
                          "gui monitoredOutputs state"])
        self.assertEqual(gp._stem_cycler_missing(_cycler_info("1.2", True, True, True)),
                         ["port stem_run", "port stem_seek", "port click_loop_cv", "port pre_roll",
                          "port snapshot", "port click_loop", "version 1.4.0 (got '1.2')"])
        self.assertEqual(gp._stem_cycler_missing(_cycler_info("1.1", True, True, True, True)),
                         ["version 1.4.0 (got '1.1')"])
        self.assertEqual(gp._stem_cycler_missing(
            _cycler_info("1.4", True, True, True, True)), [])

    def test_valid_1_1_binary_does_not_skip_install(self):
        with tempfile.NamedTemporaryFile(prefix="stem-cycler-", suffix=".tar.gz", delete=False) as fh:
            fh.write(b"new stem cycler archive")
            archive = fh.name
        try:
            opener = _CyclerInstallOpener(_cycler_info("1.1", True, True, True),
                                          _cycler_info("1.4", True, True, True, True))
            result = gp._ensure_stem_cycler_installed(
                "http://pistomp.invalid", opener, HERE, bundle_path=archive)
        finally:
            os.remove(archive)
        self.assertTrue(result["installed"])
        self.assertEqual(result["version"], "1.4")
        install_calls = [url for method, url, _data in opener.calls
                         if method == "POST" and "/effect/install/" in url]
        self.assertEqual(len(install_calls), 1)
        self.assertEqual(install_calls[0], "http://pistomp.invalid/effect/install/")

    def test_current_bundle_skips_install(self):
        opener = _CyclerInstallOpener(
            _cycler_info("1.4", True, True, True, True), _cycler_info("1.4", True, True, True, True))
        result = gp._ensure_stem_cycler_installed(
            "http://pistomp.invalid", opener, HERE, bundle_path="not-used")
        self.assertFalse(result["installed"])
        self.assertEqual(result["version"], "1.4")
        self.assertFalse(any("/effect/install/" in url for _method, url, _data in opener.calls))

    def test_missing_archive_builds_with_working_container_engine(self):
        repo = tempfile.mkdtemp(prefix="stem-cycler-repo-")
        self.addCleanup(shutil.rmtree, repo, True)
        lv2_dir = os.path.join(repo, "stem-cycler.lv2")
        os.makedirs(lv2_dir)
        with open(os.path.join(lv2_dir, "build-aarch64.sh"), "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\n")
        runs = []

        class _Probe:
            def __init__(self, returncode):
                self.returncode = returncode
                self.stdout = ""
                self.stderr = ""

        def fake_run(cmd, **kwargs):
            runs.append((list(cmd), kwargs.get("cwd"), dict(kwargs.get("env") or {})))
            if cmd[1:] == ["images"]:
                return _Probe(0 if cmd[0].endswith("docker") else 1)
            if cmd[1:3] == ["image", "exists"]:
                return _Probe(1)
            if cmd == ["bash", "build-aarch64.sh"]:
                archive = os.path.join(lv2_dir, "build", "stem-cycler.lv2.tar.gz")
                os.makedirs(os.path.dirname(archive), exist_ok=True)
                with open(archive, "wb") as fh:
                    fh.write(b"new stem cycler archive")
                return _Probe(0)
            raise AssertionError("unexpected command %r" % (cmd,))

        opener = _CyclerInstallOpener(_cycler_info("1.1", True, True, True),
                                      _cycler_info("1.4", True, True, True, True))
        originals = (gp.shutil.which, gp.subprocess.run)
        gp.shutil.which = lambda name: {"podman": "/usr/bin/podman", "docker": "/usr/bin/docker"}.get(name)
        gp.subprocess.run = fake_run
        try:
            result = gp._ensure_stem_cycler_installed("http://pistomp.invalid", opener, repo)
        finally:
            gp.shutil.which, gp.subprocess.run = originals
        self.assertTrue(result["installed"])
        self.assertEqual(result["version"], "1.4")
        bash_runs = [r for r in runs if r[0] == ["bash", "build-aarch64.sh"]]
        self.assertEqual(len(bash_runs), 1)
        self.assertEqual(bash_runs[0][1], lv2_dir)
        self.assertEqual(bash_runs[0][2].get("ENGINE"), "docker")


def _announcer_info(version="1.0", inputs=None, outputs=None, valid=True, binary=True):
    control_in = [{"symbol": symbol} for symbol in (
        "run", "gate_bass", "gate_drums", "gate_vocals", "volume") if inputs is None or symbol in inputs]
    audio_out = [{"symbol": symbol} for symbol in ("out_l", "out_r") if outputs is None or symbol in outputs]
    return {
        "valid": valid, "uri": gp.ANNOUNCER_URI,
        "binary": "/home/pistomp/.lv2/stem-announcer.lv2/stem-announcer.so" if binary else "",
        "version": version,
        "ports": {
            "control": {"input": control_in, "output": []},
            "audio": {"input": [], "output": audio_out},
        },
    }


def _announcer_archive_bytes(missing=None, extra=None):
    out = io.BytesIO()
    expected = list(gp._announcer_archive_entries())
    if extra:
        expected.extend(extra)
    with tarfile.open(fileobj=out, mode="w:gz") as tf:
        for rel in expected:
            if rel == missing:
                continue
            payload = b"announcer fixture"
            info = tarfile.TarInfo(rel)
            info.size = len(payload)
            tf.addfile(info, io.BytesIO(payload))
    return out.getvalue()


class _AnnouncerInstallOpener:
    def __init__(self, before, after):
        self.before = before
        self.after = after
        self.installed = False
        self.calls = []

    def open(self, req, timeout=600):
        self.calls.append((req.method, req.full_url, req.data))
        if "/effect/install/" in req.full_url and req.method == "POST":
            self.installed = True
            payload = {"ok": True, "result": {"ok": True, "installed": [gp.ANNOUNCER_URI]}}
            return _RehearsalRecordingResponse(200, json.dumps(payload).encode("utf-8"))
        if "/effect/get" in req.full_url:
            info = self.after if self.installed else self.before
            return _RehearsalRecordingResponse(200, json.dumps(info).encode("utf-8"))
        return _RehearsalRecordingResponse(404, b"not found")


class AnnouncerInstallTests(unittest.TestCase):
    def test_missing_predicate_requires_binary_ports_and_version(self):
        self.assertEqual(gp._announcer_missing({}), ["valid binary"])
        self.assertEqual(gp._announcer_missing(_announcer_info(valid=False)), ["valid binary"])
        self.assertEqual(gp._announcer_missing(_announcer_info(binary=False)), ["valid binary"])
        missing = gp._announcer_missing(_announcer_info(
            version="0.9", inputs={"run"}, outputs={"out_l"}))
        self.assertEqual(missing, [
            "port gate_bass", "port gate_drums", "port gate_vocals", "port volume",
            "audio output out_r", "version 1.0.0 (got '0.9')",
        ])
        self.assertEqual(gp._announcer_missing(_announcer_info()), [])
        self.assertEqual(gp._announcer_missing(_announcer_info(version="1.0.0")), [])

    def test_installs_missing_announcer_bundle(self):
        with tempfile.NamedTemporaryFile(prefix="stem-announcer-", suffix=".tar.gz", delete=False) as fh:
            fh.write(_announcer_archive_bytes())
            archive = fh.name
        self.addCleanup(os.remove, archive)
        opener = _AnnouncerInstallOpener(
            _announcer_info(version="0.9"), _announcer_info(version="1.0"))
        result = gp._ensure_announcer_installed(
            "http://pistomp.invalid", opener, HERE, bundle_path=archive)
        self.assertTrue(result["installed"])
        self.assertEqual(result["version"], "1.0")
        installs = [url for method, url, _data in opener.calls
                    if method == "POST" and "/effect/install/" in url]
        self.assertEqual(installs, ["http://pistomp.invalid/effect/install/"])

    def test_current_announcer_skips_install(self):
        opener = _AnnouncerInstallOpener(_announcer_info(), _announcer_info())
        result = gp._ensure_announcer_installed(
            "http://pistomp.invalid", opener, HERE, bundle_path="not-used")
        self.assertFalse(result["installed"])
        self.assertEqual(result["version"], "1.0")
        self.assertFalse(any("/effect/install/" in url for _m, url, _d in opener.calls))

    def test_archive_validation_requires_all_eight_clips(self):
        with tempfile.NamedTemporaryFile(prefix="stem-announcer-", suffix=".tar.gz", delete=False) as fh:
            fh.write(_announcer_archive_bytes())
            good = fh.name
        with tempfile.NamedTemporaryFile(prefix="stem-announcer-bad-", suffix=".tar.gz", delete=False) as fh:
            fh.write(_announcer_archive_bytes(missing="stem-announcer.lv2/clips/state7.wav"))
            bad = fh.name
        self.addCleanup(os.remove, good)
        self.addCleanup(os.remove, bad)
        gp._validate_announcer_archive(good)
        with self.assertRaises(gp.PipelineError) as ctx:
            gp._validate_announcer_archive(bad)
        self.assertIn("clips/state7.wav", str(ctx.exception))

    def test_install_rejects_archive_missing_a_clip_before_upload(self):
        with tempfile.NamedTemporaryFile(prefix="stem-announcer-bad-", suffix=".tar.gz", delete=False) as fh:
            fh.write(_announcer_archive_bytes(missing="stem-announcer.lv2/clips/state0.wav"))
            bad = fh.name
        self.addCleanup(os.remove, bad)
        opener = _AnnouncerInstallOpener(_announcer_info(version="0.9"), _announcer_info())
        with self.assertRaises(gp.PipelineError) as ctx:
            gp._ensure_announcer_installed(
                "http://pistomp.invalid", opener, HERE, bundle_path=bad)
        self.assertIn("clips/state0.wav", str(ctx.exception))
        self.assertFalse(any("/effect/install/" in url for _m, url, _d in opener.calls))


class AnnouncerVerifyTests(unittest.TestCase):
    def _verify(self, payload, cv_mode="enabled"):
        _data, entry, nam_target, levels = _fallback_bundle_bytes(cv_mode=cv_mode, bypassed=cv_mode != "enabled")
        return gp._verify_rehearsal_bundle(
            "http://pistomp.invalid", "/home/pistomp/data/.pedalboards/Rehearsal_Backing.pedalboard",
            [entry], nam_target, levels, _PackBundleOpener(payload), cv_mode=cv_mode)

    def test_verify_requires_announcer_plugin_data_and_wiring(self):
        payload, entry, nam_target, levels = _fallback_bundle_bytes(cv_mode="enabled", bypassed=False)
        verified = gp._verify_rehearsal_bundle(
            "http://pistomp.invalid", "/home/pistomp/data/.pedalboards/Rehearsal_Backing.pedalboard",
            [entry], nam_target, levels, _PackBundleOpener(payload), cv_mode="enabled")
        self.assertIn("announcer/out_l -> playback_1", verified["connections"])
        self.assertIn("announcer/out_r -> playback_2", verified["connections"])
        self.assertIn("/cv/graph/cycler/run", verified["cycler_cv_maps"])
        cases = [
            ({"include_announcer": False}, "lacks plugin data announcer"),
            ({"announcer_volume": 50.0}, "announcer volume is 50.0, expected 100.0"),
            ({"announcer_bypassed": True}, "announcer bypassed is True, expected False"),
            ({"ttl_announcer": False}, "missing Stem Announcer plugin prototype"),
            ({"announcer_arcs": False}, "missing connection announcer/out_l -> playback_1"),
        ]
        for kwargs, expected in cases:
            payload, entry, nam_target, levels = _fallback_bundle_bytes(
                cv_mode="enabled", bypassed=False, **kwargs)
            with self.assertRaises(gp.PipelineError) as ctx:
                gp._verify_rehearsal_bundle(
                    "http://pistomp.invalid",
                    "/home/pistomp/data/.pedalboards/Rehearsal_Backing.pedalboard",
                    [entry], nam_target, levels, _PackBundleOpener(payload), cv_mode="enabled")
            self.assertIn(expected, str(ctx.exception))

    def test_verify_rejects_addressings_without_announcer_maps(self):
        payload, entry, nam_target, levels = _fallback_bundle_bytes(cv_mode="enabled", bypassed=False)
        # Drop the announcer run map from the saved addressings.json.
        tf = tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz")
        files = {name: tf.extractfile(name).read() for name in tf.getnames()}
        tf.close()
        addr_name = next(name for name in files if name.endswith("addressings.json"))
        addr = json.loads(files[addr_name].decode("utf-8"))
        addr["/cv/graph/cycler/run"]["addrs"] = [
            row for row in addr["/cv/graph/cycler/run"]["addrs"] if row["instance"] != "announcer"]
        files[addr_name] = json.dumps(addr).encode("utf-8")
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w:gz") as archive:
            for name, data in files.items():
                info = tarfile.TarInfo(name)
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
        with self.assertRaises(gp.PipelineError) as ctx:
            gp._verify_rehearsal_bundle(
                "http://pistomp.invalid",
                "/home/pistomp/data/.pedalboards/Rehearsal_Backing.pedalboard",
                [entry], nam_target, levels, _PackBundleOpener(out.getvalue()), cv_mode="enabled")
        self.assertIn("/cv/graph/cycler/run lacks mapping", str(ctx.exception))


class AnnouncerStateParserTests(unittest.TestCase):
    def test_parser_reads_announcer_port_and_uri(self):
        parsed = gp._parse_rehearsal_state([
            "add /graph/announcer urn:mogul:stem-announcer 950.0 380.0 0 1.0 0 label 0 0",
            "param_set /graph/announcer volume 100.0",
            "param_set /graph/announcer run 0.0",
        ])
        self.assertEqual(parsed["announcer"]["uri"], gp.ANNOUNCER_URI)
        self.assertEqual(parsed["announcer"]["ports"]["volume"], 100.0)
        self.assertEqual(parsed["announcer"]["ports"]["run"], 0.0)
