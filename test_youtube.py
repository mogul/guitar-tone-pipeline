#!/usr/bin/env python3
"""Host tests for the YouTube URL workflow and cookie refresh helpers.

The cookie tests exercise the real yt-dlp executable against a temporary
Firefox profile whose cookies.sqlite schema and Profile Groups database match
Firefox's real layout. The workflow test runs the CLI against a local HTTP stub
of StemDeck's settings and jobs endpoints and stubs only the Pi-Stomp deploy.
"""

import contextlib
import hashlib
import io
import json
import os
import shutil
import sqlite3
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

HAS_YTDLP = shutil.which("yt-dlp") is not None
SONG = "Test Artist - Test Song"
YOUTUBE_URL = "https://www.youtube.com/watch?v=test1234567"


def _make_firefox_root(root, profile_rel, profile_name, cookies):
    profile_dir = os.path.join(root, *profile_rel.split("/"))
    os.makedirs(profile_dir, exist_ok=True)
    con = sqlite3.connect(os.path.join(profile_dir, "cookies.sqlite"))
    try:
        con.execute("PRAGMA user_version = 17")
        con.execute(
            "CREATE TABLE moz_cookies ("
            "id INTEGER PRIMARY KEY, originAttributes TEXT, name TEXT, value TEXT, "
            "host TEXT, path TEXT, expiry INTEGER, lastAccessed INTEGER, "
            "creationTime INTEGER, isSecure INTEGER, isHttpOnly INTEGER, "
            "inBrowserElement INTEGER DEFAULT 0)"
        )
        for host, name, value, secure in cookies:
            con.execute(
                "INSERT INTO moz_cookies (originAttributes, name, value, host, path, expiry, "
                "lastAccessed, creationTime, isSecure, isHttpOnly, inBrowserElement) "
                "VALUES (?, ?, ?, ?, '/', 2000000000000, 0, 0, ?, 0, 0)",
                ("", name, value, host, 1 if secure else 0),
            )
        con.commit()
    finally:
        con.close()
    os.makedirs(os.path.join(root, "Profile Groups"), exist_ok=True)
    group_db = os.path.join(root, "Profile Groups", "3bc7185c.sqlite")
    gcon = sqlite3.connect(group_db)
    try:
        gcon.execute(
            "CREATE TABLE Profiles (id INTEGER PRIMARY KEY, path TEXT, name TEXT, "
            "avatar TEXT, themeId TEXT, themeFg TEXT, themeBg TEXT)"
        )
        gcon.execute(
            "INSERT INTO Profiles (path, name) VALUES (?, ?)",
            (profile_rel.replace("/", "\\"), profile_name),
        )
        gcon.commit()
    finally:
        gcon.close()
    with open(os.path.join(root, "profiles.ini"), "w", encoding="utf-8") as fh:
        fh.write("[Profile0]\nName=default-release\nIsRelative=1\nPath=%s\n" % profile_rel)
    return profile_dir


def _write_tiny_flac(path):
    ffmpeg = gp._find_media_tool("ffmpeg")
    frames = 11025
    channels = 2

    def writer(stdin):
        stdin.write(b"\x00" * (frames * channels * 4))

    gp._encode_flac(path, 44100, channels, "s32le", writer, ffmpeg=ffmpeg)


class _StemDeckStub:
    def __init__(self, mixdown_path=None, refuse_cookies=False):
        self.settings = {"online_sources": True, "cookies_file": None}
        self.requests = []
        self.job_reads = 0
        self.mixdown_path = mixdown_path
        self.refuse_cookies = refuse_cookies
        self.cookie_file_existed_at_setting = None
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
                if self.path == "/api/settings":
                    self._json(200, stub.settings)
                elif self.path.startswith("/api/jobs/job-yt-1/mixdown.flac"):
                    if stub.mixdown_path and os.path.isfile(stub.mixdown_path):
                        with open(stub.mixdown_path, "rb") as fh:
                            data = fh.read()
                        self.send_response(200)
                        self.send_header("Content-Type", "audio/flac")
                        self.send_header("Content-Length", str(len(data)))
                        self.end_headers()
                        self.wfile.write(data)
                    else:
                        self._json(404, {"detail": "no mixdown"})
                elif self.path == "/api/jobs/job-yt-1":
                    stub.job_reads += 1
                    status = "separating" if stub.job_reads == 1 else "done"
                    self._json(200, {
                        "job_id": "job-yt-1",
                        "status": status,
                        "progress": 0.5 if status == "separating" else 1.0,
                        "stage": "Separating stems..." if status == "separating" else "Done",
                        "title": "Test Song (Official Video)",
                        "duration": 180.0,
                        "stems": [{"name": n} for n in ("vocals", "drums", "bass", "guitar", "piano", "other")],
                        "selected_stems": ["vocals", "drums", "bass", "guitar", "piano", "other"],
                    })
                else:
                    self._json(404, {"detail": "not found"})

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                payload = json.loads(raw.decode("utf-8")) if raw else {}
                if self.path == "/api/settings":
                    path = payload.get("cookies_file")
                    stub.cookie_file_existed_at_setting = bool(path and os.path.isfile(path))
                    stub.requests.append(("POST", self.path, payload))
                    if stub.refuse_cookies or not stub.cookie_file_existed_at_setting:
                        self._json(422, {"detail": "cookies file must be a readable file in the data folder"})
                        return
                    stub.settings["cookies_file"] = os.path.abspath(path)
                    self._json(200, stub.settings)
                elif self.path == "/api/jobs":
                    stub.requests.append(("POST", self.path, payload))
                    self._json(200, {"job_id": "job-yt-1"})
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


class FirefoxProfileResolutionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="youtube-profile-test-")
        self.root = os.path.join(self.tmp.name, "Firefox")
        self.profile_dir = _make_firefox_root(
            self.root, "Profiles/6qxq1l9n.default-release", "Bret Mogilefsky",
            [(".youtube.com", "SID", "dummy-youtube-secret", True)])

    def tearDown(self):
        self.tmp.cleanup()

    def test_profile_group_display_name_resolves_to_profile_with_cookies_database(self):
        # Real Firefox profile groups keep the display name in Profile Groups/*.sqlite,
        # which yt-dlp does not look up when given firefox:<display name>.
        spec, resolved = gp._resolve_browser_cookie_spec(
            "firefox:Bret Mogilefsky", roots=[self.root])
        self.assertEqual(os.path.normcase(resolved), os.path.normcase(os.path.abspath(self.profile_dir)))
        self.assertTrue(spec.startswith("firefox:"))
        self.assertTrue(os.path.isfile(os.path.join(resolved, "cookies.sqlite")))

    def test_profiles_ini_name_and_directory_name_resolve(self):
        self.assertEqual(
            os.path.normcase(gp._find_firefox_profile("default-release", roots=[self.root])),
            os.path.normcase(os.path.abspath(self.profile_dir)))
        self.assertEqual(
            os.path.normcase(gp._find_firefox_profile("6qxq1l9n.default-release", roots=[self.root])),
            os.path.normcase(os.path.abspath(self.profile_dir)))

    def test_missing_profile_raises_without_leaking_anything(self):
        with self.assertRaises(gp.PipelineError) as ctx:
            gp._resolve_browser_cookie_spec("firefox:No Such Profile", roots=[self.root])
        self.assertIn("No Such Profile", str(ctx.exception))

    def test_non_firefox_spec_passes_through(self):
        self.assertEqual(gp._resolve_browser_cookie_spec("chrome:Default"), ("chrome:Default", None))


@unittest.skipUnless(HAS_YTDLP, "yt-dlp is not installed")
class CookieRefreshTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="youtube-cookie-test-")
        self.root = os.path.join(self.tmp.name, "Firefox")
        self.secret = "dummy-youtube-session-value-123456"
        self.profile_dir = _make_firefox_root(
            self.root, "Profiles/abc.default-release", "Bret Mogilefsky",
            [(".youtube.com", "SID", self.secret, True),
             (".google.com", "NID", "dummy-google-value-789012", True)])
        self.dest = os.path.join(self.tmp.name, "data", "cookies.txt")
        os.makedirs(os.path.dirname(self.dest), exist_ok=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_refresh_writes_youtube_cookies_backs_up_previous_and_keeps_values_out_of_output(self):
        old = "# Netscape HTTP Cookie File\n# old cookies file fixture\n"
        with open(self.dest, "w", encoding="utf-8") as fh:
            fh.write(old)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            result = gp._refresh_cookies("firefox:" + self.profile_dir, self.dest)
        self.assertEqual(result["cookies"], 2)
        self.assertEqual(result["youtube_cookies"], 1)
        self.assertEqual(result["backup"], self.dest + ".bak")
        with open(self.dest + ".bak", "r", encoding="utf-8") as fh:
            self.assertEqual(fh.read(), old)
        self.assertNotIn(self.secret, buf.getvalue())
        self.assertNotIn("dummy-google-value-789012", buf.getvalue())
        total, youtube, _values = gp._read_cookie_file(self.dest)
        self.assertEqual((total, youtube), (2, 1))
        self.assertNotIn(".", [os.path.basename(p) for p in os.listdir(os.path.dirname(self.dest))
                               if p.startswith(".") and p.endswith(".tmp")])

    def test_missing_profile_fails_without_touching_existing_cookies_file(self):
        with open(self.dest, "w", encoding="utf-8") as fh:
            fh.write("# existing\n")
        with self.assertRaises(gp.PipelineError):
            gp._refresh_cookies("firefox:No Such Profile", self.dest)
        with open(self.dest, "r", encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "# existing\n")

    def test_cookie_output_redaction_hides_tabbed_lines_and_values(self):
        text = "normal line\n.youtube.com\tTRUE\t/\tTRUE\t0\tSID\t%s\n" % self.secret
        redacted = gp._redact_cookie_output(text, [self.secret])
        self.assertNotIn(self.secret, redacted)
        self.assertIn("<cookie line redacted>", redacted)
        self.assertIn("normal line", redacted)


class StemDeckCookieSettingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="youtube-setting-test-")
        self.cookies = os.path.join(self.tmp.name, "cookies.txt")
        with open(self.cookies, "w", encoding="utf-8") as fh:
            fh.write("# Netscape HTTP Cookie File\n")
        self.stub = _StemDeckStub()

    def tearDown(self):
        self.stub.close()
        self.tmp.cleanup()

    def test_set_stemdeck_cookie_file_posts_once_and_verifies_persisted_path(self):
        actual = gp._set_stemdeck_cookie_file(self.stub.base, self.cookies)
        self.assertEqual(os.path.normcase(actual), os.path.normcase(os.path.abspath(self.cookies)))
        self.assertEqual(self.stub.settings["cookies_file"], os.path.abspath(self.cookies))
        posts = [r for r in self.stub.requests if r[0] == "POST" and r[1] == "/api/settings"]
        self.assertEqual(len(posts), 1)
        self.assertTrue(self.stub.cookie_file_existed_at_setting)
        gp._set_stemdeck_cookie_file(self.stub.base, self.cookies)
        posts = [r for r in self.stub.requests if r[0] == "POST" and r[1] == "/api/settings"]
        self.assertEqual(len(posts), 1)

    def test_stemdeck_refusal_is_reported(self):
        self.stub.refuse_cookies = True
        with self.assertRaises(gp.PipelineError) as ctx:
            gp._set_stemdeck_cookie_file(self.stub.base, self.cookies)
        self.assertIn("StemDeck refused cookies_file", str(ctx.exception))


@unittest.skipUnless(HAS_YTDLP, "yt-dlp is not installed")
class YoutubeWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="youtube-workflow-test-")
        self.songs_dir = os.path.join(self.tmp.name, "Songs")
        self.song_dir = os.path.join(self.songs_dir, SONG)
        os.makedirs(self.song_dir, exist_ok=True)
        self.cookies = os.path.join(self.tmp.name, "data", "cookies.txt")
        os.makedirs(os.path.dirname(self.cookies), exist_ok=True)
        self.root = os.path.join(self.tmp.name, "Firefox")
        self.secret = "dummy-session-cookie-secret-987654"
        self.profile_dir = _make_firefox_root(
            self.root, "Profiles/abc.default-release", "Bret Mogilefsky",
            [(".youtube.com", "SID", self.secret, True)])
        self.flac = os.path.join(self.tmp.name, "mixdown.flac")
        try:
            _write_tiny_flac(self.flac)
        except gp.PipelineError:
            self.tmp.cleanup()
            raise unittest.SkipTest("ffmpeg not found for backing fixture")
        self.stub = _StemDeckStub(mixdown_path=self.flac)
        self.deploy_calls = []

    def tearDown(self):
        self.stub.close()
        self.tmp.cleanup()

    def test_url_and_song_arguments_refresh_cookies_then_import_and_continue_stages(self):
        original_deploy = gp.cmd_deploy

        def fake_deploy(args):
            self.deploy_calls.append(args)

        gp.cmd_deploy = fake_deploy
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                gp.main([
                    YOUTUBE_URL, SONG,
                    "--songs-dir", self.songs_dir,
                    "--stemdeck", self.stub.base,
                    "--pistomp", "http://127.0.0.1:1",
                    "--backups-dir", os.path.join(self.tmp.name, "backups"),
                    "--cookies", self.cookies,
                    "--browser", "firefox:" + self.profile_dir,
                    "--poll", "0.01",
                ])
        finally:
            gp.cmd_deploy = original_deploy

        # Cookie refresh ran and StemDeck's Experimental cookies_file was pointed at it.
        self.assertTrue(os.path.isfile(self.cookies))
        self.assertEqual(os.path.normcase(self.stub.settings["cookies_file"]),
                         os.path.normcase(os.path.abspath(self.cookies)))
        self.assertTrue(self.stub.cookie_file_existed_at_setting)
        self.assertNotIn(self.secret, out.getvalue())

        # The URL was submitted and the separating job was polled to done.
        post_paths = [path for _m, path, _p in self.stub.requests if path in ("/api/settings", "/api/jobs")]
        self.assertEqual(post_paths, ["/api/settings", "/api/jobs"])
        jobs_post = [p for _m, path, p in self.stub.requests if path == "/api/jobs"][0]
        self.assertEqual(jobs_post.get("url"), YOUTUBE_URL)
        self.assertGreaterEqual(self.stub.job_reads, 2)

        # Existing pipeline stages continued: missing sections table was skipped,
        # backing was exported from the done job, and deploy ran for the song.
        state_path = os.path.join(self.song_dir, "practice.json")
        with open(state_path, "r", encoding="utf-8") as fh:
            state = json.load(fh)
        self.assertEqual(state.get("job_id"), "job-yt-1")
        self.assertEqual(state.get("job_status"), "done")
        backing = state.get("backing_last") or {}
        backing_path = os.path.join(self.song_dir, *backing.get("path", "").split("/"))
        self.assertTrue(os.path.isfile(backing_path))
        with open(self.flac, "rb") as fh:
            expected_sha = hashlib.sha256(fh.read()).hexdigest()
        self.assertEqual(backing.get("key"), "flac|guitar")
        entry = (state.get("backing") or {}).get("flac|guitar") or {}
        self.assertEqual(entry.get("sha256"), expected_sha)
        self.assertEqual(len(self.deploy_calls), 1)
        self.assertEqual(self.deploy_calls[0].song, SONG)
        self.assertFalse(self.deploy_calls[0].dry_run)
        with open(state_path, encoding="utf-8") as fh:
            self.assertNotIn(self.secret, fh.read())

    def test_youtube_subcommand_dry_run_plan_writes_nothing(self):
        new_song = os.path.join(self.songs_dir, "New Artist - New Song")
        dry_cookies = os.path.join(self.tmp.name, "data", "dry-cookies.txt")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            gp.main([
                "youtube", YOUTUBE_URL, "New Artist - New Song",
                "--songs-dir", self.songs_dir,
                "--stemdeck", self.stub.base,
                "--cookies", dry_cookies,
                "--browser", "firefox:" + self.profile_dir,
                "--dry-run",
            ])
        self.assertFalse(os.path.exists(dry_cookies))
        self.assertFalse(os.path.exists(new_song))
        self.assertIsNone(self.stub.settings["cookies_file"])
        self.assertFalse(any(path == "/api/jobs" for _m, path, _p in self.stub.requests))
        plan = out.getvalue()
        self.assertIn("would refresh cookies", plan)
        self.assertIn("would create song folder", plan)
        self.assertNotIn(self.secret, plan)


if __name__ == "__main__":
    unittest.main(verbosity=2)
