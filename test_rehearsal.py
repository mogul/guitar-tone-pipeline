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

    def test_section_frames_and_shared_loop_percentage(self):
        start = REAL_BEATS[21]
        end = REAL_BEATS[27]
        section = {"name": "Bridge", "start": start, "end": end}
        plan = gp._plan_rehearsal_set(SONG_TITLE, self.grid, SAMPLE_RATE, CHANNELS, 1000000, section)
        guard = int(round(0.25 * SAMPLE_RATE))
        leadin = int(round((REAL_BEATS[24] - REAL_BEATS[21]) * SAMPLE_RATE))
        music = int(round(end * SAMPLE_RATE)) - int(round(start * SAMPLE_RATE))
        total = guard + leadin + music
        self.assertEqual(plan["total_frames"], total)
        self.assertAlmostEqual(plan["loop_start_percent"], round(100.0 * (guard + leadin) / total, 9), places=9)
        self.assertEqual(plan["loop_end_percent"], 100.0)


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
        total = guard + leadin + FRAMES
        expected_loop = round(100.0 * (guard + leadin) / total, 9)
        self.assertEqual(entry["snapshot_name"], "Rehearsal - " + SONG_TITLE)
        self.assertEqual(entry["total_frames"], total)
        self.assertEqual(entry["loop_start_percent"], expected_loop)
        self.assertEqual(entry["loop_end_percent"], 100.0)
        self.assertEqual(set(entry["files"]), {"drums", "bass", "vocals", "click"})
        for role, meta in entry["files"].items():
            path = os.path.join(self.song_dir, meta["path"])
            self.assertTrue(os.path.isfile(path), path)
            info = gp._probe_flac(path, _ffprobe(), label=role)
            self.assertEqual(info["frames"], total)
            self.assertEqual(info["sample_rate"], SAMPLE_RATE)
            self.assertEqual(info["channels"], CHANNELS)
            self.assertEqual(meta["frames"], total)
            self.assertEqual(meta["sha256"], gp._sha256_file(path))
        # Drums are silent through the guard and lead-in and start with the
        # decoded stem at frame zero.
        drums_pcm = _decode_raw(os.path.join(self.song_dir, entry["files"]["drums"]["path"]))
        source_pcm = _decode_raw(self.probes["drums"]["path"])
        frame_bytes = CHANNELS * 4
        self.assertEqual(drums_pcm[:(guard + leadin) * frame_bytes], b"\x00" * ((guard + leadin) * frame_bytes))
        self.assertEqual(drums_pcm[(guard + leadin) * frame_bytes:(guard + leadin + 2000) * frame_bytes],
                         source_pcm[:2000 * frame_bytes])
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
        music_start = guard + leadin
        self.assertEqual(max(abs(v) for v in channel_samples[music_start:]), 0)
        offsets = [int(round((REAL_BEATS[5 + i] - REAL_BEATS[5]) * SAMPLE_RATE)) for i in range(4)]
        window = 1500
        beat_peaks = [max(abs(v) for v in lead[offset:offset + window]) for offset in offsets]
        self.assertGreater(beat_peaks[0], beat_peaks[1], "downbeat should be accented")
        self.assertGreater(beat_peaks[1], 500)
        saved = state["rehearsal"]["sets"]["whole"]
        self.assertEqual(saved["files"]["drums"]["frames"], total)
        self.assertEqual(saved["loop_start_percent"], expected_loop)
        self.assertEqual(saved["guard_frames"], guard)
        self.assertEqual(saved["leadin_frames"], leadin)

    def test_section_assembly_uses_section_frames_and_keeps_whole_set(self):
        state = {"rehearsal": {}}
        whole_plan = gp._plan_rehearsal_set(SONG_TITLE, self.grid, SAMPLE_RATE, CHANNELS, FRAMES)
        gp._assemble_rehearsal_set(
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
        total = guard + leadin + music
        self.assertEqual(entry["snapshot_name"], "Rehearsal - " + SONG_TITLE + " - Bridge")
        self.assertEqual(entry["total_frames"], total)
        self.assertEqual(entry["music_frames"], music)
        self.assertEqual(entry["loop_start_percent"], round(100.0 * (guard + leadin) / total, 9))
        for role, meta in entry["files"].items():
            info = gp._probe_flac(os.path.join(self.song_dir, meta["path"]), _ffprobe(), label=role)
            self.assertEqual(info["frames"], total)
        # The section music starts at the picked section's first frame.
        drums_pcm = _decode_raw(os.path.join(self.song_dir, entry["files"]["drums"]["path"]))
        source_pcm = _decode_raw(self.probes["drums"]["path"])
        frame_bytes = CHANNELS * 4
        self.assertEqual(
            drums_pcm[(guard + leadin) * frame_bytes:(guard + leadin + 1000) * frame_bytes],
            source_pcm[start_frame * frame_bytes:(start_frame + 1000) * frame_bytes])
        self.assertIn("whole", state["rehearsal"]["sets"])
        self.assertIn("section:Bridge", state["rehearsal"]["sets"])

    def test_rehearsal_names_use_rehearsing_wording(self):
        self.assertEqual(gp.REHEARSAL_BOARD_TITLE, "Rehearsal Backing")
        for title in (gp._rehearsal_snapshot_name(SONG_TITLE),
                      gp._rehearsal_snapshot_name(SONG_TITLE, "Chorus x6")):
            self.assertIn("Rehearsal", title)
            self.assertNotIn("stem backing", title.lower())

    def test_cycler_tag_allocation_picks_unused_nonzero_value(self):
        state = {"rehearsal": {"snapshot_tags": {
            "Rehearsal - " + SONG_TITLE: 1,
            "Rehearsal - " + SONG_TITLE + " - Bridge": 2,
        }}}
        tag = gp._allocate_cycler_tag(state, {0, 1, 2})
        self.assertNotIn(tag, (0, 1, 2))
        self.assertTrue(1 <= tag <= 127)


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
        self.assertEqual(len(active), 11)
        for inst in ("drums", "bass", "vocals", "click"):
            bypass = active["/graph/%s/:bypass" % inst]
            self.assertEqual(bypass["uri"], "/cv/graph/cycler/run")
            self.assertEqual((bypass["minimum"], bypass["maximum"]), (0.0, 1.0))
            self.assertEqual(bypass["operationalMode"], "=")
            self.assertNotIn("/graph/%s/enabled" % inst, active)
            seek = active["/graph/%s/seek" % inst]
            self.assertEqual(seek["uri"], "/cv/graph/cycler/seek")
            self.assertEqual((seek["minimum"], seek["maximum"]), (0.0, 100.0))
        for gate, inst in (("gate_bass", "bass"), ("gate_drums", "drums"), ("gate_vocals", "vocals")):
            volume = active["/graph/%s/volume" % inst]
            self.assertEqual(volume["uri"], "/cv/graph/cycler/" + gate)
            self.assertEqual((volume["minimum"], volume["maximum"]), (0.0, 100.0))
        # The enabled map for drums succeeded before bass was refused and must
        # be cleared rather than left beside the fallback bypass map.
        self.assertTrue(any(url.endswith("/graph/drums/enabled") and json.loads(data).get("uri") == "null"
                            for url, data in opener.calls if "/effect/parameter/address/" in url))
        maps = gp._rehearsal_cv_maps("enabled")
        self.assertTrue(all(port == "enabled" for source, _l, _i, port, *_rest in maps if source == "run"))


def _fallback_bundle_bytes(title="Rehearsal - Test Song", cv_mode="bypass", bypassed=True, seek=100.0):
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
        data[name] = {"parameters": {gp.AUDIOFILE_PATH_PARAM: targets[name]},
                      "ports": dict(player_ports), "bypassed": bypassed}
    data["cycler"] = {"ports": {"tag": 7.0, "next": 0.5}}
    snapshots = {"snapshots": [
        {"name": "Default", "data": {}},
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
    for name in names:
        ttl_lines.append('<%s> lv2:prototype <%s> .' % (name, gp.AUDIOFILE_PLUS_URI))
    arcs = [("capture_1", "nam/input"), ("nam/output", "playback_1"), ("nam/output", "playback_2")]
    for name in names:
        arcs.append((name + "/lv2_audio_out_1", "playback_1"))
        arcs.append((name + "/lv2_audio_out_2", "playback_2"))
    for src, dst in arcs:
        ttl_lines.append("ingen:tail <%s> ; ingen:head <%s> ." % (src, dst))
    ttl_lines.append(
        "<cycler/next> midi:binding [ midi:channel 13 ; midi:controllerNumber 63 ; ] .")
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
    entry = {"snapshot_name": title, "snapshot_index": 1, "targets": targets,
             "loop_start_percent": 12.5, "loop_end_percent": 100.0, "tag": 7}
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

    def test_verify_rejects_snapshot_seek_zero(self):
        payload, entry, nam_target, levels = _fallback_bundle_bytes(cv_mode="enabled", bypassed=False, seek=0.0)
        with self.assertRaises(gp.PipelineError) as ctx:
            gp._verify_rehearsal_bundle(
                "http://pistomp.invalid", "/home/pistomp/data/.pedalboards/Rehearsal_Backing.pedalboard",
                [entry], nam_target, levels, _PackBundleOpener(payload), cv_mode="enabled")
        self.assertIn("seek is 0.0, expected 100.0", str(ctx.exception))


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
            {"drums": 0.0, "bass": 0.0, "vocals": 0.0, "click": 0.0})
        live._assert_player_state(playing, 7, "host bypass play", "bypass")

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
                rows.append("param_set /graph/%s seek %.1f" % (inst, seek))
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
