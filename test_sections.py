#!/usr/bin/env python3
"""Host tests for the Google Sheets section reader, parser, read-back and sync.

Fixtures come from recorded Lenny (114 bars, 5-beat pickup) and Green Day
(328 beats, duplicate beat-3 bar mark) readings. A local HTTP stub stands in
for Google's token and Sheets endpoints and for StemDeck's jobs API; no real
Google credentials or Google calls are used.
"""

import argparse
import base64
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import guitar_pipeline as gp

# A freshly generated, test-only 2048-bit RSA key. It is not a real credential.
TEST_PRIVATE_KEY = """-----BEGIN PRIVATE KEY-----
MIIEvAIBADANBgkqhkiG9w0BAQEFAASCBKYwggSiAgEAAoIBAQCIsZTt5JzVMdLH
qyLeYYmcUu6oJ1yPdwW0R0GqCyQQ8e8n3H/tzoOUixgw4tfeZIY+zjdJbCLdK5LS
vZUtk42XLMcWVbT13K59S1qmEc5AsJ4JUPvlE/htQG4yL1flP4fl9OwN2dYSy+H1
i22xA/PKUqWO3WBfkhLRD89Rs+cdQ2d7NEIzQINK2JgQf8PKeke6vn5+xYIkcZE5
12uSofNKu0daCG4+4GDO/1tcme1oNl+qeqwmMYxkL5DS9VoEARQJ9NVv/o3V8nb6
3cej0kiFgFgIgHzZQ8xSLyJwreBjHTJNCptIKrDOkaOovssrbqcfouc/Z59bBbcm
Qda3T2+rAgMBAAECggEAO4FezU7LjS2SzfPsinVYc/JQTWhRLW0JUSkB51XRPgUr
8KTXFf1kH1qLzeA6S+hj3lxkCfTmmnRZBp+cHMqShUBrbIgj7jHCze1rSUcQC+42
5eRYu6j9aQX20qb0cuo8rTj5N7BgNi+GLp+jQT9wtd9TjgVF6mTLBzKENFOGJSDr
MlBgP/4MMlnuLjEgfHtAF8DcJ44IrEmiQcU3/5HTJ+Mob5bEtPtdBsrOaI2spdYX
I+weVRGnQaboblfDBrXEvm4pH/nG+JYudSvlRI5WxW47IuwqMcjER3D9VqWY2K5T
48US+3IJ86DYp4DDQMo/sVqztAoKOR+lrO35ir6JOQKBgQDAK0nFzBvTX8nSBXvR
WKthEUusHy7mqEFhjdrmOBgsimu9PI8pq1SYeSWThODvmXbe41H6g8SCTCOaymer
mbMBAQc673FvMmImXUCsP061l5KInv26jFxwC86ciHGmYpyIIcPMjTm0+34x26kj
XrCp1sBPwPjJnCYV4IsHWjotMwKBgQC2GQ2pAnvvozemjPP+4ogQ8F90OkkAOVcA
9VefggNDFysMFtmEEp5xMzPLDUTuQKWWt5136bMvKxc+fCl5gVYh9uW88KCC3Ihz
FBVRDFH57zm9lMI9FdA2rhGNXNZxqPfAYZm4ymkwbZ9lgTZ0X8NUHfxAAf/1yrOL
7c/E5iADqQKBgEmUyaypGMZ42QhH/T8NmqGSQ81mK0k6h75Y2MZqGCeF4PcWpyKn
bb7sNE0mBhL4SiHSHOO1bJsPmFp+we9c7MOnpyMT5/VR728NKeRKYVL69KrHZhP2
BrcIblZVkF7LR3CArT43nS8FVS62Ey9t5GtDxWNEWn6oAZVC4zkvfTMtAoGABGBP
wrsLjXPHt5n1ly+Mg5OzR5DLBlVacOx0gaHXQDqDT1QRQCpOYnwPh5a3DF7DW/7n
quUT6FNJyLelK4VfM4vCc6r4wIxaPyHBbWQ1aCNGqPa1QFCQ42+Ffnc3tB2Sbq4p
ypYatw47YW4ch+lxQUlDMaqaoyaO8BL0BlBdfpkCgYB8FUArl1ZnSDGfttzQszX8
wok0uL99nY5f+OoNEXj7Wtg3LNfkafGkYjSphf0722OgAf1CUz4MVn3aeQD02HWA
5G/5I8FjmI8Jteh/0J7EKCgVq69hSl0wyFjEAG5DdIgY5UIUfPIfZA9QcI5bUP/a
U8CGoXyW2XIlwP8ZNs2Jrg==
-----END PRIVATE KEY-----
"""
TEST_SERVICE_EMAIL = "test-helper@example.iam.gserviceaccount.com"

LENNY_SONG = "Lenny Kravitz - Are You Gonna Go My Way"
GREEN_DAY_SONG = "Green Day - When I Come Around"

LENNY_TABLE_114 = (
    "Section\tBars\n"
    "Intro\t16\n"
    "Verse\t16\n"
    "Chorus\t6\n"
    "Interlude\t8\n"
    "Verse 2\t16\n"
    "Chorus 2\t7\n"
    "Breakdown\t8\n"
    "Solo\t17\n"
    "Interlude 2\t8\n"
    "Outro-Chorus\t12\n"
)

# Four-decimal beat interval from the recorded 128.489 bpm; 460 beats and a
# 215.354 s track match the Lenny job job reading used in the runbook.
LENNY_BEATS = [round(i * 215.354 / 460.0, 6) for i in range(460)]
LENNY_FIXED_GRID = {
    "duration": 215.354,
    "bars": [{"beat": 5, "beats_per_bar": 4}],
    "beats": LENNY_BEATS,
}
LENNY_RECORDED_GRID = {
    "duration": 215.354,
    "bars": [
        {"beat": 5, "beats_per_bar": 4},
        {"beat": 316, "beats_per_bar": 2},
        {"beat": 324, "beats_per_bar": 4},
        {"beat": 388, "beats_per_bar": 2},
        {"beat": 422, "beats_per_bar": 4},
    ],
    "beats": LENNY_BEATS,
}

# Green Day: 328 beats, pickup 3, duplicate mark at beat 3 (2/4 then 4/4)
# collapses to 120 bar starts and keeps the later 4/4 meter.
GREEN_DAY_BEATS = [round(171.125 * i / 327.0, 6) for i in range(328)]
GREEN_DAY_GRID = {
    "duration": 179.769,
    "bars": [
        {"beat": 3, "beats_per_bar": 2},
        {"beat": 3, "beats_per_bar": 4},
        {"beat": 7, "beats_per_bar": 2},
        {"beat": 159, "beats_per_bar": 4},
    ],
    "beats": GREEN_DAY_BEATS,
}

GREEN_DAY_TABLE_71 = (
    "Section\tBars\n"
    "Intro\t7\n"
    "Verse\t16\n"
    "Pre-Chorus\t4\n"
    "Chorus\t4\n"
    "Verse 2\t16\n"
    "Pre-Chorus 2\t4\n"
    "Chorus 2\t4\n"
    "Solo\t4\n"
    "Pre-Chorus 3\t4\n"
    "Outro-Chorus\t8\n"
)

# Recorded Green Day job 202218bbdeda: 324 beats ending at 170.505 s. Its
# detected grid doubled to 2/4 bars and 8th-note beats in the outro, giving
# 113 bar starts; the corrected grid keeps 4/4 until the beat density doubles
# at beat 245 and then uses 8-beat bars, giving the Sheet's 71 measures.
GREEN_DAY_324_BEATS = [round(170.505 * i / 323.0, 6) for i in range(324)]
GREEN_DAY_FIXED_GRID = {
    "duration": 179.769,
    "bars": [
        {"beat": 3, "beats_per_bar": 4},
        {"beat": 245, "beats_per_bar": 8},
    ],
    "beats": GREEN_DAY_324_BEATS,
}


def _col_letters(index):
    out = ""
    n = index + 1
    while n:
        n, rem = divmod(n - 1, 26)
        out = chr(65 + rem) + out
    return out


def _col_index(letters):
    out = 0
    for ch in letters:
        out = out * 26 + (ord(ch.upper()) - 64)
    return out - 1


def _a1_parts(a1_range):
    """Return (tab, start_row_1based, start_col_0based)."""
    if "!" in a1_range:
        tab, cells = a1_range.rsplit("!", 1)
        if tab.startswith("'") and tab.endswith("'"):
            tab = tab[1:-1].replace("''", "'")
    else:
        tab, cells = a1_range, "A1"
    start = cells.split(":", 1)[0]
    letters = "".join(ch for ch in start if ch.isalpha())
    digits = "".join(ch for ch in start if ch.isdigit())
    return tab, int(digits or 1), _col_index(letters or "A")


class _FakeGoogle:
    """Local token + Sheets API stub."""

    def __init__(self):
        self.tabs = {}
        self.formulas = {}
        self.requests = []
        self.token_calls = 0
        self.denied_tabs = set()
        self.access_token = "test-access-token-not-a-real-secret"
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def _send(self, code, payload):
                body = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _read_body(self):
                length = int(self.headers.get("Content-Length") or 0)
                return self.rfile.read(length) if length else b""

            def do_POST(self):
                raw = self._read_body()
                if self.path == "/token":
                    fake.token_calls += 1
                    form = urllib.parse.parse_qs(raw.decode("utf-8"))
                    fake.last_token_form = form
                    self._send(200, {"access_token": fake.access_token, "expires_in": 3600,
                                     "token_type": "Bearer"})
                    return
                if self.headers.get("Authorization") != "Bearer " + fake.access_token:
                    self._send(401, {"error": {"message": "Invalid Credentials"}})
                    return
                decoded = urllib.parse.unquote(self.path)
                if ":batchUpdate" in decoded:
                    payload = json.loads(raw.decode("utf-8"))
                    fake.requests.append(("batchUpdate", payload))
                    for req in payload.get("requests", []):
                        if "addSheet" in req:
                            title = req["addSheet"]["properties"]["title"]
                            fake.tabs.setdefault(title, [])
                    self._send(200, {"replies": []})
                    return
                if "/values/" in decoded and decoded.endswith(":append"):
                    rng = decoded.split("/values/", 1)[1][:-len(":append")]
                    tab, row, col = _a1_parts(rng)
                    values = json.loads(raw.decode("utf-8")).get("values", [])
                    fake.requests.append(("append", tab, values))
                    sheet = fake.tabs.setdefault(tab, [])
                    for newrow in values:
                        sheet.append(list(newrow))
                    self._send(200, {"updates": {"updatedRows": len(values)}})
                    return
                self._send(404, {"error": {"message": "not found"}})

            def do_GET(self):
                if self.headers.get("Authorization") != "Bearer " + fake.access_token:
                    self._send(401, {"error": {"message": "Invalid Credentials"}})
                    return
                parsed = urllib.parse.urlparse(self.path)
                path = urllib.parse.unquote(parsed.path)
                query = urllib.parse.parse_qs(parsed.query)
                if path.endswith("/values:batchGet"):
                    ranges = query.get("ranges", [])
                    render = query.get("valueRenderOption", ["FORMATTED_VALUE"])[0]
                    value_ranges = []
                    for rng in ranges:
                        try:
                            values = fake._values(rng, render)
                        except KeyError:
                            self._send(400, {"error": {"message": "Unable to parse range: " + rng}})
                            return
                        value_ranges.append({"range": rng, "values": values})
                    self._send(200, {"valueRanges": value_ranges})
                    return
                if "/values/" in path:
                    rng = path.split("/values/", 1)[1]
                    render = query.get("valueRenderOption", ["FORMATTED_VALUE"])[0]
                    tab, _row, _col = _a1_parts(rng)
                    if tab in fake.denied_tabs:
                        self._send(403, {"error": {"message": "The caller does not have permission"}})
                        return
                    try:
                        values = fake._values(rng, render)
                    except KeyError:
                        self._send(400, {"error": {"message": "Unable to parse range: " + rng}})
                        return
                    fake.requests.append(("values", tab, render))
                    self._send(200, {"range": rng, "majorDimension": "ROWS", "values": values})
                    return
                if path.startswith("/v4/spreadsheets/"):
                    fake.requests.append(("titles", path))
                    sheets = [{"properties": {"title": t}} for t in fake.tabs]
                    self._send(200, {"sheets": sheets})
                    return
                self._send(404, {"error": {"message": "not found"}})

            def do_PUT(self):
                raw = self._read_body()
                if self.headers.get("Authorization") != "Bearer " + fake.access_token:
                    self._send(401, {"error": {"message": "Invalid Credentials"}})
                    return
                path = urllib.parse.unquote(urllib.parse.urlparse(self.path).path)
                rng = path.split("/values/", 1)[1]
                tab, row, col = _a1_parts(rng)
                values = json.loads(raw.decode("utf-8")).get("values", [])
                fake.requests.append(("update", tab, row, col, values))
                sheet = fake.tabs.setdefault(tab, [])
                for r_off, vals in enumerate(values):
                    target_row = row - 1 + r_off
                    while len(sheet) <= target_row:
                        sheet.append([])
                    for c_off, val in enumerate(vals):
                        target_col = col + c_off
                        while len(sheet[target_row]) <= target_col:
                            sheet[target_row].append("")
                        sheet[target_row][target_col] = val
                self._send(200, {"updatedRows": len(values)})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base(self):
        return "http://127.0.0.1:%d" % self.server.server_port

    def _values(self, a1_range, render):
        tab, row, col = _a1_parts(a1_range)
        if tab not in self.tabs:
            raise KeyError(tab)
        sheet = self.tabs[tab]
        out = []
        for r_idx in range(row - 1, len(sheet)):
            src = sheet[r_idx]
            if not any(str(c).strip() for c in src):
                continue
            vals = []
            for c_idx in range(len(src)):
                if render == "FORMULA":
                    vals.append(self.formulas.get((tab, r_idx, c_idx), src[c_idx]))
                else:
                    vals.append(src[c_idx])
            out.append(vals)
        return out

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2.0)


class _StemDeckStub:
    def __init__(self, job_id="job-sheet-1", beats_doc=None, job=None, sections=None,
                 sections_source="manual"):
        self.job_id = job_id
        self.job = job or {
            "job_id": job_id,
            "status": "done",
            "bpm": 128.489,
            "duration": 215.354,
            "sections": sections if sections is not None else [],
            "sections_source": sections_source,
        }
        self.beats_doc = beats_doc or LENNY_FIXED_GRID
        self.patches = []
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def _json(self, code, payload):
                body = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/api/jobs/%s" % stub.job_id:
                    self._json(200, stub.job)
                elif self.path == "/api/jobs/%s/beats" % stub.job_id:
                    self._json(200, stub.beats_doc)
                else:
                    self._json(404, {"detail": "not found"})

            def do_PATCH(self):
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                payload = json.loads(raw.decode("utf-8")) if raw else {}
                if self.path == "/api/jobs/%s/sections" % stub.job_id:
                    stub.patches.append(payload)
                    stub.job["sections"] = payload.get("sections", [])
                    stub.job["sections_source"] = "manual"
                    self._json(200, {"sections": stub.job["sections"], "sections_source": "manual"})
                elif self.path == "/api/jobs/%s/beats" % stub.job_id:
                    stub.beats_doc = payload
                    self._json(200, payload)
                else:
                    self._json(404, {"detail": "not found"})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base(self):
        return "http://127.0.0.1:%d" % self.server.server_port

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2.0)


def _write_sheet_config(path, key_file, spreadsheet="sheet-id-123"):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"spreadsheet": spreadsheet, "cover_tab": "Cover", "key_file": key_file}, fh)
    return path


def _write_key_file(path):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({
            "type": "service_account",
            "client_email": TEST_SERVICE_EMAIL,
            "private_key": TEST_PRIVATE_KEY,
            "token_uri": "https://oauth2.googleapis.com/token",
        }, fh)
    return path


class ParserTests(unittest.TestCase):
    def test_shared_sheet_rows_skip_player_only_and_total_rows_and_select_by_header(self):
        rows = [
            ["Section", "Bars", "Lead", "Rhythm", "Bass", "Vocals", "Notes"],
            ["Intro", "16", "4@0-2", "", "", "", "count in"],
            ["", "", "", "1@0", "", "warm up", "player only"],
            ["Verse", "16", "8@0-2", "", "", "", ""],
            ["Total", "114", "", "", "", "", "sum"],
        ]
        parsed = gp._parse_section_rows(rows, require_header=True)
        self.assertEqual(parsed, [("Intro", 16), ("Verse", 16)])

    def test_header_columns_are_selected_by_name_not_position(self):
        rows = [
            ["Notes", "Section", "Lead", "Bars"],
            ["note", "Intro", "4@0-2", "16"],
            ["note", "Verse", "8@0-2", "16"],
        ]
        self.assertEqual(gp._parse_section_rows(rows, require_header=True),
                         [("Intro", 16), ("Verse", 16)])

    def test_lenny_114_bar_table_parses_into_ten_sections(self):
        parsed = gp._parse_section_table(LENNY_TABLE_114)
        self.assertEqual(len(parsed), 10)
        self.assertEqual(sum(count for _name, count in parsed), 114)
        self.assertEqual(parsed[0], ("Intro", 16))
        self.assertEqual(parsed[-1], ("Outro-Chorus", 12))

    def test_duplicate_section_names_are_rejected_with_both_row_numbers(self):
        text = "Section,Bars\nIntro,16\nVerse,16\nverse,16\n"
        with self.assertRaises(gp.PipelineError) as ctx:
            gp._parse_section_table(text)
        msg = str(ctx.exception)
        self.assertIn("duplicate", msg.lower())
        self.assertIn("3", msg)
        self.assertIn("4", msg)

    def test_non_integer_bars_are_rejected(self):
        with self.assertRaises(gp.PipelineError) as ctx:
            gp._parse_section_table("Section,Bars\nSolo,17\u21922\n")
        self.assertIn("17", str(ctx.exception))

    def test_empty_table_is_rejected(self):
        with self.assertRaises(gp.PipelineError):
            gp._parse_section_table("   \n")

    def test_headerless_local_two_column_fallback_still_works(self):
        self.assertEqual(gp._parse_section_table("Intro,16\nVerse,16\n"),
                         [("Intro", 16), ("Verse", 16)])

    def test_sheet_reads_require_a_header_row(self):
        with self.assertRaises(gp.PipelineError) as ctx:
            gp._parse_section_rows([["Intro", "16"], ["Verse", "16"]], require_header=True)
        self.assertIn("header", str(ctx.exception).lower())


class BarGridTests(unittest.TestCase):
    def test_green_day_duplicate_bar_mark_collapses_to_120_starts_keeping_later_meter(self):
        grid = gp._bar_grid(GREEN_DAY_GRID, 179.769)
        self.assertEqual(grid["grid_bars"], 120)
        self.assertEqual(grid["regions"][0], {"beat": 3, "beats_per_bar": 4})
        self.assertEqual(grid["collapsed_marks"], 1)

    def test_one_mark_lenny_grid_gives_114_bar_starts(self):
        grid = gp._bar_grid(LENNY_FIXED_GRID, 215.354)
        self.assertEqual(grid["grid_bars"], 114)
        self.assertEqual(grid["full_bars"], 113)
        self.assertEqual(grid["partial_beats"], 3)
        self.assertEqual(grid["pickup_beats"], 5)

    def test_recorded_lenny_grid_keeps_125_starts(self):
        grid = gp._bar_grid(LENNY_RECORDED_GRID, 215.354)
        self.assertEqual(grid["grid_bars"], 125)

    def test_green_day_fixed_grid_gives_71_bar_starts(self):
        grid = gp._bar_grid(GREEN_DAY_FIXED_GRID, 179.769)
        self.assertEqual(grid["grid_bars"], 71)
        self.assertEqual(grid["full_bars"], 70)
        self.assertEqual(grid["partial_beats"], 7)
        self.assertEqual(grid["partial_meter"], 8)
        self.assertEqual(grid["pickup_beats"], 3)


class SectionDryRunTests(unittest.TestCase):
    def _run(self, beats_doc, dry=True, song=LENNY_SONG, table=LENNY_TABLE_114):
        self.tmp = tempfile.TemporaryDirectory(prefix="sections-dry-")
        self.addCleanup(self.tmp.cleanup)
        song_dir = os.path.join(self.tmp.name, "Songs", song)
        os.makedirs(song_dir)
        with open(os.path.join(song_dir, "sections.txt"), "w", encoding="utf-8") as fh:
            fh.write(table)
        with open(os.path.join(song_dir, "practice.json"), "w", encoding="utf-8") as fh:
            json.dump({"job_id": "job-sheet-1"}, fh)
        stub = _StemDeckStub(beats_doc=beats_doc)
        self.addCleanup(stub.close)
        args = argparse.Namespace(
            song=song, songs_dir=os.path.join(self.tmp.name, "Songs"),
            table="sections.txt", job=None, stemdeck=stub.base, dry_run=dry,
            from_sheet=False, from_stemdeck=False,
        )
        return args, stub, song_dir

    def test_fixed_grid_maps_lenny_table_to_bar_start_boundaries_without_patch(self):
        args, stub, _song_dir = self._run(LENNY_FIXED_GRID)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            gp.cmd_sections(args)
        self.assertEqual(stub.patches, [])
        text = out.getvalue()
        self.assertIn("10 sections, 114 measures", text)
        # First boundary after 16 measures is the start of bar 17 (bar index 16).
        expected = LENNY_BEATS[5 + 16 * 4]
        self.assertIn("bar 17 at %.3f s" % round(expected, 3), text)

    def test_recorded_125_grid_does_not_reconcile_and_sends_no_patch(self):
        args, stub, _song_dir = self._run(LENNY_RECORDED_GRID)
        with self.assertRaises(gp.PipelineError) as ctx:
            gp.cmd_sections(args)
        self.assertIn("does not reconcile", str(ctx.exception))
        self.assertIn("No PATCH sent", str(ctx.exception))
        self.assertEqual(stub.patches, [])

    def test_green_day_fixed_grid_maps_71_measure_table_without_patch(self):
        args, stub, _song_dir = self._run(
            GREEN_DAY_FIXED_GRID, song=GREEN_DAY_SONG, table=GREEN_DAY_TABLE_71)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            gp.cmd_sections(args)
        self.assertEqual(stub.patches, [])
        text = out.getvalue()
        self.assertIn("10 sections, 71 measures", text)
        self.assertIn("matched: table counts the final partial bar as bar 71", text)
        expected_bar_8 = GREEN_DAY_324_BEATS[3 + 7 * 4]
        self.assertIn("after 7 measures -> bar 8 at %.3f s" % round(expected_bar_8, 3), text)
        expected_bar_48 = GREEN_DAY_324_BEATS[3 + 47 * 4]
        self.assertIn("after 47 measures -> bar 48 at %.3f s" % round(expected_bar_48, 3), text)


class SheetsClientTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="sheets-client-")
        self.addCleanup(self.tmp.cleanup)
        self.key_file = _write_key_file(os.path.join(self.tmp.name, "key.json"))
        self.google = _FakeGoogle()
        self.addCleanup(self.google.close)
        self.client = gp.SheetsClient(
            {"spreadsheet_id": "sheet-id-123", "key_file": self.key_file},
            token_uri=self.google.base + "/token",
            api_base=self.google.base + "/v4",
        )

    def test_jwt_signature_verifies_with_openssl(self):
        openssl = None
        try:
            subprocess.run(["openssl", "version"], capture_output=True, check=True)
            openssl = "openssl"
        except (OSError, subprocess.CalledProcessError):
            pass
        if not openssl:
            self.skipTest("openssl is not installed")
        msg = b"header.payload"
        sig = gp._rsa_sign_sha256(TEST_PRIVATE_KEY, msg)
        key_path = os.path.join(self.tmp.name, "scratch.pem")
        pub_path = os.path.join(self.tmp.name, "scratch.pub")
        msg_path = os.path.join(self.tmp.name, "msg.bin")
        sig_path = os.path.join(self.tmp.name, "sig.bin")
        with open(key_path, "w", encoding="utf-8") as fh:
            fh.write(TEST_PRIVATE_KEY)
        with open(msg_path, "wb") as fh:
            fh.write(msg)
        with open(sig_path, "wb") as fh:
            fh.write(sig)
        proc = subprocess.run([openssl, "pkey", "-in", key_path, "-pubout", "-out", pub_path],
                              capture_output=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = subprocess.run([openssl, "dgst", "-sha256", "-verify", pub_path,
                               "-signature", sig_path, msg_path], capture_output=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_token_exchange_reads_values_and_batch_get(self):
        self.google.tabs["Cover"] = [["Artist", "Song"], ["Test Artist", "Test Song"]]
        self.assertEqual(self.client.tab_titles(), ["Cover"])
        values = self.client.get_values("Cover!A1:B2")
        self.assertEqual(values, [["Artist", "Song"], ["Test Artist", "Test Song"]])
        batch = self.client.batch_get(["Cover!A1:B2"])
        self.assertEqual(batch["Cover!A1:B2"], values)
        self.assertEqual(self.google.token_calls, 1)
        # Second call reuses the cached token.
        self.client.get_values("Cover!A1:B2")
        self.assertEqual(self.google.token_calls, 1)
        self.assertEqual(self.google.last_token_form["grant_type"],
                         ["urn:ietf:params:oauth:grant-type:jwt-bearer"])
        assertion = self.google.last_token_form["assertion"][0]
        header_b64, claims_b64, _sig = assertion.split(".")
        claims = json.loads(base64.urlsafe_b64decode(claims_b64 + "=" * (-len(claims_b64) % 4)))
        self.assertEqual(claims["iss"], TEST_SERVICE_EMAIL)
        self.assertEqual(claims["aud"], self.google.base + "/token")
        self.assertIn("spreadsheets", claims["scope"])

    def test_missing_tab_and_403_name_context_and_never_print_key_or_token(self):
        self.google.tabs["Cover"] = [["Artist", "Song"], ["Test Artist", "Test Song"]]
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            with self.assertRaises(gp.PipelineError) as ctx:
                gp._read_map_tab_rows(self.client, "No Such Tab")
        self.assertIn("No Such Tab", str(ctx.exception))
        self.google.denied_tabs.add("Cover")
        with self.assertRaises(gp.PipelineError) as ctx2:
            self.client.get_values("Cover!A1:B2")
        msg = str(ctx2.exception)
        self.assertIn("denied", msg.lower())
        self.assertNotIn("BEGIN PRIVATE KEY", msg)
        self.assertNotIn(self.google.access_token, msg)
        self.assertNotIn(self.google.access_token, out.getvalue())
        self.assertNotIn("BEGIN PRIVATE KEY", out.getvalue())


class CoverResolutionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="sheets-cover-")
        self.addCleanup(self.tmp.cleanup)
        self.key_file = _write_key_file(os.path.join(self.tmp.name, "key.json"))
        self.google = _FakeGoogle()
        self.addCleanup(self.google.close)
        self.client = gp.SheetsClient(
            {"spreadsheet_id": "sheet-id-123", "key_file": self.key_file},
            token_uri=self.google.base + "/token",
            api_base=self.google.base + "/v4",
        )
        self.google.tabs["Cover"] = [
            ["Artist", "Song", "Documented bpm", "Method app link", "Source link",
             "Song map tab", "StemDeck job", "Notes"],
            ["Lenny Kravitz", "Are You Gonna Go My Way", "129", "https://method.example/lenny",
             "Watch on YouTube", LENNY_SONG, "", "band chart"],
        ]
        self.google.formulas[("Cover", 1, 4)] = (
            '=HYPERLINK("https://www.youtube.com/watch?v=lenny12345","Watch on YouTube")')
        self.google.tabs[LENNY_SONG] = [list(row) for row in [
            ("Section", "Bars", "Lead"),
            ("Intro", "16", "4@0-2"),
            ("Verse", "16", "8@0-2"),
        ]]

    def test_cover_resolution_reads_hyperlink_source_url_and_map_tab(self):
        rows = gp._cover_rows(self.client, "Cover")
        self.assertEqual(len(rows), 1)
        row = gp._resolve_cover_row(rows, LENNY_SONG)
        self.assertEqual(row["source_link"], "https://www.youtube.com/watch?v=lenny12345")
        self.assertEqual(row["documented_bpm"], "129")
        self.assertEqual(row["song_map_tab"], LENNY_SONG)
        parsed = gp._read_map_tab_rows(self.client, row["song_map_tab"], self.client.tab_titles())
        self.assertEqual(parsed, [("Intro", 16), ("Verse", 16)])

    def test_missing_and_duplicate_cover_rows_are_rejected_with_candidates(self):
        self.google.tabs["Cover"].append(
            ["Lenny Kravitz", "Are You Gonna Go My Way", "129", "", "", "", "", ""])
        rows = gp._cover_rows(self.client, "Cover")
        with self.assertRaises(gp.PipelineError) as dup:
            gp._resolve_cover_row(rows, LENNY_SONG)
        self.assertIn("2", str(dup.exception))
        with self.assertRaises(gp.PipelineError) as missing:
            gp._resolve_cover_row(rows, "Nobody - Nothing")
        self.assertIn("No cover row", str(missing.exception))


def _readback_sections():
    # Edges deliberately offset a little from bar starts; snapping fixes them.
    b = LENNY_BEATS
    return [
        {"id": "a", "name": "Intro", "start": 0.0, "end": round(b[5 + 16 * 4] + 0.21, 3),
         "color": "#3b82f6", "kind": "intro", "locked": True},
        {"id": "b", "name": "Verse", "start": round(b[5 + 16 * 4] + 0.21, 3),
         "end": round(b[5 + 32 * 4] - 0.17, 3), "color": "#3b82f6", "kind": "verse", "locked": True},
        {"id": "c", "name": "Outro", "start": round(b[5 + 32 * 4] - 0.17, 3),
         "end": 215.0, "color": "#64748b", "kind": "outro", "locked": True},
    ]


class StemDeckReadbackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="sections-readback-")
        self.addCleanup(self.tmp.cleanup)
        self.songs_dir = os.path.join(self.tmp.name, "Songs")
        self.song_dir = os.path.join(self.songs_dir, LENNY_SONG)
        os.makedirs(self.song_dir)
        with open(os.path.join(self.song_dir, "practice.json"), "w", encoding="utf-8") as fh:
            json.dump({"job_id": "job-sheet-1", "source_url": "https://www.youtube.com/watch?v=lenny12345"}, fh)
        self.stub = _StemDeckStub(beats_doc=LENNY_FIXED_GRID, sections=_readback_sections())
        self.addCleanup(self.stub.close)

    def _args(self, **extra):
        base = dict(
            song=LENNY_SONG, songs_dir=self.songs_dir, table="sections.txt", job=None,
            stemdeck=self.stub.base, dry_run=False, from_sheet=False, from_stemdeck=True,
            exact=False, allow_auto=False, to_sheet=False, sheet=None, sheet_key=None,
            sheet_config=None,
        )
        base.update(extra)
        return argparse.Namespace(**base)

    def test_snap_readback_writes_sections_json_prints_rows_and_sends_no_patch(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            gp.cmd_sections(self._args())
        self.assertEqual(self.stub.patches, [])
        with open(os.path.join(self.song_dir, "sections.json"), encoding="utf-8") as fh:
            doc = json.load(fh)
        self.assertEqual(doc["source"], "stemdeck")
        self.assertEqual(doc["job_id"], "job-sheet-1")
        b = LENNY_BEATS
        self.assertEqual(doc["sections"][0]["start"], 0.0)
        self.assertEqual(doc["sections"][1]["start"], round(b[5 + 16 * 4], 3))
        self.assertEqual(doc["sections"][2]["start"], round(b[5 + 32 * 4], 3))
        self.assertEqual(doc["sections"][-1]["end"], 215.354)
        text = out.getvalue()
        self.assertIn("Section\tBars", text)
        # 16 bars, 16 bars, and the rest of the 114-bar grid.
        self.assertIn("Intro\t16", text)
        self.assertIn("Verse\t16", text)
        self.assertIn("Outro\t82", text)
        self.assertIn("shift", text.lower())
        self.assertIn("Cover", text)
        self.assertIn("https://www.youtube.com/watch?v=lenny12345", text)

    def test_exact_readback_keeps_stemdeck_seconds(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            gp.cmd_sections(self._args(exact=True))
        with open(os.path.join(self.song_dir, "sections.json"), encoding="utf-8") as fh:
            doc = json.load(fh)
        self.assertEqual(doc["sections"][1]["start"], _readback_sections()[1]["start"])
        self.assertEqual(self.stub.patches, [])

    def test_duplicate_names_are_refused(self):
        sections = _readback_sections()
        sections[1]["name"] = "Intro"
        self.stub.job["sections"] = sections
        with self.assertRaises(gp.PipelineError) as ctx:
            gp.cmd_sections(self._args())
        self.assertIn("duplicate", str(ctx.exception).lower())

    def test_automatic_source_is_refused_unless_allow_auto(self):
        self.stub.job["sections_source"] = "automatic"
        with self.assertRaises(gp.PipelineError) as ctx:
            gp.cmd_sections(self._args())
        self.assertIn("automatic", str(ctx.exception).lower())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            gp.cmd_sections(self._args(allow_auto=True))
        self.assertTrue(os.path.isfile(os.path.join(self.song_dir, "sections.json")))


class SheetWriteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="sections-write-")
        self.addCleanup(self.tmp.cleanup)
        self.key_file = _write_key_file(os.path.join(self.tmp.name, "key.json"))
        self.config_file = _write_sheet_config(os.path.join(self.tmp.name, "sheet.json"), self.key_file)
        self.google = _FakeGoogle()
        self.addCleanup(self.google.close)
        self.songs_dir = os.path.join(self.tmp.name, "Songs")
        self.song_dir = os.path.join(self.songs_dir, LENNY_SONG)
        os.makedirs(self.song_dir)
        with open(os.path.join(self.song_dir, "practice.json"), "w", encoding="utf-8") as fh:
            json.dump({"job_id": "job-sheet-1", "source_url": "https://www.youtube.com/watch?v=lenny12345"}, fh)
        self.stub = _StemDeckStub(beats_doc=LENNY_FIXED_GRID, sections=_readback_sections())
        self.addCleanup(self.stub.close)
        self.args = argparse.Namespace(
            song=LENNY_SONG, songs_dir=self.songs_dir, table="sections.txt", job=None,
            stemdeck=self.stub.base, dry_run=False, from_sheet=False, from_stemdeck=True,
            exact=False, allow_auto=False, to_sheet=True, sheet=None, sheet_key=None,
            sheet_config=self.config_file,
        )

    def _point_client_at_stub(self):
        original = gp.SheetsClient

        def factory(config, **kwargs):
            kwargs.setdefault("token_uri", self.google.base + "/token")
            kwargs.setdefault("api_base", self.google.base + "/v4")
            return original(config, **kwargs)

        gp.SheetsClient = factory
        self.addCleanup(setattr, gp, "SheetsClient", original)

    def test_write_mode_refuses_nonblank_section_bars_and_sends_no_writes(self):
        self.google.tabs["Cover"] = [["Artist", "Song"], ["Lenny Kravitz", "Are You Gonna Go My Way"]]
        self.google.tabs[LENNY_SONG] = [["Section", "Bars"], ["Old", "114"]]
        self._point_client_at_stub()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            with self.assertRaises(gp.PipelineError) as ctx:
                gp.cmd_sections(self.args)
        self.assertIn("already has Section/Bars", str(ctx.exception))
        writes = [r for r in self.google.requests if r[0] in ("append", "update", "batchUpdate")]
        self.assertEqual(writes, [])
        self.assertIn("Section\tBars", out.getvalue())

    def test_write_mode_fills_blank_map_and_cover_cells_without_overwriting_notes(self):
        self.google.tabs["Cover"] = [
            ["Artist", "Song", "Documented bpm", "Method app link", "Source link",
             "Song map tab", "StemDeck job", "Notes"],
            ["Lenny Kravitz", "Are You Gonna Go My Way", "129", "", "", "", "", "keep these notes"],
        ]
        self.google.tabs[LENNY_SONG] = [["Section", "Bars", "Lead"], [], []]
        self._point_client_at_stub()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            gp.cmd_sections(self.args)
        # Map rows written without touching the Lead column.
        sheet = self.google.tabs[LENNY_SONG]
        self.assertEqual(sheet[0], ["Section", "Bars", "Lead"])
        self.assertEqual(sheet[1][:2], ["Intro", "16"])
        self.assertEqual(sheet[-1][:2], ["Outro", "82"])
        # Cover Notes stayed intact; only the blank map-tab cell was filled.
        cover = self.google.tabs["Cover"][1]
        self.assertEqual(cover[7], "keep these notes")
        self.assertEqual(cover[5], LENNY_SONG)
        self.assertEqual(cover[2], "129")


LENNY_NAM_FILE = "Lenny Kravitz - Are You Gonna Go My Way (Tone3000 72212 598076).nam"
LENNY_BACKING_FILE = "Lenny Kravitz - Are You Gonna Go My Way - backing (no guitar).flac"
LENNY_SHEET_ROW = ["Lenny Kravitz", "Are You Gonna Go My Way", "129", "", "", LENNY_SONG, "", ""]


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="sections-sync-")
        self.addCleanup(self.tmp.cleanup)
        self.key_file = _write_key_file(os.path.join(self.tmp.name, "key.json"))
        self.config_file = _write_sheet_config(os.path.join(self.tmp.name, "sheet.json"), self.key_file)
        self.google = _FakeGoogle()
        self.addCleanup(self.google.close)
        self.songs_dir = os.path.join(self.tmp.name, "Songs")
        self.stub = _StemDeckStub(beats_doc=LENNY_FIXED_GRID, sections=[])
        self.addCleanup(self.stub.close)
        original = gp.SheetsClient

        def factory(config, **kwargs):
            kwargs.setdefault("token_uri", self.google.base + "/token")
            kwargs.setdefault("api_base", self.google.base + "/v4")
            return original(config, **kwargs)

        gp.SheetsClient = factory
        self.addCleanup(setattr, gp, "SheetsClient", original)

    def _sync_args(self, dry_run=False):
        return argparse.Namespace(
            songs_dir=self.songs_dir, stemdeck=self.stub.base, dry_run=dry_run,
            sheet=None, sheet_key=None, sheet_config=self.config_file,
            pistomp="http://127.0.0.1:1", backups_dir=os.path.join(self.tmp.name, "backups"),
            poll=0.01, timeout=60,
        )

    def _lenny_map_rows(self):
        return [list(row) for row in [
            ("Section", "Bars"), ("Intro", "16"), ("Verse", "16"), ("Chorus", "6"),
            ("Interlude", "8"), ("Verse 2", "16"), ("Chorus 2", "7"),
            ("Breakdown", "8"), ("Solo", "17"), ("Interlude 2", "8"), ("Outro-Chorus", "12"),
        ]]

    def _lenny_sections_doc(self, rows=None):
        rows = rows or self._lenny_map_rows()
        parsed = gp._parse_section_rows(rows, require_header=True)
        grid = gp._bar_grid(LENNY_FIXED_GRID, 215.354)
        starts = [0.0]
        cum = 0
        for _name, count in parsed[:-1]:
            cum += count
            starts.append(round(float(grid["beats"][grid["bar_starts"][cum]]), 3))
        ends = starts[1:] + [round(grid["duration"], 3)]
        return {"sections": [
            {"name": name, "start": starts[i], "end": ends[i]}
            for i, (name, _count) in enumerate(parsed)]}

    def _set_lenny_sheet(self):
        self.google.tabs["Cover"] = [
            ["Artist", "Song", "Documented bpm", "Method app link", "Source link",
             "Song map tab", "StemDeck job", "Notes"],
            list(LENNY_SHEET_ROW),
        ]
        self.google.tabs[LENNY_SONG] = self._lenny_map_rows()

    def _lenny_backing_entry(self, job_id="job-sheet-1"):
        return {
            "path": "backing/" + LENNY_BACKING_FILE, "file": LENNY_BACKING_FILE,
            "format": "flac", "bytes": 13,
            "sha256": hashlib.sha256(b"FLAC fixture\n").hexdigest(),
            "stems": ["drums", "bass", "piano", "other", "vocals"],
            "omitted": ["guitar"], "job_id": job_id,
        }

    def _lenny_deploy_state(self):
        return {
            "board": gp.BOARD_TITLE,
            "snapshot_name": "AYGGMW",
            "backing_file": LENNY_BACKING_FILE,
            "backing_key": "flac|guitar",
            "nam_file": LENNY_NAM_FILE,
            "verification": {"snapshot_names": ["AYGGMW"]},
        }

    def _lenny_rehearsal_state(self, sections_doc, job_id="job-sheet-1"):
        section_names = [section["name"] for section in sections_doc["sections"]]
        sets = {"whole": {"snapshot_name": "Whole - Rehearsal - AYGGMW", "song": LENNY_SONG}}
        for name in section_names:
            sets["section:" + name] = {
                "snapshot_name": "%s - Rehearsal - AYGGMW" % name,
                "song": LENNY_SONG,
            }
        return {
            "song": LENNY_SONG,
            "job_id": job_id,
            "explicit_sections": section_names,
            "sets": sets,
            "song_tag": 1,
            "deploy": {
                "board": gp.REHEARSAL_BOARD_TITLE,
                "nam_target": gp.USER_FILES + "/" + gp.NAM_FOLDER + "/" + LENNY_NAM_FILE,
                "verification": {"snapshot_names": [entry["snapshot_name"] for entry in sets.values()]},
            },
        }

    def _write_lenny_song(self, *, backing=True, deploy=True, rehearsal=True,
                          sections=True, sheet_sync=False, job_id="job-sheet-1"):
        song_dir = os.path.join(self.songs_dir, LENNY_SONG)
        os.makedirs(os.path.join(song_dir, "tone"), exist_ok=True)
        os.makedirs(os.path.join(song_dir, "backing"), exist_ok=True)
        with open(os.path.join(song_dir, "pistomp.txt"), "w", encoding="utf-8") as fh:
            fh.write("board=Are You Gonna Go My Way\n"
                     "bundle=/home/pistomp/data/.pedalboards/Are_You_Gonna_Go.pedalboard\n"
                     "model_a2_after_update=%s\n" % LENNY_NAM_FILE)
        with open(os.path.join(song_dir, "tone", LENNY_NAM_FILE), "wb") as fh:
            fh.write(b"NAM fixture\n")
        sections_doc = self._lenny_sections_doc() if sections else None
        if sections:
            with open(os.path.join(song_dir, "sections.json"), "w", encoding="utf-8") as fh:
                json.dump(sections_doc, fh)
        state = {"job_id": job_id}
        if backing:
            with open(os.path.join(song_dir, "backing", LENNY_BACKING_FILE), "wb") as fh:
                fh.write(b"FLAC fixture\n")
            state["backing"] = {"flac|guitar": self._lenny_backing_entry(job_id)}
            state["backing_last"] = {
                "key": "flac|guitar", "path": "backing/" + LENNY_BACKING_FILE,
                "format": "flac", "omit": ["guitar"],
            }
        if deploy:
            state["deploy"] = self._lenny_deploy_state()
        if rehearsal:
            state["rehearsal"] = self._lenny_rehearsal_state(
                sections_doc or self._lenny_sections_doc(), job_id)
        if sheet_sync:
            cover_row = {
                "artist": "Lenny Kravitz", "song": "Are You Gonna Go My Way",
                "documented_bpm": "129", "method_app_link": "", "source_link": "",
                "song_map_tab": LENNY_SONG, "stemdeck_job": "", "notes": "",
            }
            state["sheet_sync"] = {
                "cover_sha256": gp._cover_sha256(cover_row),
                "map_sha256": gp._section_rows_sha256(
                    gp._parse_section_rows(self._lenny_map_rows(), require_header=True)),
                "sheet_tab": LENNY_SONG,
                "updated_utc": "2026-12-25T22:56:07Z",
            }
        with open(os.path.join(song_dir, "practice.json"), "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=2)
        return song_dir, state

    def _record_lenny_stage(self, song_title, stage):
        song_dir = os.path.join(self.songs_dir, song_title)
        state_path = os.path.join(song_dir, "practice.json")
        with open(state_path, encoding="utf-8") as fh:
            state = json.load(fh)
        job_id = state.get("job_id") or "job-sheet-1"
        if stage == "backing":
            os.makedirs(os.path.join(song_dir, "backing"), exist_ok=True)
            with open(os.path.join(song_dir, "backing", LENNY_BACKING_FILE), "wb") as fh:
                fh.write(b"FLAC fixture\n")
            state["backing"] = {"flac|guitar": self._lenny_backing_entry(job_id)}
            state["backing_last"] = {
                "key": "flac|guitar", "path": "backing/" + LENNY_BACKING_FILE,
                "format": "flac", "omit": ["guitar"],
            }
        elif stage == "deploy":
            state["deploy"] = self._lenny_deploy_state()
        elif stage == "rehearsal":
            with open(os.path.join(song_dir, "sections.json"), encoding="utf-8") as fh:
                sections_doc = json.load(fh)
            state["rehearsal"] = self._lenny_rehearsal_state(sections_doc, job_id)
        with open(state_path, "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=2)

    def _stub_stage_runners(self, calls, record=True):
        originals = {name: getattr(gp, name)
                     for name in ("cmd_backing", "cmd_deploy", "cmd_rehearsal")}

        def make(stage):
            def runner(args):
                calls.append((stage, args))
                if record:
                    self._record_lenny_stage(args.song, stage)
            return runner

        for name, stage in (("cmd_backing", "backing"), ("cmd_deploy", "deploy"),
                            ("cmd_rehearsal", "rehearsal")):
            setattr(gp, name, make(stage))
        for name, original in originals.items():
            self.addCleanup(setattr, gp, name, original)

    def test_no_argument_sync_imports_new_song_then_skips_it(self):
        self.google.tabs["Cover"] = [
            ["Artist", "Song", "Documented bpm", "Method app link", "Source link",
             "Song map tab", "StemDeck job", "Notes"],
            ["New Artist", "New Song", "120", "", "https://www.youtube.com/watch?v=new12345678",
             "", "", ""],
        ]
        calls = []
        original_youtube = gp.cmd_youtube

        def fake_youtube(args):
            calls.append(args)
            song_dir = os.path.join(self.songs_dir, "New Artist - New Song")
            os.makedirs(os.path.join(song_dir, "tone"), exist_ok=True)
            os.makedirs(os.path.join(song_dir, "backing"), exist_ok=True)
            with open(os.path.join(song_dir, "pistomp.txt"), "w", encoding="utf-8") as fh:
                fh.write("board=New Song\n"
                         "bundle=/home/pistomp/data/.pedalboards/New_Song.pedalboard\n"
                         "model_a2_after_update=New Artist - New Song.nam\n")
            with open(os.path.join(song_dir, "tone", "New Artist - New Song.nam"), "wb") as fh:
                fh.write(b"NAM fixture\n")
            backing_file = "New Artist - New Song - backing (no guitar).flac"
            with open(os.path.join(song_dir, "backing", backing_file), "wb") as fh:
                fh.write(b"FLAC fixture\n")
            state = {
                "job_id": "job-new-1",
                "backing": {"flac|guitar": {
                    "path": "backing/" + backing_file, "file": backing_file,
                    "format": "flac", "bytes": 13,
                    "sha256": hashlib.sha256(b"FLAC fixture\n").hexdigest(),
                    "stems": ["drums", "bass", "piano", "other", "vocals"],
                    "omitted": ["guitar"], "job_id": "job-new-1",
                }},
                "backing_last": {
                    "key": "flac|guitar", "path": "backing/" + backing_file,
                    "format": "flac", "omit": ["guitar"],
                },
                "deploy": {
                    "board": gp.BOARD_TITLE, "snapshot_name": "NS",
                    "backing_file": backing_file, "backing_key": "flac|guitar",
                    "nam_file": "New Artist - New Song.nam",
                    "verification": {"snapshot_names": ["NS"]},
                },
            }
            with open(os.path.join(song_dir, "practice.json"), "w", encoding="utf-8") as fh:
                json.dump(state, fh)

        gp.cmd_youtube = fake_youtube
        self.addCleanup(setattr, gp, "cmd_youtube", original_youtube)
        args = self._sync_args()
        with contextlib.redirect_stdout(io.StringIO()):
            gp.cmd_sync(args)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].song, "New Artist - New Song")
        self.assertEqual(calls[0].url, "https://www.youtube.com/watch?v=new12345678")
        self.assertTrue(calls[0].from_sheet)
        with contextlib.redirect_stdout(io.StringIO()):
            gp.cmd_sync(args)
        self.assertEqual(len(calls), 1)

    def test_no_argument_sync_rereads_changed_map_and_skips_unchanged(self):
        self._set_lenny_sheet()
        self._write_lenny_song(sheet_sync=False)
        originals = {name: getattr(gp, name) for name in ("cmd_backing", "cmd_deploy", "cmd_rehearsal")}
        forbidden = []
        rehearsal_calls = []

        def reject(stage):
            def runner(args):
                forbidden.append((stage, args))
                raise AssertionError("%s should not run for an unchanged deployment" % stage)
            return runner

        gp.cmd_backing = reject("backing")
        gp.cmd_deploy = reject("deploy")
        gp.cmd_rehearsal = lambda args: rehearsal_calls.append(args)
        for name, original in originals.items():
            self.addCleanup(setattr, gp, name, original)
        args = self._sync_args()
        with contextlib.redirect_stdout(io.StringIO()):
            gp.cmd_sync(args)
        self.assertEqual(len(self.stub.patches), 1)
        self.assertEqual(forbidden, [])
        self.assertEqual(rehearsal_calls, [])
        with contextlib.redirect_stdout(io.StringIO()):
            gp.cmd_sync(args)
        self.assertEqual(len(self.stub.patches), 1)
        self.assertEqual(rehearsal_calls, [])
        # Rename the last section in the Sheet; the map hash changes and only
        # the rehearsal sets, which depend on section names, are redeployed.
        self.google.tabs[LENNY_SONG][-1][0] = "Outro"
        with contextlib.redirect_stdout(io.StringIO()):
            gp.cmd_sync(args)
        self.assertEqual(len(self.stub.patches), 2)
        self.assertEqual(self.stub.patches[-1]["sections"][-1]["name"], "Outro")
        self.assertEqual(len(rehearsal_calls), 1)
        self.assertEqual(rehearsal_calls[0].song, LENNY_SONG)
        self.assertEqual(forbidden, [])
        # Shift the Intro/Verse boundary without renaming sections; the
        # rehearsal stem loop points change and need a redeploy too.
        self.google.tabs[LENNY_SONG][1][1] = "14"
        self.google.tabs[LENNY_SONG][2][1] = "18"
        with contextlib.redirect_stdout(io.StringIO()):
            gp.cmd_sync(args)
        self.assertEqual(len(self.stub.patches), 3)
        self.assertEqual(len(rehearsal_calls), 2)
        self.assertEqual(forbidden, [])

    def test_sync_runs_missing_stages_for_sheet_synced_song_and_then_skips(self):
        self._set_lenny_sheet()
        song_dir, _state = self._write_lenny_song(
            backing=False, deploy=False, rehearsal=False, sheet_sync=True)
        calls = []
        self._stub_stage_runners(calls)
        args = self._sync_args()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            gp.cmd_sync(args)
        self.assertEqual([stage for stage, _args in calls], ["backing", "deploy", "rehearsal"])
        for _stage, stage_args in calls:
            self.assertEqual(stage_args.song, LENNY_SONG)
            self.assertEqual(stage_args.songs_dir, self.songs_dir)
            self.assertEqual(stage_args.stemdeck, self.stub.base)
            self.assertEqual(stage_args.pistomp, "http://127.0.0.1:1")
            self.assertEqual(stage_args.backups_dir, os.path.join(self.tmp.name, "backups"))
            self.assertFalse(stage_args.dry_run)
        text = out.getvalue()
        self.assertIn("sync: deploying %s" % LENNY_SONG, text)
        self.assertIn("sync: running backing for %s" % LENNY_SONG, text)
        self.assertIn("sync: running deploy for %s" % LENNY_SONG, text)
        self.assertIn("sync: running rehearsal for %s" % LENNY_SONG, text)
        self.assertIn(
            "Sync summary: 0 imported, 0 sections updated, 1 deployed, 0 up to date, 0 failed",
            text)
        with open(os.path.join(song_dir, "practice.json"), encoding="utf-8") as fh:
            state = json.load(fh)
        self.assertEqual(gp._sync_song_stage_gaps(song_dir, LENNY_SONG, state), {})
        out2 = io.StringIO()
        with contextlib.redirect_stdout(out2):
            gp.cmd_sync(args)
        self.assertEqual(len(calls), 3)
        self.assertIn("sync: up to date: %s" % LENNY_SONG, out2.getvalue())
        self.assertIn("0 deployed, 1 up to date", out2.getvalue())

    def test_sync_dry_run_reports_missing_deploy_without_running_stages(self):
        self._set_lenny_sheet()
        song_dir, _state = self._write_lenny_song(
            backing=False, deploy=False, rehearsal=False, sheet_sync=True)
        state_path = os.path.join(song_dir, "practice.json")
        with open(state_path, "rb") as fh:
            before = fh.read()
        calls = []
        self._stub_stage_runners(calls)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            gp.cmd_sync(self._sync_args(dry_run=True))
        self.assertEqual(calls, [])
        with open(state_path, "rb") as fh:
            self.assertEqual(fh.read(), before)
        text = out.getvalue()
        self.assertIn("sync: would deploy %s: backing:" % LENNY_SONG, text)
        self.assertIn("deploy:", text)
        self.assertIn("rehearsal:", text)
        self.assertIn("1 would deploy, 0 up to date, 0 failed", text)

    def test_stage_gap_detection_rejects_old_snapshot_names_and_changed_sections(self):
        self._set_lenny_sheet()
        song_dir, state = self._write_lenny_song(sheet_sync=True)
        self.assertEqual(gp._sync_song_stage_gaps(song_dir, LENNY_SONG, state), {})
        stale_deploy = json.loads(json.dumps(state))
        stale_deploy["deploy"]["snapshot_name"] = LENNY_SONG
        self.assertEqual(list(gp._sync_song_stage_gaps(song_dir, LENNY_SONG, stale_deploy)), ["deploy"])
        stale_rehearsal = json.loads(json.dumps(state))
        for entry in stale_rehearsal["rehearsal"]["sets"].values():
            entry["snapshot_name"] = entry["snapshot_name"].replace("AYGGMW", LENNY_SONG)
        self.assertEqual(list(gp._sync_song_stage_gaps(song_dir, LENNY_SONG, stale_rehearsal)), ["rehearsal"])
        sections_path = os.path.join(song_dir, "sections.json")
        with open(sections_path, encoding="utf-8") as fh:
            sections_doc = json.load(fh)
        sections_doc["sections"][-1]["name"] = "Outro"
        with open(sections_path, "w", encoding="utf-8") as fh:
            json.dump(sections_doc, fh)
        self.assertEqual(list(gp._sync_song_stage_gaps(song_dir, LENNY_SONG, state)), ["rehearsal"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
