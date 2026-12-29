#!/usr/bin/env python3
"""Look up a song's rig on ToneAdapt, search Tone3000 captures, add a song folder,
and drive StemDeck, the Pi-Stomp backing workflow and MOD Desktop. Helper version 0.36.0.

Stdlib only so it runs with the Python already on the Windows PC. No account is
used: ToneAdapt community pages and Tone3000's public capture endpoints answer
anonymously. Captures are for personal use; do not redistribute them.

Commands:
  lookup <toneadapt-url>                     Show the recording rig from ToneAdapt.
  search "<words>" [--limit N]               List matching Tone3000 captures and models.
  add "<Artist - Title>" --toneadapt <url>
      --pick <tone_id>:<model_id> [--alt <tone_id>:<model_id> ...]
                                              Create the song folder and download models.
  split "<Artist - Title>" [--audio FILE | --url URL | --job ID] [--cancel]
                                              Submit or resume a StemDeck split job.
  sections "<Artist - Title>" [--table sections.txt | --from-sheet | --from-stemdeck]
                                              Map a measure table or Sheet map onto StemDeck
                                              bar boundaries, or read sections back.
  sync                                        Read the Sheet Cover, import new songs, refresh
                                              changed section maps and deploy missing Pi-Stomp stages,
                                              mirroring saved boards to local MOD Desktop.
  backing "<Artist - Title>" [--omit STEM ...] [--format flac|mp3]
                                              Export a no-guitar backing track.
  deploy "<Artist - Title>" [--nam FILE] [--backing FILE]
                                              Upload files, create or update the Pi-Stomp snapshot,
                                              and mirror the Stage Backing snapshot to MOD Desktop
                                              when its supported plugins and folders are present.
  section "<Artist - Title>" <A> [<B>] [--sections sections.json]
                                              Jump to section A, or A/B loop from A through B,
                                              using Audio File Plus seek/loop_start/loop_end.
  desktop "<Artist - Title>" [--nam FILE] [--backing FILE] [--bundle-source PATH]
                                              Stage the song's NAM model and backing and copy the
                                              Stage Backing board for MOD Desktop.
  desktop-rehearsal "<Artist - Title>" [--rehearsal-bundle-source PATH]
                                              Mirror the Band Backing board to MOD Desktop with
                                              the plugins and folders its install supports.
  practice "<Artist - Title>" [--audio FILE | --url URL] [--skip-sections]
                                              Run split, sections, backing and deploy in order.
  youtube <url> "<Artist - Title>" [--browser BROWSER[:PROFILE]] [--cookies FILE]
                                              Refresh cookies.txt from the browser profile, point
                                              StemDeck at it, import the URL and run the song
                                              workflow (also accepted as just <url> "<Artist - Title>").
  rehearsal "<Artist - Title>" [--section NAME ...] [--sections FILE]
                                              Build and deploy the Band Backing board with four
                                              Audio File Plus players, the Stem Cycler and the Stem
                                              Announcer, then mirror the supported parts to MOD Desktop;
                                              --rollback restores the previous current board.
  All workflow stages accept --dry-run; per-song state lives in practice.json.
"""

import argparse
import base64
import configparser
import copy
import csv
import glob
import hashlib
import html
import http.client
import io
import json
import math
import os
import re
import shutil
import socket
import sqlite3
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from datetime import datetime, timezone

TONE3000_API = "https://api.tone3000.com/rest/v1"
TONE3000_KEY_URL = "https://www.tone3000.com/search?q=test"
# Public anon key from Tone3000's browser client; refreshed from the site if it stops working.
TONE3000_ANON_KEY = (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
    "eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Imd6eWJpdW9weGtkeGJ5dG5vamRzIiwicm9sZSI6ImFub24i"
    "LCJpYXQiOjE3MzgwODIxNjUsImV4cCI6MjA1MzY1ODE2NX0."
    "Gq66BJXjtLsqP2nAGXm9Xb9PAjoeZalWUj66K4nmVSU"
)
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"


def fetch(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def t3k_get(path, params, key):
    url = "%s/%s?%s" % (TONE3000_API, path, urllib.parse.urlencode(params))
    req = urllib.request.Request(
        url,
        headers={"User-Agent": UA, "apikey": key, "Authorization": "Bearer " + key, "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return None
        raise


def refresh_t3k_key():
    page = fetch(TONE3000_KEY_URL).decode("utf-8", "replace")
    chunks = sorted(set(re.findall(r"/_next/static/chunks/[^\"\\\s]+?\.js", page)))
    for path in chunks:
        try:
            js = fetch("https://www.tone3000.com" + path, timeout=20).decode("utf-8", "replace")
        except Exception:
            continue
        for m in re.finditer(r"eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+", js):
            token = m.group(0)
            payload = token.split(".")[1]
            payload += "=" * (-len(payload) % 4)
            try:
                claims = json.loads(urllib.parse.unquote(payload))
            except Exception:
                continue
            if isinstance(claims, dict) and claims.get("role") == "anon":
                return token
    return None


def t3k_query(path, params):
    global TONE3000_ANON_KEY
    rows = t3k_get(path, params, TONE3000_ANON_KEY)
    if rows is None:
        new_key = refresh_t3k_key()
        if not new_key:
            raise SystemExit("Tone3000 did not accept the public browser key; search manually at https://www.tone3000.com/search")
        TONE3000_ANON_KEY = new_key
        rows = t3k_get(path, params, TONE3000_ANON_KEY)
        if rows is None:
            raise SystemExit("Tone3000 refused the refreshed public key; search manually at https://www.tone3000.com/search")
    return rows


def toneadapt_lookup(url):
    raw = fetch(url).decode("utf-8", "replace")
    body = re.sub(r"<script.*?</script>|<style.*?</style>", " ", raw, flags=re.S)
    items = [html.unescape(x).strip() for x in re.sub(r"<[^>]+>", "|", body).split("|")]
    items = [x for x in items if x]

    def after(label, start=0, stop=None):
        for i in range(start, min(len(items), stop or len(items))):
            if items[i] == label and i + 1 < len(items):
                return items[i + 1], i
        return None, start

    out = {}
    m = re.search(r"<h1[^>]*>(.*?)</h1>", raw, re.S)
    out["song"] = html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip() if m else ""
    m = re.search(r'<p class="seo_sub[^"]*"><a[^>]*>(.*?)</a>', raw, re.S)
    out["artist"] = html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip() if m else ""
    m = re.search(r"Tone: ([^|<]+)", html.unescape(re.sub(r"<[^>]+>", "|", body)))
    out["tone"] = m.group(1).strip() if m else ""

    start = next((i for i, x in enumerate(items) if x == "Original amp settings"), 0)
    # Newer pages put the amp name right under the heading; older ones only
    # have it in the labelled "Amp" row, so accept either location.
    if start + 1 < len(items) and not items[start + 1].startswith("Tone:"):
        out["amp"] = items[start + 1]
        start += 1
    knobs = {}
    for i in range(start, min(len(items) - 1, start + 60)):
        if items[i] in ("Guitar", "Amp", "Pickups", "Effects"):
            break
        if re.fullmatch(r"[0-9]+(\.[0-9]+)?", items[i]) and i + 1 < len(items):
            knobs[items[i + 1]] = items[i]
    out["knobs"] = knobs
    for label, key in (("Guitar", "guitar"), ("Amp", "amp"), ("Pickups", "pickups"), ("Effects", "effects")):
        value, idx = after(label, start)
        if value or not out.get(key):
            out[key] = value or ""
        if idx:
            start = idx + 1
    return out


def print_rig(rig):
    print("Song:    %s" % rig.get("song", ""))
    print("Artist:  %s" % rig.get("artist", ""))
    print("Tone:    %s" % rig.get("tone", ""))
    print("Guitar:  %s" % rig.get("guitar", ""))
    print("Pickups: %s" % rig.get("pickups", ""))
    print("Amp:     %s" % rig.get("amp", ""))
    print("Effects: %s" % rig.get("effects", ""))
    if rig.get("knobs"):
        print("Knobs:   " + ", ".join("%s %s" % (k, v) for k, v in rig["knobs"].items()))


NAM_NEAR_LINEAR_GAIN = 0.2
NAM_DISTORTED_TONE_WORDS = (
    "distort", "crunch", "overdrive", "hi gain", "high gain", "high-gain", "metal", "fuzz",
)


def nam_capture_info(path):
    """Read NAM JSON metadata for drive, loudness, architecture and cabinet.

    NAM records "gain" as a 0..1 heuristic for how much drive or compression a
    capture adds (near zero means an almost linear model that stays clean) and
    "loudness" in dB, which tracks output level with a standard input. A
    capture whose gear_type includes "cab" already has a speaker cabinet; an
    amp-only capture needs an IR loader after NAM.
    """
    try:
        with open(path, "r", encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError) as e:
        return {"path": path, "available": False, "error": str(e)}
    if not isinstance(doc, dict) or not doc.get("architecture") or not isinstance(doc.get("config"), dict):
        return {"path": path, "available": False, "error": "not a NAM model (no architecture/config)"}
    meta = doc.get("metadata") if isinstance(doc.get("metadata"), dict) else {}
    if not meta:
        for sub in (doc.get("config") or {}).get("submodels") or []:
            candidate = ((sub or {}).get("model") or {}).get("metadata")
            if isinstance(candidate, dict) and candidate:
                meta = candidate
                break

    def number(key):
        value = meta.get(key)
        return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None

    gear_type = str(meta.get("gear_type") or "").strip()
    t3k_gear = str(meta.get("t3k_gear") or "").strip()
    gear = gear_type or t3k_gear
    gain = number("gain")
    return {
        "path": path,
        "available": True,
        "name": str(meta.get("name") or ""),
        "modeled_by": str(meta.get("modeled_by") or ""),
        "architecture": str(doc.get("architecture") or ""),
        "version": str(doc.get("version") or ""),
        "sample_rate": doc.get("sample_rate"),
        "gear_type": gear_type,
        "t3k_gear": t3k_gear,
        "gear": gear,
        "has_cabinet": ("cab" in gear.lower()) if gear else None,
        "tone_type": str(meta.get("tone_type") or ""),
        "gain_heuristic": gain,
        "loudness_db": number("loudness"),
        "near_linear": gain is not None and gain < NAM_NEAR_LINEAR_GAIN,
        "t3k_id": meta.get("t3k_id"),
    }


def format_nam_capture(info):
    if not info.get("available"):
        return "%s metadata unavailable (%s)" % (
            os.path.basename(info.get("path") or ""), info.get("error") or "unreadable")
    parts = [info.get("name") or os.path.basename(info.get("path") or "")]
    if info.get("architecture"):
        parts.append("architecture %s" % info["architecture"])
    if info.get("gear"):
        if info.get("has_cabinet") is False:
            parts.append("gear %s (no cabinet; needs an IR after NAM)" % info["gear"])
        else:
            parts.append("gear %s (cabinet included, no IR)" % info["gear"])
    if info.get("tone_type"):
        parts.append("tone %s" % info["tone_type"])
    if info.get("gain_heuristic") is not None:
        drive = "near-linear" if info.get("near_linear") else "compressed"
        parts.append("gain heuristic %.3f (%s)" % (info["gain_heuristic"], drive))
    if info.get("loudness_db") is not None:
        parts.append("loudness %.2f dB" % info["loudness_db"])
    return "; ".join(parts)


def song_toneadapt_tone(song_dir):
    notes = os.path.join(song_dir, "tone", "tone-notes.md")
    if not os.path.isfile(notes):
        return ""
    try:
        with open(notes, "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError:
        return ""
    match = re.search(r"^- Song: .*\(([^()]+)\)\s*$", text, flags=re.M)
    return match.group(1).strip() if match else ""


def tone_is_distorted(tone):
    text = (tone or "").lower()
    # "Clean to Mean" contains "clean"; any Clean tone skips the drive warning.
    if not text or "clean" in text:
        return False
    return any(word in text for word in NAM_DISTORTED_TONE_WORDS)


def tone_chain_warnings(info, rig_tone=""):
    warnings = []
    if not info.get("available"):
        return warnings
    label = info.get("name") or os.path.basename(info.get("path") or "capture")
    if info.get("near_linear") and tone_is_distorted(rig_tone):
        warnings.append(
            "capture %r has NAM gain heuristic %.3f (near-linear) for ToneAdapt's %s tone; "
            "it stays nearly clean with little sustain, so pick a more driven capture"
            % (label, info["gain_heuristic"], rig_tone))
    if info.get("has_cabinet") is False:
        warnings.append(
            "capture %r uses gear %s with no speaker cabinet; the chain has no IR loader, "
            "so add an IR after NAM or pick an amp-cab capture"
            % (label, info.get("gear") or "amp"))
    return warnings


def check_nam_capture(nam_path, song_dir):
    info = nam_capture_info(nam_path)
    warnings = tone_chain_warnings(info, song_toneadapt_tone(song_dir))
    return info, warnings


def print_nam_capture_check(info, warnings):
    print("NAM capture check: %s" % format_nam_capture(info))
    for warning in warnings:
        print("Tone warning: %s" % warning)


def model_kind(model_url):
    ext = os.path.splitext(model_url or "")[1].lower()
    return ext.lstrip(".") or "file"


def search_tones(query, limit=15):
    rows = t3k_query(
        "tones_counts",
        {
            "select": "id,title,gear,platform,downloads_count,favorites_count,description,a2_models_count,a1_models_count",
            "or": "(title.ilike.%%%s%%,description.ilike.%%%s%%)" % (query, query),
            "is_public": "eq.true",
            "is_deleted": "eq.false",
            "order": "downloads_count.desc",
            "limit": str(limit),
        },
    )
    results = []
    for row in rows:
        models = t3k_query(
            "models",
            {
                "select": "id,name,model_url,size,architecture_version,is_deleted",
                "tone_id": "eq.%s" % row["id"],
                "is_deleted": "eq.false",
                "order": "id.asc",
            },
        )
        models = [m for m in models if m.get("model_url") and model_kind(m["model_url"]) in ("nam", "wav")]
        results.append((row, models))
    return results


def print_search(query, results):
    print('Tone3000 results for "%s" (ToneAdapt-free search, no account used):' % query)
    for row, models in results:
        print("")
        print("[%s] %s  | %s | %s downloads | %s favorites" % (
            row["id"], row["title"], row.get("gear") or "?", row.get("downloads_count", 0), row.get("favorites_count", 0)))
        desc = (row.get("description") or "").replace("\n", " ").strip()
        if desc:
            print("    " + desc[:140])
        for m in models:
            kind = model_kind(m["model_url"])
            arch = "A%s" % m.get("architecture_version") if m.get("architecture_version") else "?"
            print("    model %s:%s  %-7s %-10s %s  %s" % (
                row["id"], m["id"], kind, m.get("size") or "-", arch, m.get("name") or "-"))


def clean_name(text):
    return re.sub(r'[\\/:*?"<>|]+', "-", text).strip().rstrip(".")


def song_label(song_title):
    """Abbreviate a song for the Pi-Stomp's small screen.

    Accepts "Artist - Title" or a bare title, ignores the artist part and
    returns the uppercase initials of the title's words, for example
    "Lenny Kravitz - Are You Gonna Go My Way" -> "AYGGMW".
    """
    text = (song_title or "").strip()
    if " - " in text:
        text = text.split(" - ", 1)[1].strip()
    words = re.findall(r"[^\W_]+(?:'[^\W_]+)?", text)
    label = "".join(word[0].upper() for word in words)
    if not label:
        raise PipelineError("cannot abbreviate song title %r" % song_title)
    return label


def _legacy_song_labels(song_title):
    # Snapshot names saved before the abbreviation change carry the full
    # "Artist - Title" folder name or the bare title.
    text = (song_title or "").strip()
    labels = {clean_name(text)}
    if " - " in text:
        labels.add(clean_name(text.split(" - ", 1)[1].strip()))
    return labels


def download_model(tone_id, model_id, dest_dir, filename):
    row = t3k_query("models", {"select": "id,name,model_url,architecture_version,tone_id", "id": "eq.%s" % model_id})
    if not row:
        raise SystemExit("Tone3000 model %s not found" % model_id)
    model = row[0]
    if str(model.get("tone_id")) != str(tone_id):
        raise SystemExit("Model %s does not belong to tone %s" % (model_id, tone_id))
    remote_name = (model.get("model_url") or "").split("/")[-1]
    url = "https://www.tone3000.com/api/files/models/%s/%s" % (model_id, urllib.parse.quote(remote_name))
    data = fetch(url, timeout=120)
    if model_kind(remote_name) == "nam":
        try:
            header = json.loads(data.decode("utf-8", "replace"))
        except Exception:
            raise SystemExit("Downloaded %s is not a valid .nam file" % remote_name)
        if "architecture" not in header:
            raise SystemExit("Downloaded %s has no NAM architecture field" % remote_name)
    path = os.path.join(dest_dir, filename)
    with open(path, "wb") as f:
        f.write(data)
    return path, model


def add_song(artist_title, toneadapt_url, picks, alts, songs_dir):
    rig = toneadapt_lookup(toneadapt_url) if toneadapt_url else {}
    song_dir = os.path.join(songs_dir, clean_name(artist_title))
    tone_dir = os.path.join(song_dir, "tone")
    alt_dir = os.path.join(tone_dir, "alternates")
    stems_dir = os.path.join(song_dir, "stems")
    for d in (tone_dir, alt_dir, stems_dir):
        os.makedirs(d, exist_ok=True)

    notes = ["# %s tone notes" % artist_title, ""]
    if rig:
        notes += [
            "## ToneAdapt rig (free community page, no subscription)",
            "",
            "- Source: %s" % toneadapt_url,
            "- Song: %s - %s (%s)" % (rig.get("artist", ""), rig.get("song", ""), rig.get("tone", "")),
            "- Guitar: %s" % rig.get("guitar", ""),
            "- Pickups: %s" % rig.get("pickups", ""),
            "- Amp: %s" % rig.get("amp", ""),
            "- Effects: %s" % rig.get("effects", ""),
            "- Knobs: %s" % ", ".join("%s %s" % (k, v) for k, v in rig.get("knobs", {}).items()),
            "",
        ]

    chosen = []
    chosen_infos = []
    for pick, subdir, role in [(p, tone_dir, "Chosen") for p in picks] + [(a, alt_dir, "Alternate") for a in alts]:
        tone_id, model_id = pick.split(":")
        tone_rows = t3k_query("tones", {"select": "id,title,gear,description", "id": "eq.%s" % tone_id})
        tone = tone_rows[0] if tone_rows else {"id": tone_id, "title": "Tone %s" % tone_id, "gear": ""}
        model_rows = t3k_query("models", {"select": "id,name,model_url,size,architecture_version", "id": "eq.%s" % model_id})
        model_name = (model_rows[0].get("name") or "model") if model_rows else "model"
        ext = os.path.splitext((model_rows[0].get("model_url") or ".nam"))[1] if model_rows else ".nam"
        filename = clean_name("%s (Tone3000 %s %s)%s" % (artist_title, tone_id, model_id, ext))
        path, model = download_model(tone_id, model_id, subdir, filename)
        arch = model.get("architecture_version")
        is_nam = model_kind(model.get("model_url") or "") == "nam"
        capture_info = nam_capture_info(path) if is_nam else None
        capture_lines = ["- License: TONE3000 personal use; do not share or bundle this file."]
        if capture_info and capture_info.get("available"):
            capture_lines.append("- NAM check: %s" % format_nam_capture(capture_info))
        notes += [
            "## %s capture" % role,
            "",
            "- File: `%s`" % os.path.relpath(path, song_dir).replace("\\", "/"),
            "- Tone3000: tone %s \"%s\", model %s \"%s\", gear %s, architecture A%s" % (
                tone_id, tone.get("title"), model_id, model.get("name") or "-", tone.get("gear") or "?", arch if arch else "?"),
            "- Page: https://www.tone3000.com/tones/%s" % tone_id,
        ] + capture_lines + [""]
        if role == "Chosen" and is_nam:
            chosen.append(os.path.basename(path))
            chosen_infos.append(capture_info)

    tone_warnings = []
    for info in chosen_infos:
        tone_warnings.extend(tone_chain_warnings(info, rig.get("tone", "")))
    if tone_warnings:
        notes += ["## Tone check", ""] + ["- Warning: %s" % warning for warning in tone_warnings] + [""]

    notes += [
        "## Loading on the Pi-Stomp v3",
        "",
        "1. Copy the chosen .nam file to `/home/pistomp/data/user-files/NAM Models/`.",
        "2. In MOD-UI add Neural Amp Modeler and pick the model in its parameter list.",
        "   Pi-Stomp software before v3.1.0 (NAM plugin 1.0.1) loads A1 captures only and drops A2 captures; pi-Stomp v3.1.0+ has NAM plugin 2.0 with A2 support. If the model clears itself, pick an A1 capture or update the Pi-Stomp software.",
        "3. An amp-cab capture already includes a cabinet. The Pi-Stomp feeds a flat-response FRFR speaker, so add no IR loader.",
        "4. Set input and output gain out of the red, then save the pedalboard and add it to a bank.",
        "5. For an amp-only capture, add an IR loader and an IR file after the NAM plugin.",
        "",
    ]
    with open(os.path.join(tone_dir, "tone-notes.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(notes))
    with open(os.path.join(song_dir, "pistomp.txt"), "w", encoding="utf-8") as f:
        f.write("board=%s\nmodel=%s\n" % (song_label(artist_title), chosen[0] if chosen else ""))
    print("Song folder ready: %s" % song_dir)
    for c in chosen:
        print("  chosen model: %s" % c)
    for warning in tone_warnings:
        print("  Tone warning: %s" % warning)
    print("  alternates:   %s" % alt_dir)


PRACTICE_VERSION = 1
DEFAULT_SONGS_DIR = os.path.join(os.path.expanduser("~"), "Music", "GuitarPipeline", "Songs")
DEFAULT_BACKUPS_DIR = os.path.join(os.path.expanduser("~"), "Music", "GuitarPipeline", "backups")
STEMDECK_URL = "http://127.0.0.1:8000"
STEMDECK_DATA_DIR = os.environ.get("STEMDECK_DATA_DIR") or r"C:\StemDeck\data"
DEFAULT_COOKIES_FILE = os.path.join(STEMDECK_DATA_DIR, "cookies.txt")
DEFAULT_FIREFOX_PROFILE = "firefox:Bret Mogilefsky"
# yt-dlp requires a URL even when it only exports browser cookies; a data URL
# keeps the refresh offline and deterministic.
YTDLP_COOKIE_EXPORT_URL = "data:text/plain,hello"
PISTOMP_URL = "pistomp.local"
FILE_MANAGER_PORT = 8081
BOARD_TITLE = "Stage Backing"
BOARD_BUNDLE = "/home/pistomp/data/.pedalboards/Stage_Backing.pedalboard"
LEGACY_BOARD_TITLE = "Practice Backing"
LEGACY_BOARD_BUNDLE = "/home/pistomp/data/.pedalboards/Practice_Backing.pedalboard"
DESKTOP_URL = "http://127.0.0.1:18181"
DESKTOP_BUNDLE_NAME = "Stage_Backing.pedalboard"
DESKTOP_STAGE_TTL_NAME = "Stage_Backing.ttl"
LEGACY_DESKTOP_BUNDLE_NAME = "Practice_Backing.pedalboard"
LEGACY_DESKTOP_TTL_NAME = "Practice_Backing.ttl"
DESKTOP_DEFAULT_DIR = os.path.join(os.environ.get("ProgramFiles") or r"C:\Program Files", "MOD Desktop")
BAND_BUNDLE = "/home/pistomp/data/.pedalboards/Band_Backing.pedalboard"
BAND_BUNDLE_NAME = "Band_Backing.pedalboard"
LEGACY_BAND_BUNDLE = "/home/pistomp/data/.pedalboards/Rehearsal_Backin.pedalboard"
LEGACY_BAND_BUNDLE_NAME = "Rehearsal_Backin.pedalboard"
DESKTOP_BAND_BUNDLE_NAME = "Band_Backing.pedalboard"
DESKTOP_BAND_TTL_NAME = "Band_Backing.ttl"
LEGACY_DESKTOP_BAND_BUNDLE_NAME = "Rehearsal_Backing.pedalboard"
LEGACY_DESKTOP_BAND_TTL_NAME = "Rehearsal_Backing.ttl"
NAM_INSTANCE = "/graph/nam"
NAM_URI = "http://github.com/mikeoliphant/neural-amp-modeler-lv2"
NAM_MODEL_PARAM = NAM_URI + "#model"
AUDIOFILE_INSTANCE = "/graph/audiofile"
AUDIOFILE_URI = "http://kxstudio.sf.net/carla/plugins/audiofile"
AUDIOFILE_PLUS_URI = "urn:danmigdev:audiofile-plus"
AUDIOFILE_PATH_PARAM = "http://kxstudio.sf.net/carla/file/audio"
USER_FILES = "/home/pistomp/data/user-files"
NAM_FOLDER = "NAM Models"
AUDIO_FOLDER = "Audio Tracks"
BAND_BOARD_TITLE = "Band Backing"
LEGACY_BAND_BOARD_TITLE = "Rehearsal Backing"
# Snapshot labels keep their existing prefix so live presets and state match
# unchanged across the board rename.
REHEARSAL_SNAPSHOT_PREFIX = "Rehearsal - "
STEM_CYCLER_URI = "urn:mogul:stem-cycler"
STEM_CYCLER_INSTANCE = "/graph/cycler"
STEM_CYCLER_FLIPS = ("flip_bass", "flip_drums", "flip_vocals")
STEM_CYCLER_FLIP_NEUTRAL = 0.5
ANNOUNCER_URI = "urn:mogul:stem-announcer"
ANNOUNCER_INSTANCE = "/graph/announcer"
ANNOUNCER_INPUTS = ("run", "gate_bass", "gate_drums", "gate_vocals")
ANNOUNCER_AUDIO_OUTPUTS = ("out_l", "out_r")
ANNOUNCER_VOLUME = 100.0
NOTES_URI = "http://open-music-kontrollers.ch/lv2/notes#notes"
NOTES_INSTANCE = "notes"
NOTES_TEXT_PARAM = "http://open-music-kontrollers.ch/lv2/notes#text"
NOTES_FONT_HEIGHT_PARAM = "http://open-music-kontrollers.ch/lv2/notes#fontHeight"
NOTES_FONT_HEIGHT = "20"
STAGE_NOTE_XY = (1240.0, 400.0)
BAND_NOTE_XY = (1420.0, 70.0)
# Notes has no audio ports and is never wired into the chain; it is the board's
# documentation block. Keep each text under the plugin's ~450-character limit,
# and keep its XY off the chain and wires so the whole note stays readable.
STAGE_NOTE_TEXT = (
    "STAGE BACKING\n\n"
    "Play live or solo: guitar in (capture 1) > NAM > playback 1+2; Audio File (optional backing) > playback 1+2.\n"
    "Snapshots pick the song.\n"
    "NAM: Input Lvl, Output Lvl, Quality (Lite/Full).\n"
    "Audio File: pick the track under Tracks; Volume, Host Sync, Loop Mode (on = repeat whole track), "
    "On/Off to play. Snapshots start it Off."
)
BAND_NOTE_TEXT = (
    "BAND BACKING\n\n"
    "Play with others: guitar in (capture 1) > NAM > playback 1+2; drums, bass, vocals and click > playback 1+2.\n"
    "Snapshots pick the song and section.\n"
    "NAM: Input Lvl, Output Lvl, Quality (Lite/Full).\n"
    "Each player: On/Off starts or pauses it, Volume sets its level; snapshots start all four Off. "
    "Section snapshots swap only the click file; stems start at 0."
)
LEGACY_STAGE_NOTE_TEXT = (
    "STAGE BACKING\n\n"
    "Signal: guitar in (capture 1) > NAM > playback 1+2; Audio File > playback 1+2.\n"
    "Snapshots pick the song.\n"
    "NAM: Input Lvl, Output Lvl, Quality (Lite/Full).\n"
    "Audio File: pick the track under Tracks; Volume, Host Sync, Loop Mode (on = repeat whole track), "
    "On/Off to play. Snapshots start it Off."
)
LEGACY_BAND_NOTE_TEXT = (
    "BAND BACKING\n\n"
    "Signal: guitar in (capture 1) > NAM > playback 1+2; drums, bass, vocals and click > playback 1+2.\n"
    "Snapshots pick the song and section.\n"
    "NAM: Input Lvl, Output Lvl, Quality (Lite/Full).\n"
    "Each player: On/Off starts or pauses it, Volume sets its level; snapshots start all four Off. "
    "Section snapshots swap only the click file; stems start at 0."
)
LEGACY_STATE_STAGE_NOTE_TEXT = LEGACY_STAGE_NOTE_TEXT.replace("STAGE BACKING", "PRACTICE BACKING", 1)
LEGACY_STATE_BAND_NOTE_TEXT = LEGACY_BAND_NOTE_TEXT.replace("BAND BACKING", "REHEARSAL BACKING", 1)
REHEARSAL_STEMS = ("drums", "bass", "vocals")
REHEARSAL_PLAYERS = (
    ("drums", "/graph/drums"),
    ("bass", "/graph/bass"),
    ("vocals", "/graph/vocals"),
    ("click", "/graph/click"),
)
REHEARSAL_PLAYER_NAMES = tuple(name for name, _instance in REHEARSAL_PLAYERS)
REHEARSAL_CV_MAPS = (
    ("run", "Run", "/graph/click", "enabled", 0.0, 1.0, 0.0),
    ("run", "Run", ANNOUNCER_INSTANCE, "run", 0.0, 1.0, 0.0),
    ("stem_run", "Stem Run", "/graph/drums", "enabled", 0.0, 1.0, 0.0),
    ("stem_run", "Stem Run", "/graph/bass", "enabled", 0.0, 1.0, 0.0),
    ("stem_run", "Stem Run", "/graph/vocals", "enabled", 0.0, 1.0, 0.0),
    ("seek", "Seek", "/graph/click", "seek", 0.0, 100.0, 100.0),
    ("click_loop", "Click Loop", "/graph/click", "loop_start", 0.0, 100.0, 0.0),
    ("stem_seek", "Stem Seek", "/graph/drums", "seek", 0.0, 100.0, 100.0),
    ("stem_seek", "Stem Seek", "/graph/bass", "seek", 0.0, 100.0, 100.0),
    ("stem_seek", "Stem Seek", "/graph/vocals", "seek", 0.0, 100.0, 100.0),
    ("gate_bass", "Gate Bass", "/graph/bass", "volume", 0.0, 100.0, 100.0),
    ("gate_drums", "Gate Drums", "/graph/drums", "volume", 0.0, 100.0, 100.0),
    ("gate_vocals", "Gate Vocals", "/graph/vocals", "volume", 0.0, 100.0, 100.0),
    ("gate_bass", "Gate Bass", ANNOUNCER_INSTANCE, "gate_bass", 0.0, 1.0, 0.0),
    ("gate_drums", "Gate Drums", ANNOUNCER_INSTANCE, "gate_drums", 0.0, 1.0, 0.0),
    ("gate_vocals", "Gate Vocals", ANNOUNCER_INSTANCE, "gate_vocals", 0.0, 1.0, 0.0),
)
REHEARSAL_COUNTIN = {"source": "generated", "repeat": "first-start", "section": "before-section"}
GUARD_SECONDS = 0.25
TOUCHOSC_DEVICE = "system:midi_capture_2;system:midi_playback_2"
TOUCHOSC_PORT = 12101
ACTIVE_JOB_STATUSES = frozenset({"queued", "downloading", "analyzing", "separating", "processing"})
FAILED_JOB_STATUSES = frozenset({"error", "cancelled", "stopped", "unavailable"})
SECTION_KINDS = (
    ("intro", "intro"),
    ("outro", "outro"),
    ("ending", "outro"),
    ("break", "break"),
    ("bridge", "bridge"),
    ("solo", "solo"),
    ("verse", "verse"),
    ("chorus", "chorus"),
    ("interlude", "inst"),
    ("instrumental", "inst"),
    ("inst", "inst"),
)
KIND_COLORS = {
    "intro": "#6c757d",
    "verse": "#3b82f6",
    "chorus": "#f59e0b",
    "bridge": "#8b5cf6",
    "solo": "#ec4899",
    "break": "#ef4444",
    "inst": "#10b981",
    "outro": "#64748b",
    "part": "#14b8a6",
}


class PipelineError(RuntimeError):
    pass


def _opener():
    # The Pi-Stomp and StemDeck are local; never route their requests through a system proxy.
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _request(opener, method, url, data=None, headers=None, timeout=60):
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with opener.open(req, timeout=timeout) as resp:
            return resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()
    except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
        raise PipelineError("cannot reach %s: %s" % (url, getattr(e, "reason", e)))


def _json_request(opener, method, url, payload=None, timeout=60, ok=(200, 201)):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    status, _, body = _request(opener, method, url, data=data, headers=headers, timeout=timeout)
    text = body.decode("utf-8", "replace")
    if status not in ok:
        raise PipelineError("%s %s failed: HTTP %s: %s" % (method, url, status, text[:500]))
    try:
        return json.loads(text)
    except ValueError:
        raise PipelineError("%s %s did not return JSON: %s" % (method, url, text[:300]))


def _utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _song_dir(args):
    song = getattr(args, "song", "").strip()
    if not song:
        raise PipelineError("song name is required")
    base = getattr(args, "songs_dir", None) or DEFAULT_SONGS_DIR
    path = song if os.path.isabs(song) else os.path.join(base, clean_name(song))
    if not os.path.isdir(path):
        raise PipelineError("song folder not found: %s" % path)
    return path


def _state_path(song_dir):
    return os.path.join(song_dir, "practice.json")


# The board rename updates saved state records in place. Snapshot names stay
# untouched because existing presets keep their labels.
_STATE_BOARD_REPLACEMENTS = (
    (LEGACY_STATE_STAGE_NOTE_TEXT, STAGE_NOTE_TEXT),
    (LEGACY_STATE_BAND_NOTE_TEXT, BAND_NOTE_TEXT),
    (LEGACY_STAGE_NOTE_TEXT, STAGE_NOTE_TEXT),
    (LEGACY_BAND_NOTE_TEXT, BAND_NOTE_TEXT),
    (LEGACY_BOARD_BUNDLE, BOARD_BUNDLE),
    (LEGACY_BAND_BUNDLE, BAND_BUNDLE),
    (LEGACY_BAND_BUNDLE_NAME, BAND_BUNDLE_NAME),
    (LEGACY_DESKTOP_BUNDLE_NAME, DESKTOP_BUNDLE_NAME),
    (LEGACY_DESKTOP_TTL_NAME, DESKTOP_STAGE_TTL_NAME),
    (LEGACY_DESKTOP_BAND_BUNDLE_NAME, DESKTOP_BAND_BUNDLE_NAME),
    (LEGACY_DESKTOP_BAND_TTL_NAME, DESKTOP_BAND_TTL_NAME),
    (LEGACY_BAND_BUNDLE_NAME.rsplit(".", 1)[0] + ".ttl", DESKTOP_BAND_TTL_NAME),
    (LEGACY_BOARD_TITLE, BOARD_TITLE),
    (LEGACY_BAND_BOARD_TITLE, BAND_BOARD_TITLE),
)


def _migrate_state_board_refs(state):
    """Rewrite old board titles, bundle names and notes in a state record."""
    if not isinstance(state, dict):
        return False
    changed = False

    def walk(value):
        nonlocal changed
        if isinstance(value, dict):
            for key in list(value):
                value[key] = walk(value[key])
            return value
        if isinstance(value, list):
            for idx, item in enumerate(value):
                value[idx] = walk(item)
            return value
        if isinstance(value, str):
            updated = value
            for old, new in _STATE_BOARD_REPLACEMENTS:
                if old and old in updated:
                    updated = updated.replace(old, new)
            if updated != value:
                changed = True
            return updated
        return value

    walk(state)
    return changed


def _load_state(song_dir):
    path = _state_path(song_dir)
    if not os.path.isfile(path):
        return {"version": PRACTICE_VERSION}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as e:
        raise PipelineError("could not read %s: %s" % (path, e))
    if not isinstance(data, dict):
        raise PipelineError("%s is not a JSON object" % path)
    _migrate_state_board_refs(data)
    return data


def _save_state(song_dir, state):
    state["version"] = PRACTICE_VERSION
    path = _state_path(song_dir)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(state, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, path)


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _stemdeck_base(args):
    return (getattr(args, "stemdeck", None) or STEMDECK_URL).rstrip("/")


def _firefox_profile_roots():
    roots = []
    appdata = os.environ.get("APPDATA")
    if appdata:
        roots.append(os.path.join(appdata, "Mozilla", "Firefox"))
    local = os.environ.get("LOCALAPPDATA")
    if local:
        roots.append(os.path.join(
            local, "Packages", "Mozilla.Firefox_n80bbvh6b1yt2",
            "LocalCache", "Roaming", "Mozilla", "Firefox"))
    home = os.path.expanduser("~")
    roots.append(os.path.join(home, ".mozilla", "firefox"))
    roots.append(os.path.join(home, ".config", "mozilla", "firefox"))
    unique = []
    seen = set()
    for root in roots:
        key = os.path.normcase(os.path.abspath(root))
        if key not in seen:
            seen.add(key)
            unique.append(root)
    return unique


def _sqlite_readonly_uri(path):
    return "file:%s?mode=ro" % urllib.parse.quote(path.replace("\\", "/"), safe="/:")


def _firefox_profile_group_rows(db_path):
    try:
        con = sqlite3.connect(_sqlite_readonly_uri(db_path), uri=True)
        try:
            return con.execute("SELECT path, name FROM Profiles").fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return []


def _find_firefox_profile(profile, roots=None):
    profile = str(profile or "").strip().strip('"').strip("'")
    if not profile:
        return None
    expanded = os.path.expanduser(profile)
    if os.path.isdir(expanded):
        if os.path.isfile(os.path.join(expanded, "cookies.sqlite")):
            return os.path.abspath(expanded)
    if os.path.isabs(expanded):
        return None
    roots = list(roots) if roots is not None else _firefox_profile_roots()
    wanted = profile.lower()
    for root in roots:
        if not os.path.isdir(root):
            continue
        for rel in (profile, os.path.join("Profiles", profile)):
            candidate = os.path.join(root, rel)
            if os.path.isfile(os.path.join(candidate, "cookies.sqlite")):
                return os.path.abspath(candidate)
        ini_path = os.path.join(root, "profiles.ini")
        if os.path.isfile(ini_path):
            parser = configparser.ConfigParser(interpolation=None)
            try:
                parser.read(ini_path, encoding="utf-8")
            except (OSError, configparser.Error):
                parser = None
            if parser is not None:
                for section in parser.sections():
                    if not section.startswith("Profile"):
                        continue
                    name = (parser.get(section, "Name", fallback="") or "").strip()
                    rel_path = (parser.get(section, "Path", fallback="") or "").strip()
                    if not rel_path:
                        continue
                    rel_norm = rel_path.replace("\\", os.sep).replace("/", os.sep)
                    if wanted not in (name.lower(), os.path.basename(rel_norm).lower(), rel_norm.lower()):
                        continue
                    candidate = rel_norm if os.path.isabs(rel_norm) else os.path.join(root, rel_norm)
                    if os.path.isfile(os.path.join(candidate, "cookies.sqlite")):
                        return os.path.abspath(candidate)
        group_dir = os.path.join(root, "Profile Groups")
        if os.path.isdir(group_dir):
            for db_path in sorted(glob.glob(os.path.join(group_dir, "*.sqlite"))):
                for rel_path, name in _firefox_profile_group_rows(db_path):
                    if not isinstance(name, str) or name.strip().lower() != wanted:
                        continue
                    rel_norm = str(rel_path or "").replace("\\", os.sep).replace("/", os.sep)
                    if not rel_norm:
                        continue
                    candidate = rel_norm if os.path.isabs(rel_norm) else os.path.join(root, rel_norm)
                    if os.path.isfile(os.path.join(candidate, "cookies.sqlite")):
                        return os.path.abspath(candidate)
    return None


def _resolve_browser_cookie_spec(spec, roots=None):
    browser, sep, profile = str(spec or "").partition(":")
    if browser.strip().lower() != "firefox" or not sep or not profile.strip():
        return spec, None
    profile_dir = _find_firefox_profile(profile, roots=roots)
    if not profile_dir:
        search_roots = list(roots) if roots is not None else _firefox_profile_roots()
        raise PipelineError(
            "Firefox profile %r was not found under %s; pass --browser firefox:<profile directory>"
            % (profile.strip(), ", ".join(search_roots)))
    return "firefox:" + profile_dir, profile_dir


def _read_cookie_file(path):
    total = 0
    youtube = 0
    values = []
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            line = raw.rstrip("\r\n")
            if not line:
                continue
            if line.startswith("#HttpOnly_"):
                line = line[len("#HttpOnly_"):]
            elif line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) < 7:
                continue
            total += 1
            host = parts[0].lstrip(".").lower()
            if host == "youtube.com" or host.endswith(".youtube.com"):
                youtube += 1
            if len(parts[6]) >= 6:
                values.append(parts[6])
    return total, youtube, values


def _redact_cookie_output(text, values=()):
    cleaned = str(text or "")
    for value in sorted(set(values), key=len, reverse=True):
        if len(value) >= 6:
            cleaned = cleaned.replace(value, "<redacted>")
    lines = []
    for line in cleaned.splitlines():
        if "\t" in line or line.startswith("#HttpOnly_"):
            lines.append("<cookie line redacted>")
        else:
            lines.append(line)
    return "\n".join(lines)


def _refresh_cookies(profile_spec, cookies_path):
    profile_spec = str(profile_spec or DEFAULT_FIREFOX_PROFILE).strip()
    cookies_path = os.path.abspath(os.path.expanduser(str(cookies_path)))
    resolved_spec, resolved_dir = _resolve_browser_cookie_spec(profile_spec)
    if resolved_dir:
        print("Firefox profile %s -> %s" % (profile_spec, resolved_dir))
    else:
        print("Browser profile: %s" % profile_spec)
    parent = os.path.dirname(cookies_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_path = os.path.join(
        parent or ".",
        ".%s.%s.tmp" % (os.path.basename(cookies_path) or "cookies.txt", uuid.uuid4().hex[:10]))
    cmd = [
        "yt-dlp",
        "--cookies-from-browser", resolved_spec,
        "--cookies", tmp_path,
        "--simulate", "--skip-download", "--no-warnings", "--no-progress",
        YTDLP_COOKIE_EXPORT_URL,
    ]
    values = []
    try:
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=120)
        except FileNotFoundError:
            raise PipelineError("yt-dlp was not found on PATH; install yt-dlp to refresh cookies")
        except subprocess.TimeoutExpired:
            raise PipelineError("yt-dlp timed out refreshing cookies from %s" % profile_spec)
        output = (proc.stdout or "") + (proc.stderr or "")
        if os.path.isfile(tmp_path):
            try:
                _total, _youtube, values = _read_cookie_file(tmp_path)
            except OSError:
                values = []
        if proc.returncode != 0:
            tail = _redact_cookie_output(output, values).strip()
            if len(tail) > 500:
                tail = tail[-500:]
            raise PipelineError("yt-dlp could not refresh cookies from %s (exit %s)%s" % (
                profile_spec, proc.returncode, (": " + tail) if tail else ""))
        if not os.path.isfile(tmp_path) or os.path.getsize(tmp_path) == 0:
            tail = _redact_cookie_output(output, values).strip()
            if len(tail) > 500:
                tail = tail[-500:]
            raise PipelineError("yt-dlp wrote no cookies file for %s%s" % (
                profile_spec, (": " + tail) if tail else ""))
        total, youtube, values = _read_cookie_file(tmp_path)
        if total == 0:
            raise PipelineError("yt-dlp exported no cookies from %s" % profile_spec)
        if youtube == 0:
            raise PipelineError(
                "the refreshed cookies from %s contain no youtube.com cookies; sign in to YouTube in that profile and retry"
                % profile_spec)
        backup_path = None
        if os.path.isfile(cookies_path) and os.path.getsize(cookies_path) > 0:
            backup_path = cookies_path + ".bak"
            try:
                shutil.copyfile(cookies_path, backup_path)
            except OSError as e:
                raise PipelineError("could not back up %s to %s: %s" % (cookies_path, backup_path, e))
            print("Backed up previous cookies file to %s" % backup_path)
        try:
            os.replace(tmp_path, cookies_path)
        except OSError as e:
            raise PipelineError("could not replace cookies file %s: %s" % (cookies_path, e))
        print("Refreshed %d cookies (%d youtube.com) into %s" % (total, youtube, cookies_path))
        return {
            "path": cookies_path,
            "profile": profile_spec,
            "resolved_profile": resolved_dir,
            "cookies": total,
            "youtube_cookies": youtube,
            "bytes": os.path.getsize(cookies_path),
            "backup": backup_path,
        }
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def _same_path(left, right):
    if not left or not right:
        return False
    return os.path.normcase(os.path.abspath(str(left))) == os.path.normcase(os.path.abspath(str(right)))


def _get_stemdeck_settings(stemdeck, opener=None):
    settings = _json_request(opener or _opener(), "GET", stemdeck + "/api/settings", timeout=30)
    if not isinstance(settings, dict):
        raise PipelineError("StemDeck settings returned %r" % (settings,))
    return settings


def _set_stemdeck_cookie_file(stemdeck, cookies_path, opener=None, dry_run=False):
    opener = opener or _opener()
    settings = _get_stemdeck_settings(stemdeck, opener)
    configured = settings.get("cookies_file")
    if configured and _same_path(configured, cookies_path):
        print("StemDeck cookies_file already points to %s" % configured)
        return configured
    if dry_run:
        print("dry-run: would set StemDeck cookies_file from %s to %s" % (
            configured or "(empty)", cookies_path))
        return configured
    try:
        updated = _json_request(opener, "POST", stemdeck + "/api/settings",
                                payload={"cookies_file": cookies_path}, timeout=30)
    except PipelineError as e:
        raise PipelineError(
            "StemDeck refused cookies_file %s: %s (the file must be readable inside StemDeck's data folder)"
            % (cookies_path, e))
    actual = updated.get("cookies_file") if isinstance(updated, dict) else None
    if not actual or not _same_path(actual, cookies_path):
        actual = _get_stemdeck_settings(stemdeck, opener).get("cookies_file")
    if not actual or not _same_path(actual, cookies_path):
        raise PipelineError("StemDeck did not persist cookies_file %s (got %r)" % (cookies_path, actual))
    print("StemDeck cookies_file set to %s" % actual)
    return actual


def _pistomp_hosts(args):
    raw = (getattr(args, "pistomp", None) or PISTOMP_URL).strip().rstrip("/")
    if raw.startswith("http://"):
        raw = raw[7:]
    elif raw.startswith("https://"):
        raw = raw[8:]
    raw = raw.split("/", 1)[0]
    hostname = raw.split(":", 1)[0]
    return "http://" + raw, "http://%s:%d" % (hostname, FILE_MANAGER_PORT), hostname


def _get_job(stemdeck, job_id):
    url = "%s/api/jobs/%s" % (stemdeck, urllib.parse.quote(job_id, safe=""))
    try:
        job = _json_request(_opener(), "GET", url, timeout=30)
    except PipelineError as e:
        raise PipelineError("could not read StemDeck job %s: %s" % (job_id, e))
    if not isinstance(job, dict) or not job.get("status"):
        raise PipelineError("StemDeck job %s returned no status" % job_id)
    return job


def _job_stems(job):
    names = []
    for item in job.get("stems") or []:
        name = item.get("name") if isinstance(item, dict) else item
        if isinstance(name, str) and name and name not in names:
            names.append(name)
    selected = job.get("selected_stems")
    if isinstance(selected, list) and selected:
        picked = [s for s in selected if s in names] if names else [s for s in selected if isinstance(s, str)]
        if picked:
            return picked
    return names


def _record_job(state, job, job_id=None):
    job_id = job_id or job.get("job_id") or job.get("id")
    status = job.get("status")
    duration = job.get("duration")
    if duration is not None:
        try:
            duration = float(duration)
        except (TypeError, ValueError):
            duration = None
    split = {
        "job_id": job_id,
        "status": status,
        "title": job.get("title"),
        "duration": duration,
        "bpm": job.get("bpm"),
        "stems": _job_stems(job),
        "selected_stems": job.get("selected_stems"),
        "source_format": job.get("source_format"),
        "updated_utc": _utc_now(),
    }
    state["job_id"] = job_id
    state["job_status"] = status
    state["job_title"] = job.get("title")
    state["split"] = split
    return split


def _wait_job(stemdeck, job_id, timeout, poll, on_status=None):
    deadline = time.time() + max(1.0, float(timeout))
    last_status = None
    while True:
        job = _get_job(stemdeck, job_id)
        status = job.get("status")
        if status != last_status:
            progress = job.get("progress")
            stage = job.get("stage")
            extra = ""
            if isinstance(progress, (int, float)) and status != "done":
                extra += " %.0f%%" % (float(progress) * (100.0 if progress <= 1 else 1.0))
            if stage:
                extra += " (%s)" % stage
            print("StemDeck job %s: %s%s" % (job_id, status, extra))
            last_status = status
            if on_status is not None:
                on_status(job)
        if status == "done":
            return job
        if status in FAILED_JOB_STATUSES:
            detail = job.get("error_detail") or job.get("error") or ""
            raise PipelineError("StemDeck job %s ended with status %s%s" % (
                job_id, status, (": " + str(detail)) if detail else ""))
        if time.time() >= deadline:
            raise PipelineError(
                "timed out waiting for StemDeck job %s (last status %s); rerun split to keep polling"
                % (job_id, status)
            )
        time.sleep(max(0.1, float(poll)))


def _submit_local_job(stemdeck, audio_path):
    basename = os.path.basename(audio_path).replace('"', "_")
    boundary = "----GuitarPipeline" + uuid.uuid4().hex
    with open(audio_path, "rb") as fh:
        content = fh.read()
    body = (
        ("--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"%s\"\r\n"
         "Content-Type: application/octet-stream\r\n\r\n" % (boundary, basename)).encode("utf-8")
        + content
        + ("\r\n--%s--\r\n" % boundary).encode("utf-8")
    )
    status, _, resp = _request(
        _opener(), "POST", stemdeck + "/api/jobs", data=body,
        headers={"Content-Type": "multipart/form-data; boundary=" + boundary}, timeout=600,
    )
    text = resp.decode("utf-8", "replace")
    if status not in (200, 201):
        raise PipelineError("StemDeck upload failed: HTTP %s: %s" % (status, text[:500]))
    try:
        data = json.loads(text)
    except ValueError:
        raise PipelineError("StemDeck upload returned non-JSON: %s" % text[:300])
    job_id = data.get("job_id") or data.get("id")
    if not job_id:
        raise PipelineError("StemDeck upload returned no job id: %s" % text[:300])
    return job_id


def _submit_url_job(stemdeck, url):
    data = _json_request(_opener(), "POST", stemdeck + "/api/jobs", payload={"url": url}, timeout=120)
    job_id = data.get("job_id") or data.get("id")
    if not job_id:
        raise PipelineError("StemDeck URL submit returned no job id: %r" % data)
    return job_id


def cmd_split(args):
    song_dir = _song_dir(args)
    state = _load_state(song_dir)
    stemdeck = _stemdeck_base(args)
    dry = bool(getattr(args, "dry_run", False))
    job_id = getattr(args, "job", None) or state.get("job_id")

    if getattr(args, "cancel", False):
        if not job_id:
            raise PipelineError("no job id recorded in practice.json; pass --job <id> to cancel")
        if dry:
            print("dry-run: would cancel StemDeck job %s" % job_id)
            return
        job = _get_job(stemdeck, job_id)
        status = job.get("status")
        if status == "done" or status in FAILED_JOB_STATUSES:
            print("StemDeck job %s is already %s; no cancel sent." % (job_id, status))
            return
        data = _json_request(
            _opener(), "POST", "%s/api/jobs/%s/cancel" % (stemdeck, urllib.parse.quote(job_id, safe="")),
            payload={}, timeout=30,
        )
        print("Cancel requested for StemDeck job %s: %s" % (job_id, json.dumps(data)[:200]))
        if isinstance(data, dict) and data.get("status"):
            state["job_status"] = data.get("status")
        _save_state(song_dir, state)
        return

    if job_id:
        if dry:
            try:
                job = _get_job(stemdeck, job_id)
                print("dry-run: recorded StemDeck job %s has status %s; a run would reuse it if done or keep polling"
                      % (job_id, job.get("status")))
            except PipelineError as e:
                print("dry-run: could not read recorded StemDeck job %s (%s)" % (job_id, e))
            return
        try:
            job = _get_job(stemdeck, job_id)
        except PipelineError:
            job = None
            if getattr(args, "job", None) or not (getattr(args, "audio", None) or getattr(args, "url", None)):
                raise
        if job is not None:
            status = job.get("status")
            if status == "done":
                _record_job(state, job, job_id)
                _save_state(song_dir, state)
                print("Reusing StemDeck job %s (done): %s" % (job_id, job.get("title") or ""))
                return
            if status in ACTIVE_JOB_STATUSES or status not in FAILED_JOB_STATUSES:
                _record_job(state, job, job_id)
                _save_state(song_dir, state)
                print("Resuming wait on StemDeck job %s (%s)" % (job_id, status))
                def on_status(j):
                    _record_job(state, j, job_id)
                    _save_state(song_dir, state)
                job = _wait_job(stemdeck, job_id, getattr(args, "timeout", 7200), getattr(args, "poll", 2.0), on_status)
                _record_job(state, job, job_id)
                _save_state(song_dir, state)
                print("StemDeck job %s done: %s (%.3f s)" % (
                    job_id, job.get("title") or "", float(job.get("duration") or 0)))
                return
            if getattr(args, "job", None) or not (getattr(args, "audio", None) or getattr(args, "url", None)):
                _record_job(state, job, job_id)
                _save_state(song_dir, state)
                detail = job.get("error_detail") or job.get("error") or ""
                raise PipelineError("recorded StemDeck job %s ended with status %s%s" % (
                    job_id, status, (": " + str(detail)) if detail else ""))

    audio = getattr(args, "audio", None)
    url = getattr(args, "url", None)
    if audio and url:
        raise PipelineError("split takes --audio <file> or --url <url>, not both")
    if not audio and not url:
        raise PipelineError("split needs --audio <file> or --url <url> (or a recorded done job)")
    if audio:
        if not os.path.isfile(audio):
            raise PipelineError("audio file not found: %s" % audio)
        if dry:
            print("dry-run: would upload %s to StemDeck and poll job state" % audio)
            return
        job_id = _submit_local_job(stemdeck, audio)
        print("Uploaded %s as StemDeck job %s" % (os.path.basename(audio), job_id))
    else:
        if dry:
            print("dry-run: would submit URL %s to StemDeck and poll job state" % url)
            return
        job_id = _submit_url_job(stemdeck, url)
        print("Submitted URL as StemDeck job %s" % job_id)

    state["job_id"] = job_id
    state["job_status"] = "queued"
    _save_state(song_dir, state)

    def on_status(job):
        _record_job(state, job, job_id)
        _save_state(song_dir, state)

    job = _wait_job(stemdeck, job_id, getattr(args, "timeout", 7200), getattr(args, "poll", 2.0), on_status)
    _record_job(state, job, job_id)
    _save_state(song_dir, state)
    print("StemDeck job %s done: %s (%.3f s)" % (job_id, job.get("title") or "", float(job.get("duration") or 0)))


_NAME_HEADERS = (
    "name", "section", "part", "label", "section name", "song section",
)
_MEASURE_HEADERS = (
    "measures", "measure", "bars", "bar", "bar count", "measure count",
    "count", "# measures", "#measures", "# bars", "#bars",
)
_TOTAL_LABELS = ("total", "totals", "sum")


def _name_header_index(keys):
    for i, key in enumerate(keys):
        if key in _NAME_HEADERS or key.startswith("section name"):
            return i
    return None


def _measure_header_index(keys):
    for i, key in enumerate(keys):
        if key in _MEASURE_HEADERS or "measure" in key:
            return i
    return None


def _parse_section_rows(rows, require_header=False, source="sections table"):
    rows = [list(row) for row in rows]
    header_at = None
    name_idx = None
    measure_idx = None
    for idx, cells in enumerate(rows):
        keys = [str(c if c is not None else "").strip().lower() for c in cells]
        ni = _name_header_index(keys)
        mi = _measure_header_index(keys)
        if ni is not None and mi is not None and ni != mi:
            header_at, name_idx, measure_idx = idx, ni, mi
            break
    headerless = header_at is None
    if headerless:
        if require_header:
            raise PipelineError("%s needs a header row with Section and Bars columns" % source)
        name_idx, measure_idx = 0, 1
        data_rows = list(enumerate(rows, 1))
    else:
        data_rows = [(i + 1, row) for i, row in enumerate(rows) if i > header_at]
    parsed = []
    seen = {}
    for lineno, cells in data_rows:
        if not any(str(c if c is not None else "").strip() for c in cells):
            continue
        low = [str(c if c is not None else "").strip().lower() for c in cells]
        if low and all((not c) or re.fullmatch(r":?-{2,}:?", c) for c in low):
            continue
        if name_idx >= len(cells) or measure_idx >= len(cells):
            if headerless:
                continue
            name = ""
            mtext = ""
        else:
            name = str(cells[name_idx] if cells[name_idx] is not None else "").strip()
            mtext = str(cells[measure_idx] if cells[measure_idx] is not None else "").strip()
        if headerless and (not name or not mtext):
            # A title line before a headerless table has no integer measure.
            if not parsed:
                continue
        if not name or not mtext:
            continue
        label_key = re.sub(r"[^a-z0-9]", "", name.lower())
        if label_key in _TOTAL_LABELS:
            continue
        if not re.fullmatch(r"\d+", mtext):
            raise PipelineError("%s line %d measures %r is not an integer" % (source, lineno, mtext))
        measures = int(mtext)
        if measures <= 0:
            raise PipelineError("%s line %d measures must be positive" % (source, lineno))
        key = name.casefold()
        if key in seen:
            raise PipelineError("%s has duplicate section name %r at rows %d and %d" % (
                source, name, seen[key], lineno))
        seen[key] = lineno
        parsed.append((name, measures))
    if not parsed:
        raise PipelineError("%s has no Name and integer measures rows" % source)
    return parsed


def _parse_section_table(text, require_header=False):
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        raise PipelineError("sections table is empty")
    first = lines[0]
    if "\t" in first:
        delim = "\t"
    elif "|" in first:
        delim = "|"
    elif "," in first:
        delim = ","
    else:
        raise PipelineError("sections table needs tab, comma or pipe columns")
    table_rows = []
    for lineno, raw in enumerate(lines, 1):
        line = raw
        if delim == "|":
            line = line.strip()
            if line.startswith("|"):
                line = line[1:]
            if line.endswith("|"):
                line = line[:-1]
        try:
            cells = [c.strip() for c in next(csv.reader([line], delimiter=delim))]
        except Exception as e:
            raise PipelineError("sections table line %d cannot be parsed: %s" % (lineno, e))
        table_rows.append(cells)
    return _parse_section_rows(table_rows, require_header=require_header)


def _bar_grid(beats_doc, duration):
    beats = beats_doc.get("beats")
    marks = beats_doc.get("bars") or []
    if not isinstance(beats, list) or not beats:
        raise PipelineError("StemDeck beat grid has no beats")
    if not isinstance(marks, list) or not marks:
        raise PipelineError("StemDeck beat grid has no bar marks")
    by_beat = {}
    collapsed = 0
    for mark in marks:
        try:
            start = int(mark["beat"])
            meter = int(mark["beats_per_bar"])
        except (KeyError, TypeError, ValueError):
            raise PipelineError("StemDeck bar mark is malformed: %r" % (mark,))
        if start < 0 or start >= len(beats) or meter < 1:
            raise PipelineError("StemDeck bar mark is out of range: %r" % (mark,))
        if start in by_beat:
            collapsed += 1
        # StemDeck's barLengthAt keeps the last mark at a shared beat.
        by_beat[start] = meter
    clean_marks = sorted(by_beat.items())
    bar_starts = []
    for i, (start, meter) in enumerate(clean_marks):
        end = clean_marks[i + 1][0] if i + 1 < len(clean_marks) else len(beats)
        if end <= start:
            raise PipelineError("StemDeck bar marks overlap at beat %d" % start)
        for idx in range(start, end, meter):
            bar_starts.append(idx)
    if not bar_starts:
        raise PipelineError("StemDeck beat grid produced no bars")
    last_start = bar_starts[-1]
    last_meter = clean_marks[-1][1]
    available = len(beats) - last_start
    partial = available < last_meter
    dur = beats_doc.get("duration")
    try:
        dur = float(dur) if dur is not None else 0.0
    except (TypeError, ValueError):
        dur = 0.0
    if not dur:
        dur = float(duration or 0.0)
    if dur <= 0:
        raise PipelineError("StemDeck returned no track duration")
    return {
        "beats": beats,
        "bar_starts": bar_starts,
        "pickup_beats": clean_marks[0][0],
        "partial_beats": available if partial else 0,
        "partial_meter": last_meter if partial else 0,
        "full_bars": len(bar_starts) - (1 if partial else 0),
        "grid_bars": len(bar_starts),
        "duration": dur,
        "collapsed_marks": collapsed,
        "regions": [{"beat": s, "beats_per_bar": m} for s, m in clean_marks],
    }


def _grid_summary(grid):
    if grid["partial_beats"]:
        tail = "final partial bar %d/%d beats" % (grid["partial_beats"], grid["partial_meter"])
    else:
        tail = "no partial final bar"
    return "%d bar starts (%d full bars + %s), pickup %d beats, duration %.3f s" % (
        grid["grid_bars"], grid["full_bars"], tail, grid["pickup_beats"], grid["duration"])


def _section_boundaries_preview(rows, grid):
    beats = grid["beats"]
    starts = grid["bar_starts"]
    out = []
    cum = 0
    for i, (_, count) in enumerate(rows[:-1]):
        cum += count
        next_name = rows[i + 1][0]
        if cum < len(starts):
            idx = starts[cum]
            out.append("after %d measures -> bar %d at %.3f s (next: %s)" % (cum, cum + 1, round(float(beats[idx]), 3), next_name))
        else:
            out.append("after %d measures -> past bar %d (next: %s)" % (cum, len(starts), next_name))
        if len(out) >= 5:
            break
    return out


def _infer_section_kind(name):
    low = name.lower()
    for needle, kind in SECTION_KINDS:
        if needle in low:
            return kind
    return "part"


def _sections_match(a, b):
    if len(a) != len(b):
        return False
    for x, y in zip(a, b):
        for key in ("id", "name", "start", "end", "color", "kind", "locked"):
            xv, yv = x.get(key), y.get(key)
            if key in ("start", "end"):
                try:
                    if abs(float(xv) - float(yv)) > 0.0005:
                        return False
                except (TypeError, ValueError):
                    return False
            elif xv != yv:
                return False
    return True


DEFAULT_SHEET_CONFIG = os.path.join(os.path.expanduser("~"), "Music", "GuitarPipeline", "sheet.json")
SHEETS_API_BASE = "https://sheets.googleapis.com/v4"
GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token"
SHEETS_READ_SCOPE = "https://www.googleapis.com/auth/spreadsheets.readonly"
SHEETS_WRITE_SCOPE = "https://www.googleapis.com/auth/spreadsheets"

_COVER_ALIASES = {
    "artist": ("artist",),
    "song": ("song", "title"),
    "documented_bpm": ("documented bpm", "bpm", "documented tempo"),
    "method_app_link": ("method app link", "method app", "method link", "method app url"),
    "source_link": ("source link", "source", "source url", "youtube link", "audio link"),
    "song_map_tab": ("song map tab", "map tab", "song tab"),
    "stemdeck_job": ("stemdeck job", "job", "job id"),
    "notes": ("notes", "note"),
}


def _spreadsheet_id(value):
    value = (value or "").strip()
    if not value:
        raise PipelineError("Google Sheet spreadsheet id or URL is empty")
    m = re.search(r"/spreadsheets/d/([A-Za-z0-9_-]+)", value)
    return m.group(1) if m else value


def _load_sheet_config(config_path=None, sheet=None, key=None):
    path = config_path or os.environ.get("GUITAR_PIPELINE_SHEET_CONFIG") or DEFAULT_SHEET_CONFIG
    data = {}
    if path and os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError) as e:
            raise PipelineError("cannot read Sheet config %s: %s" % (path, e))
        if not isinstance(data, dict):
            raise PipelineError("Sheet config %s is not a JSON object" % path)
    elif config_path:
        raise PipelineError("Sheet config not found: %s" % path)
    spreadsheet = sheet or data.get("spreadsheet") or data.get("spreadsheet_id") or data.get("sheet")
    if not spreadsheet:
        raise PipelineError("No Google Sheet configured: set spreadsheet in %s or pass --sheet" % path)
    key_file = key or data.get("key_file") or data.get("service_account_key") or data.get("credentials")
    if not key_file:
        raise PipelineError("No service-account key configured: set key_file in %s or pass --sheet-key" % path)
    key_file = os.path.abspath(os.path.expanduser(key_file))
    if not os.path.isfile(key_file):
        raise PipelineError("Service-account key file not found: %s" % key_file)
    return {
        "config_path": path,
        "spreadsheet_id": _spreadsheet_id(spreadsheet),
        "cover_tab": data.get("cover_tab") or data.get("cover") or "Cover",
        "key_file": key_file,
    }


def _b64url(data):
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _pem_to_der(pem):
    text = (pem or "").strip()
    m = re.search(r"-----BEGIN ([A-Z ]+)-----(.*?)-----END \1-----", text, re.S)
    if not m:
        raise PipelineError("service-account key is not a PEM private key")
    try:
        return m.group(1), base64.b64decode(re.sub(r"\s+", "", m.group(2)))
    except Exception:
        raise PipelineError("service-account private key could not be decoded")


def _der_tlv(buf, idx):
    if idx + 2 > len(buf):
        raise PipelineError("service-account private key is malformed")
    tag = buf[idx]
    idx += 1
    length = buf[idx]
    idx += 1
    if length & 0x80:
        count = length & 0x7F
        length = int.from_bytes(buf[idx:idx + count], "big")
        idx += count
    if idx + length > len(buf):
        raise PipelineError("service-account private key is malformed")
    return tag, buf[idx:idx + length], idx + length


def _rsa_key_numbers(pem):
    label, der = _pem_to_der(pem)
    if label == "PRIVATE KEY":
        tag, seq, _ = _der_tlv(der, 0)
        if tag != 0x30:
            raise PipelineError("service-account private key is malformed")
        children = []
        idx = 0
        while idx < len(seq):
            t, value, idx = _der_tlv(seq, idx)
            children.append((t, value))
        octets = [value for t, value in children if t == 0x04]
        if not octets:
            raise PipelineError("service-account private key is malformed")
        tag, rsa_seq, _ = _der_tlv(octets[0], 0)
        if tag != 0x30:
            raise PipelineError("service-account private key is not RSA")
    elif label == "RSA PRIVATE KEY":
        tag, rsa_seq, _ = _der_tlv(der, 0)
        if tag != 0x30:
            raise PipelineError("service-account private key is not RSA")
    else:
        raise PipelineError("service-account private key type %s is not supported" % label)
    ints = []
    idx = 0
    while idx < len(rsa_seq):
        t, value, idx = _der_tlv(rsa_seq, idx)
        if t != 0x02:
            break
        ints.append(int.from_bytes(value, "big"))
    if len(ints) < 3:
        raise PipelineError("service-account private key is not an RSA private key")
    return ints[1], ints[2], ints[3] if len(ints) > 3 else None


def _rsa_sign_sha256(pem, message):
    n, _e, d = _rsa_key_numbers(pem)
    if d is None:
        raise PipelineError("service-account private key is not an RSA private key")
    key_size = (n.bit_length() + 7) // 8
    digest_info = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(message).digest()
    padding = b"\xff" * (key_size - len(digest_info) - 3)
    encoded = b"\x00\x01" + padding + b"\x00" + digest_info
    value = pow(int.from_bytes(encoded, "big"), d, n)
    return value.to_bytes(key_size, "big")


def _service_account_token(key_doc, scope, opener, token_uri=GOOGLE_TOKEN_URI, now=None):
    email = key_doc.get("client_email")
    pem = key_doc.get("private_key")
    if not email or not pem:
        raise PipelineError("service-account key JSON needs client_email and private_key")
    issued = int(now if now is not None else time.time())
    header = _b64url(json.dumps({"alg": "RS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8"))
    claims = _b64url(json.dumps({
        "iss": email, "scope": scope, "aud": token_uri,
        "iat": issued, "exp": issued + 3600,
    }, separators=(",", ":")).encode("utf-8"))
    signing_input = (header + "." + claims).encode("ascii")
    signature = _rsa_sign_sha256(pem, signing_input)
    assertion = header + "." + claims + "." + _b64url(signature)
    body = urllib.parse.urlencode({
        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
        "assertion": assertion,
    }).encode("utf-8")
    status, _headers, raw = _request(
        opener, "POST", token_uri, data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=30)
    if status != 200:
        raise PipelineError("Google token request failed: HTTP %s" % status)
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        raise PipelineError("Google token response was not JSON")
    token = data.get("access_token")
    if not token:
        raise PipelineError("Google token response had no access_token")
    expires = int(data.get("expires_in") or 3600)
    return token, issued + expires


class SheetsClient:
    def __init__(self, config, opener=None, api_base=None, token_uri=None, scope=None):
        self.spreadsheet_id = config["spreadsheet_id"]
        self.key_file = config["key_file"]
        self.opener = opener or _opener()
        self.api_base = (api_base or SHEETS_API_BASE).rstrip("/")
        self.token_uri = token_uri or GOOGLE_TOKEN_URI
        self.scope = scope or SHEETS_WRITE_SCOPE
        self._token = None
        self._token_expiry = 0.0
        self._key_doc = None

    def _key(self):
        if self._key_doc is None:
            try:
                with open(self.key_file, "r", encoding="utf-8") as fh:
                    self._key_doc = json.load(fh)
            except (OSError, ValueError) as e:
                raise PipelineError("cannot read service-account key file: %s" % e)
        return self._key_doc

    def access_token(self):
        now = time.time()
        if self._token and now < self._token_expiry - 60:
            return self._token
        token, expiry = _service_account_token(self._key(), self.scope, self.opener, self.token_uri)
        self._token = token
        self._token_expiry = expiry
        return token

    def _api(self, method, path, body=None, params=None):
        url = self.api_base + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        headers = {"Authorization": "Bearer " + self.access_token(), "Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        status, _headers, raw = _request(self.opener, method, url, data=data, headers=headers, timeout=60)
        text = raw.decode("utf-8", "replace")
        if status == 403:
            raise PipelineError("Google Sheet access denied (HTTP 403); share the Sheet with the service account")
        if status == 404:
            raise PipelineError("Google Sheet resource not found (HTTP 404)")
        if status not in (200, 201):
            raise PipelineError("Google Sheets API %s failed: HTTP %s" % (method, status))
        try:
            return json.loads(text) if text.strip() else {}
        except ValueError:
            raise PipelineError("Google Sheets API returned non-JSON")

    def tab_titles(self):
        quoted = urllib.parse.quote(self.spreadsheet_id, safe="")
        data = self._api("GET", "/spreadsheets/%s" % quoted,
                         params={"fields": "sheets.properties.title"})
        return [s.get("properties", {}).get("title") for s in data.get("sheets", [])
                if s.get("properties", {}).get("title")]

    def get_values(self, a1_range, render="FORMATTED_VALUE"):
        quoted = urllib.parse.quote(self.spreadsheet_id, safe="")
        path = "/spreadsheets/%s/values/%s" % (quoted, urllib.parse.quote(a1_range, safe=""))
        try:
            data = self._api("GET", path, params={"valueRenderOption": render})
        except PipelineError as e:
            raise PipelineError("cannot read Sheet range %s: %s" % (a1_range, e))
        return data.get("values") or []

    def batch_get(self, ranges, render="FORMATTED_VALUE"):
        quoted = urllib.parse.quote(self.spreadsheet_id, safe="")
        params = [("ranges", r) for r in ranges] + [("valueRenderOption", render)]
        data = self._api("GET", "/spreadsheets/%s/values:batchGet" % quoted, params=params)
        out = {}
        for item in data.get("valueRanges", []):
            out[item.get("range")] = item.get("values") or []
        return out

    def append_values(self, a1_range, values):
        quoted = urllib.parse.quote(self.spreadsheet_id, safe="")
        path = "/spreadsheets/%s/values/%s:append" % (quoted, urllib.parse.quote(a1_range, safe=""))
        return self._api("POST", path, body={"values": values},
                         params={"valueInputOption": "USER_ENTERED", "insertDataOption": "INSERT_ROWS"})

    def update_values(self, a1_range, values):
        quoted = urllib.parse.quote(self.spreadsheet_id, safe="")
        path = "/spreadsheets/%s/values/%s" % (quoted, urllib.parse.quote(a1_range, safe=""))
        return self._api("PUT", path, body={"values": values},
                         params={"valueInputOption": "USER_ENTERED"})

    def add_sheet(self, title):
        quoted = urllib.parse.quote(self.spreadsheet_id, safe="")
        return self._api("POST", "/spreadsheets/%s:batchUpdate" % quoted,
                         body={"requests": [{"addSheet": {"properties": {"title": title}}}]})


def _quote_tab(tab):
    return "'%s'" % str(tab).replace("'", "''")


def _col_letter(index):
    letters = ""
    n = index + 1
    while n:
        n, rem = divmod(n - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def _header_key(value):
    return re.sub(r"\s+", " ", str(value if value is not None else "").strip().lower())


def _hyperlink_url(formula):
    if not isinstance(formula, str):
        return None
    text = formula.strip()
    if text.startswith("="):
        text = text[1:].strip()
    m = re.match(r'HYPERLINK\s*\(\s*"((?:[^"]|"")*)"', text, re.I)
    if m:
        return m.group(1).replace('""', '"')
    return None


def _cell_value(row, index):
    if index is None or index >= len(row) or row[index] is None:
        return ""
    return str(row[index]).strip()


def _find_header(rows, required):
    for idx, row in enumerate(rows):
        keys = {_header_key(c): j for j, c in enumerate(row)}
        if all(name in keys for name in required):
            return idx, keys
    return None, None


def _cover_rows(client, cover_tab):
    titles = client.tab_titles()
    if cover_tab not in titles:
        raise PipelineError("Sheet tab %r not found; tabs: %s" % (cover_tab, ", ".join(titles)))
    rng = "%s!A1:Z1000" % _quote_tab(cover_tab)
    formatted = client.get_values(rng, "FORMATTED_VALUE")
    try:
        formulas = client.get_values(rng, "FORMULA")
    except PipelineError:
        formulas = []
    header_at, keys = _find_header(formatted, ("artist", "song"))
    if header_at is None:
        header_at, keys = _find_header(formatted, ("artist", "title"))
    if header_at is None:
        raise PipelineError("Sheet tab %r needs Artist and Song header columns" % cover_tab)
    cols = {}
    for field, aliases in _COVER_ALIASES.items():
        cols[field] = next((keys[a] for a in aliases if a in keys), None)
    out = []
    for idx in range(header_at + 1, len(formatted)):
        row = formatted[idx]
        if not any(str(c if c is not None else "").strip() for c in row):
            continue
        artist = _cell_value(row, cols.get("artist"))
        song = _cell_value(row, cols.get("song"))
        if not artist and not song:
            continue
        entry = {
            "artist": artist,
            "song": song,
            "title": "%s - %s" % (artist, song) if artist and song else (artist or song),
            "documented_bpm": _cell_value(row, cols.get("documented_bpm")),
            "method_app_link": _cell_value(row, cols.get("method_app_link")),
            "source_link": _cell_value(row, cols.get("source_link")),
            "song_map_tab": _cell_value(row, cols.get("song_map_tab")),
            "stemdeck_job": _cell_value(row, cols.get("stemdeck_job")),
            "notes": _cell_value(row, cols.get("notes")),
            "sheet_row": idx + 1,
        }
        frow = formulas[idx] if idx < len(formulas) else []
        for field in ("method_app_link", "source_link"):
            col = cols.get(field)
            if col is not None and col < len(frow):
                url = _hyperlink_url(frow[col])
                if url:
                    entry[field] = url
        out.append(entry)
    return out


def _resolve_cover_row(rows, song_spec):
    spec = str(song_spec or "").strip()
    if not spec:
        raise PipelineError("song name is required to resolve a Cover row")
    target = spec.casefold()
    matches = [r for r in rows if r.get("title", "").strip().casefold() == target]
    if not matches and " - " in spec:
        artist, song = spec.split(" - ", 1)
        a, s = artist.strip().casefold(), song.strip().casefold()
        matches = [r for r in rows
                   if r.get("artist", "").strip().casefold() == a
                   and r.get("song", "").strip().casefold() == s]
    if not matches:
        candidates = "; ".join("row %d: %s" % (r.get("sheet_row", 0), r.get("title", "")) for r in rows)
        raise PipelineError("No cover row found for %r%s" % (spec, "; rows: " + candidates if candidates else ""))
    if len(matches) > 1:
        candidates = "; ".join("row %d: %s" % (r.get("sheet_row", 0), r.get("title", "")) for r in matches)
        raise PipelineError("Several cover rows match %r: %s" % (spec, candidates))
    return matches[0]


def _read_map_tab_rows(client, tab, titles=None):
    titles = titles if titles is not None else client.tab_titles()
    if tab not in titles:
        raise PipelineError("Sheet tab %r not found; tabs: %s" % (tab, ", ".join(titles)))
    rng = "%s!A1:Z1000" % _quote_tab(tab)
    values = client.get_values(rng, "FORMATTED_VALUE")
    return _parse_section_rows(values, require_header=True, source="Sheet tab %r" % tab)


def _section_rows_sha256(rows):
    payload = json.dumps([[name, count] for name, count in rows], ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _cover_sha256(row):
    payload = json.dumps({k: row.get(k, "") for k in (
        "artist", "song", "documented_bpm", "method_app_link", "source_link",
        "song_map_tab", "stemdeck_job", "notes")}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _cover_meta(row):
    return {k: row.get(k, "") for k in (
        "artist", "song", "documented_bpm", "method_app_link", "source_link",
        "song_map_tab", "stemdeck_job", "notes")}


def _patch_sections(stemdeck, job_id, sections):
    url = "%s/api/jobs/%s/sections" % (stemdeck, urllib.parse.quote(job_id, safe=""))
    return _json_request(_opener(), "PATCH", url, payload={"sections": sections}, timeout=60)


def cmd_sections(args):
    if getattr(args, "from_sheet", False) and getattr(args, "from_stemdeck", False):
        raise PipelineError("use either --from-sheet or --from-stemdeck, not both")
    if getattr(args, "from_stemdeck", False):
        _sections_from_stemdeck(args)
        return
    song_dir = _song_dir(args)
    state = _load_state(song_dir)
    stemdeck = _stemdeck_base(args)
    dry = bool(getattr(args, "dry_run", False))
    job_id = getattr(args, "job", None) or state.get("job_id")
    if not job_id:
        raise PipelineError("no job id in practice.json; run split first or pass --job <id>")
    sheet_meta = None
    cover = None
    if getattr(args, "from_sheet", False):
        config = _load_sheet_config(
            getattr(args, "sheet_config", None), getattr(args, "sheet", None), getattr(args, "sheet_key", None))
        client = SheetsClient(config)
        cover = _resolve_cover_row(_cover_rows(client, config["cover_tab"]), getattr(args, "song", ""))
        tab = (cover.get("song_map_tab") or "").strip()
        if not tab:
            raise PipelineError("Cover row for %r has no Song map tab" % cover["title"])
        rows = _read_map_tab_rows(client, tab)
        table_label = "Sheet tab %r" % tab
        table_sha = _section_rows_sha256(rows)
        table_path = None
        sheet_meta = {
            "spreadsheet": config["spreadsheet_id"],
            "cover_tab": config["cover_tab"],
            "tab": tab,
            "cover": _cover_meta(cover),
            "rows_sha256": table_sha,
        }
    else:
        table_arg = getattr(args, "table", None) or "sections.txt"
        table_path = table_arg if os.path.isabs(table_arg) else os.path.join(song_dir, table_arg)
        if not os.path.isfile(table_path):
            raise PipelineError("sections table not found: %s" % table_path)
        with open(table_path, "r", encoding="utf-8-sig") as fh:
            table_text = fh.read()
        table_sha = hashlib.sha256(table_text.encode("utf-8")).hexdigest()
        rows = _parse_section_table(table_text)
        table_label = table_path

    job = _get_job(stemdeck, job_id)
    if job.get("status") != "done":
        raise PipelineError("StemDeck job %s is %s; sections need a done job" % (job_id, job.get("status")))
    beats_doc = _json_request(
        _opener(), "GET", "%s/api/jobs/%s/beats" % (stemdeck, urllib.parse.quote(job_id, safe="")),
        timeout=30,
    )
    grid = _bar_grid(beats_doc, job.get("duration"))
    total = sum(count for _, count in rows)
    preview = _section_boundaries_preview(rows, grid)
    print("Section table: %s (%d sections, %d measures, sha256 %s)" % (
        table_label, len(rows), total, table_sha))
    if sheet_meta:
        print("Cover row: %s (row %d); documented bpm %s; StemDeck bpm %s; map tab %r" % (
            cover["title"], cover.get("sheet_row", 0), cover.get("documented_bpm") or "(blank)",
            job.get("bpm") if job.get("bpm") is not None else "(unknown)", sheet_meta["tab"]))
    print("Grid: " + _grid_summary(grid))
    if grid.get("collapsed_marks"):
        print("Grid duplicate bar marks collapsed: %d (kept the later mark at each shared beat)"
              % grid["collapsed_marks"])
    if total == grid["grid_bars"]:
        if grid["partial_beats"]:
            recon = "matched: table counts the final partial bar as bar %d" % grid["grid_bars"]
        else:
            recon = "matched: %d full bars" % grid["grid_bars"]
    elif grid["partial_beats"] and total == grid["full_bars"]:
        recon = "matched: table counts %d full bars; final partial bar (%d/%d beats) folds into the last section" % (
            grid["full_bars"], grid["partial_beats"], grid["partial_meter"])
    else:
        msg = (
            "Section table does not reconcile: table has %d measures in %d sections; grid has %s. "
            "First boundaries: %s. No PATCH sent."
            % (total, len(rows), _grid_summary(grid), "; ".join(preview) if preview else "none (one section)")
        )
        raise PipelineError(msg)
    print("Reconciliation: " + recon)

    starts = [0.0]
    cum = 0
    for i, (name, count) in enumerate(rows):
        if i < len(rows) - 1:
            cum += count
            if cum >= len(grid["bar_starts"]):
                raise PipelineError("section %r ends past the bar grid" % name)
            starts.append(round(float(grid["beats"][grid["bar_starts"][cum]]), 3))
    ends = starts[1:] + [round(grid["duration"], 3)]
    sections = []
    for i, (name, count) in enumerate(rows):
        kind = _infer_section_kind(name)
        sections.append({
            "id": "sec-%02d" % (i + 1),
            "name": name.strip()[:64] or "Section",
            "start": round(starts[i], 3),
            "end": round(ends[i], 3),
            "color": KIND_COLORS[kind],
            "kind": kind,
            "locked": True,
        })
    for item in preview:
        print("  " + item)
    print("Sections: %d (%.3f s to %.3f s)" % (len(sections), sections[0]["start"], sections[-1]["end"]))

    current_sections = job.get("sections") if isinstance(job.get("sections"), list) else []
    same = job.get("sections_source") == "manual" and _sections_match(current_sections, sections)
    if dry:
        if same:
            print("dry-run: saved manual sections already match; no PATCH needed")
        else:
            print("dry-run: would PATCH %d sections to StemDeck job %s" % (len(sections), job_id))
        return

    if same:
        print("Saved sections already match; no PATCH sent.")
    else:
        resp = _patch_sections(stemdeck, job_id, sections)
        if resp.get("sections_source") != "manual":
            raise PipelineError("StemDeck PATCH did not report sections_source: manual (%r)" % resp)
        returned = resp.get("sections")
        if not isinstance(returned, list) or not _sections_match(returned, sections):
            raise PipelineError("StemDeck PATCH response sections differ from the table (%r)" % (returned,))
        verified_job = _get_job(stemdeck, job_id)
        saved = verified_job.get("sections") if isinstance(verified_job.get("sections"), list) else []
        if verified_job.get("sections_source") != "manual" or not _sections_match(saved, sections):
            raise PipelineError("StemDeck job %s did not persist the manual sections" % job_id)
        print("Patched StemDeck job %s: sections_source=manual, %d sections" % (job_id, len(sections)))

    sections_doc = {
        "job_id": job_id,
        "source": "sheet" if sheet_meta else "table",
        "table": ("Sheet tab %r" % sheet_meta["tab"]) if sheet_meta else (
            os.path.relpath(table_path, song_dir).replace(os.sep, "/")
            if os.path.abspath(table_path).startswith(os.path.abspath(song_dir) + os.sep) else table_path),
        "table_sha256": table_sha,
        "measures": total,
        "grid": {
            "bars": grid["grid_bars"],
            "full_bars": grid["full_bars"],
            "partial_beats": grid["partial_beats"],
            "partial_meter": grid["partial_meter"],
            "pickup_beats": grid["pickup_beats"],
            "duration": grid["duration"],
            "regions": grid["regions"],
        },
        "reconciliation": recon,
        "sections_source": "manual",
        "sections": sections,
        "updated_utc": _utc_now(),
    }
    if sheet_meta:
        sections_doc["sheet"] = sheet_meta
    with open(os.path.join(song_dir, "sections.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(sections_doc, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    state["sections"] = {
        "job_id": job_id,
        "table_sha256": table_sha,
        "measures": total,
        "grid_bars": grid["grid_bars"],
        "full_bars": grid["full_bars"],
        "partial_beats": grid["partial_beats"],
        "sections_source": "manual",
        "sections_file": "sections.json",
        "sections": len(sections),
        "boundaries": [
            {"after_measures": sum(c for _, c in rows[:i]), "start": sections[i]["start"], "name": sections[i]["name"]}
            for i in range(1, len(sections))
        ],
        "updated_utc": _utc_now(),
    }
    if sheet_meta:
        state["sections"]["source"] = "sheet"
        state["sections"]["sheet_tab"] = sheet_meta["tab"]
        state["sections"]["rows_sha256"] = table_sha
        state["sheet"] = {
            "spreadsheet": sheet_meta["spreadsheet"],
            "cover_tab": sheet_meta["cover_tab"],
            "map_tab": sheet_meta["tab"],
            "rows_sha256": table_sha,
            "cover_sha256": _cover_sha256(cover),
            "documented_bpm": cover.get("documented_bpm", ""),
            "method_app_link": cover.get("method_app_link", ""),
            "source_link": cover.get("source_link", ""),
            "cover_row": cover.get("sheet_row"),
        }
        state["cover"] = _cover_meta(cover)
    _save_state(song_dir, state)


def _sections_from_stemdeck(args):
    song_dir = _song_dir(args)
    state = _load_state(song_dir)
    stemdeck = _stemdeck_base(args)
    dry = bool(getattr(args, "dry_run", False))
    allow_auto = bool(getattr(args, "allow_auto", False))
    exact = bool(getattr(args, "exact", False))
    job_id = getattr(args, "job", None) or state.get("job_id")
    if not job_id:
        raise PipelineError("no job id in practice.json; run split first or pass --job <id>")
    job = _get_job(stemdeck, job_id)
    if job.get("status") != "done":
        raise PipelineError("StemDeck job %s is %s; read-back needs a done job" % (job_id, job.get("status")))
    source = job.get("sections_source")
    if source != "manual" and not allow_auto:
        raise PipelineError(
            "StemDeck job %s sections_source is %r; save the reviewed ribbon as manual or pass --allow-auto"
            % (job_id, source))
    raw_sections = job.get("sections")
    if not isinstance(raw_sections, list) or not raw_sections:
        raise PipelineError("StemDeck job %s has no sections to read back" % job_id)
    beats_doc = _json_request(
        _opener(), "GET", "%s/api/jobs/%s/beats" % (stemdeck, urllib.parse.quote(job_id, safe="")),
        timeout=30,
    )
    grid = _bar_grid(beats_doc, job.get("duration"))
    duration = float(grid["duration"])
    bar_times = [float(grid["beats"][idx]) for idx in grid["bar_starts"]]
    seen = {}
    validated = []
    previous_end = None
    for idx, sec in enumerate(raw_sections):
        if not isinstance(sec, dict):
            raise PipelineError("StemDeck section %d is malformed" % (idx + 1))
        name = str(sec.get("name") or "").strip()
        if not name:
            raise PipelineError("StemDeck section %d has an empty name" % (idx + 1))
        key = name.casefold()
        if key in seen:
            raise PipelineError("StemDeck sections have duplicate name %r at %d and %d" % (
                name, seen[key], idx + 1))
        seen[key] = idx + 1
        try:
            start = float(sec.get("start"))
            end = float(sec.get("end"))
        except (TypeError, ValueError):
            raise PipelineError("StemDeck section %r has non-numeric times" % name)
        if not (math.isfinite(start) and math.isfinite(end)):
            raise PipelineError("StemDeck section %r has non-finite times" % name)
        if start < 0 or end <= start or end > duration + 0.001:
            raise PipelineError("StemDeck section %r has an invalid range (%.3f to %.3f s; track %.3f s)" % (
                name, start, end, duration))
        if previous_end is not None and start < previous_end - 0.001:
            raise PipelineError("StemDeck section %r overlaps the previous section" % name)
        previous_end = end
        validated.append((name, start, end, sec))

    shifts = []
    out_sections = []
    bars_list = []
    if exact:
        for idx, (name, start, end, sec) in enumerate(validated):
            bars = sum(1 for t in bar_times if start <= t < end)
            if idx == len(validated) - 1 and end >= duration:
                bars = sum(1 for t in bar_times if t >= start)
            if bars <= 0:
                raise PipelineError("section %r covers no bar starts; adjust the StemDeck range" % name)
            bars_list.append(bars)
            out_sections.append({
                "id": sec.get("id") or ("sec-%02d" % (idx + 1)),
                "name": name,
                "start": round(start, 3),
                "end": round(end, 3),
                "color": sec.get("color") or KIND_COLORS[_infer_section_kind(name)],
                "kind": sec.get("kind") or _infer_section_kind(name),
                "locked": bool(sec.get("locked", True)),
            })
    else:
        boundary_times = [0.0]
        boundary_indices = [0]
        for idx in range(1, len(validated)):
            name, start, _end, _sec = validated[idx]
            best = min(range(len(bar_times)), key=lambda k: abs(bar_times[k] - start))
            snapped = round(bar_times[best], 3)
            shifts.append((name, start, snapped, snapped - start))
            boundary_times.append(snapped)
            boundary_indices.append(best)
        boundary_times.append(round(duration, 3))
        boundary_indices.append(len(bar_times))
        for idx, (name, start, end, sec) in enumerate(validated):
            bars = boundary_indices[idx + 1] - boundary_indices[idx]
            if bars <= 0:
                raise PipelineError("section %r snaps to zero bars; adjust its boundary in StemDeck" % name)
            bars_list.append(bars)
            out_sections.append({
                "id": sec.get("id") or ("sec-%02d" % (idx + 1)),
                "name": name,
                "start": round(boundary_times[idx], 3),
                "end": round(boundary_times[idx + 1], 3),
                "color": sec.get("color") or KIND_COLORS[_infer_section_kind(name)],
                "kind": sec.get("kind") or _infer_section_kind(name),
                "locked": bool(sec.get("locked", True)),
            })

    cover = dict(state.get("cover") or {})
    song_arg = getattr(args, "song", "")
    if " - " in song_arg:
        artist, title = song_arg.split(" - ", 1)
    else:
        artist, title = "", song_arg
    documented = cover.get("documented_bpm") or job.get("bpm") or beats_doc.get("bpm") or ""
    source_link = cover.get("source_link") or state.get("source_url") or ""
    method_link = cover.get("method_app_link") or ""
    map_tab = cover.get("song_map_tab") or getattr(args, "song", "")
    cover_values = {
        "artist": artist,
        "song": title,
        "documented_bpm": str(documented),
        "method_app_link": method_link,
        "source_link": source_link,
        "song_map_tab": map_tab,
        "stemdeck_job": job_id,
    }
    print("Read-back from StemDeck job %s (%s)" % (job_id, "exact seconds" if exact else "snapped to bar starts"))
    for name, original, snapped, shift in shifts:
        print("  snap %s: %.3f s -> %.3f s (shift %+.3f s)" % (name, original, snapped, shift))
    print("Section\tBars")
    for (name, _start, _end, _sec), bars in zip(validated, bars_list):
        print("%s\t%d" % (name, bars))
    print("Cover row values (tab-separated):")
    print("\t".join(["Artist", "Song", "Documented bpm", "Method app link", "Source link",
                     "Song map tab", "StemDeck job"]))
    print("\t".join([cover_values["artist"], cover_values["song"], cover_values["documented_bpm"],
                     cover_values["method_app_link"], cover_values["source_link"],
                     cover_values["song_map_tab"], cover_values["stemdeck_job"]]))

    if dry:
        print("dry-run: would write sections.json from StemDeck read-back")
        if getattr(args, "to_sheet", False):
            print("dry-run: would write map tab %r and Cover row to the Sheet" % map_tab)
        return

    grid_doc = {
        "bars": grid["grid_bars"],
        "full_bars": grid["full_bars"],
        "partial_beats": grid["partial_beats"],
        "partial_meter": grid["partial_meter"],
        "pickup_beats": grid["pickup_beats"],
        "duration": grid["duration"],
        "regions": grid["regions"],
    }
    sections_doc = {
        "source": "stemdeck",
        "job_id": job_id,
        "snap": not exact,
        "grid": grid_doc,
        "sections": out_sections,
        "updated_utc": _utc_now(),
    }
    sections_path = os.path.join(song_dir, "sections.json")
    unchanged = False
    if os.path.isfile(sections_path):
        try:
            with open(sections_path, "r", encoding="utf-8") as fh:
                existing = json.load(fh)
            unchanged = (
                isinstance(existing, dict) and existing.get("source") == "stemdeck"
                and existing.get("job_id") == job_id and existing.get("snap", True) == (not exact)
                and existing.get("grid") == grid_doc and existing.get("sections") == out_sections)
        except (OSError, ValueError):
            unchanged = False
    if unchanged:
        print("sections.json already matches; no rewrite.")
    else:
        with open(sections_path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(sections_doc, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        print("Wrote sections.json (%d sections from StemDeck)" % len(out_sections))
    state["sections"] = {
        "job_id": job_id,
        "source": "stemdeck",
        "sections_source": source or "manual",
        "sections_file": "sections.json",
        "sections": len(out_sections),
        "snap": not exact,
        "grid_bars": grid["grid_bars"],
        "updated_utc": _utc_now(),
    }
    state["cover"] = {k: v for k, v in cover_values.items()}
    if source_link:
        state["source_url"] = source_link
    _save_state(song_dir, state)

    if getattr(args, "to_sheet", False):
        config = _load_sheet_config(
            getattr(args, "sheet_config", None), getattr(args, "sheet", None), getattr(args, "sheet_key", None))
        client = SheetsClient(config)
        _write_readback_to_sheet(client, config["cover_tab"], cover_values,
                                 [[name, str(bars)] for (name, _s, _e, _sec), bars in zip(validated, bars_list)])


def _write_readback_to_sheet(client, cover_tab, cover_values, row_pairs):
    tab_title = cover_values.get("song_map_tab") or "%s - %s" % (
        cover_values.get("artist", ""), cover_values.get("song", ""))
    tab_title = tab_title.strip()
    if not tab_title:
        raise PipelineError("read-back needs a map tab title")
    titles = client.tab_titles()
    if tab_title in titles:
        rng = "%s!A1:Z1000" % _quote_tab(tab_title)
        existing = client.get_values(rng, "FORMATTED_VALUE")
        header_at = None
        sec_col = bar_col = None
        for idx, row in enumerate(existing):
            keys = [_header_key(c) for c in row]
            ni = _name_header_index(keys)
            mi = _measure_header_index(keys)
            if ni is not None and mi is not None and ni != mi:
                header_at, sec_col, bar_col = idx, ni, mi
                break
        if header_at is not None:
            for row in existing[header_at + 1:]:
                name = _cell_value(row, sec_col)
                bars = _cell_value(row, bar_col)
                if name or bars:
                    raise PipelineError(
                        "map tab %r already has Section/Bars content; not overwriting" % tab_title)
            start_row = header_at + 2
            end_row = start_row + len(row_pairs) - 1
            sec_range = "%s!%s%d:%s%d" % (
                _quote_tab(tab_title), _col_letter(sec_col), start_row, _col_letter(sec_col), end_row)
            bar_range = "%s!%s%d:%s%d" % (
                _quote_tab(tab_title), _col_letter(bar_col), start_row, _col_letter(bar_col), end_row)
            client.update_values(sec_range, [[name] for name, _bars in row_pairs])
            client.update_values(bar_range, [[bars] for _name, bars in row_pairs])
        elif any(str(c if c is not None else "").strip() for row in existing for c in row):
            raise PipelineError(
                "map tab %r has content but no Section/Bars header; not overwriting" % tab_title)
        else:
            client.update_values("%s!A1" % _quote_tab(tab_title),
                                 [["Section", "Bars"]] + [[n, str(b)] for n, b in row_pairs])
    else:
        client.add_sheet(tab_title)
        client.update_values("%s!A1" % _quote_tab(tab_title),
                             [["Section", "Bars"]] + [[n, str(b)] for n, b in row_pairs])

    cover_values_rows = client.get_values("%s!A1:Z1000" % _quote_tab(cover_tab), "FORMATTED_VALUE")
    header_at, keys = _find_header(cover_values_rows, ("artist", "song"))
    if header_at is None:
        header_at, keys = _find_header(cover_values_rows, ("artist", "title"))
    if header_at is None:
        raise PipelineError("Sheet tab %r needs Artist and Song header columns" % cover_tab)
    cols = {}
    for field, aliases in _COVER_ALIASES.items():
        cols[field] = next((keys[a] for a in aliases if a in keys), None)
    artist = cover_values.get("artist", "")
    song = cover_values.get("song", "")
    match_index = None
    for idx in range(header_at + 1, len(cover_values_rows)):
        row = cover_values_rows[idx]
        if (_cell_value(row, cols.get("artist")).casefold() == artist.casefold()
                and _cell_value(row, cols.get("song")).casefold() == song.casefold()):
            match_index = idx
            break
    map_col = cols.get("song_map_tab")
    if map_col is None:
        raise PipelineError("Cover tab needs a Song map tab header")
    if match_index is None:
        width = max([c for c in cols.values() if c is not None] + [map_col]) + 1
        new_row = [""] * width
        values_by_field = {
            "artist": artist, "song": song,
            "documented_bpm": cover_values.get("documented_bpm", ""),
            "method_app_link": cover_values.get("method_app_link", ""),
            "source_link": cover_values.get("source_link", ""),
            "song_map_tab": tab_title,
            "stemdeck_job": cover_values.get("stemdeck_job", ""),
            "notes": cover_values.get("notes", ""),
        }
        for field, value in values_by_field.items():
            col = cols.get(field)
            if col is not None:
                new_row[col] = value
        client.append_values("%s!A1" % _quote_tab(cover_tab), [new_row])
    else:
        row = cover_values_rows[match_index]
        if not _cell_value(row, map_col):
            cell = "%s!%s%d" % (_quote_tab(cover_tab), _col_letter(map_col), match_index + 1)
            client.update_values(cell, [[tab_title]])


def _sync_sections_signature(song_dir):
    try:
        sections = _rehearsal_sections_ordered(
            _read_sections_doc(os.path.join(song_dir, "sections.json")))
    except PipelineError:
        return None
    return [(entry["name"], entry["start"], entry["end"]) for entry in sections]


def _sync_song_stage_gaps(song_dir, song_title, state, sections_changed=False):
    """Return the Pi-Stomp stages a Sheet-synced song still lacks or has stale."""
    gaps = {}
    job_id = state.get("job_id") or ""
    backing_path = backing_key = None
    try:
        backing_path, backing_key = _resolve_backing(argparse.Namespace(backing=None), song_dir, state)
    except PipelineError as e:
        gaps["backing"] = str(e)
    else:
        entry = (state.get("backing") or {}).get(backing_key) or {}
        if job_id and entry.get("job_id") and entry.get("job_id") != job_id:
            gaps["backing"] = "recorded backing is from job %s, not %s" % (entry.get("job_id"), job_id)
            backing_path = backing_key = None
    nam_path = None
    nam_gap = None
    try:
        nam_path = _resolve_nam(argparse.Namespace(nam=None), song_dir, state)
    except PipelineError as e:
        nam_gap = str(e)
    label = song_label(song_title)
    deploy = state.get("deploy") if isinstance(state.get("deploy"), dict) else {}
    deploy_reason = None
    if "backing" in gaps:
        deploy_reason = "backing is not exported yet"
    elif nam_gap:
        deploy_reason = nam_gap
    elif not deploy:
        deploy_reason = "no Stage Backing deploy recorded"
    elif deploy.get("board") != BOARD_TITLE or not deploy.get("verification"):
        deploy_reason = "recorded deploy is incomplete or on another board"
    elif deploy.get("snapshot_name") != label:
        deploy_reason = "snapshot %r is not %r" % (deploy.get("snapshot_name"), label)
    elif deploy.get("backing_key") != backing_key or deploy.get("backing_file") != os.path.basename(backing_path):
        deploy_reason = "recorded deploy uses another backing"
    elif deploy.get("nam_file") != os.path.basename(nam_path):
        deploy_reason = "recorded deploy uses another NAM capture"
    if deploy_reason:
        gaps["deploy"] = deploy_reason
    rehearsal = state.get("rehearsal") if isinstance(state.get("rehearsal"), dict) else {}
    rdeploy = rehearsal.get("deploy") if isinstance(rehearsal.get("deploy"), dict) else {}
    sets = rehearsal.get("sets") if isinstance(rehearsal.get("sets"), dict) else {}
    sections_path = os.path.join(song_dir, "sections.json")
    sections = None
    sections_gap = None
    if not os.path.isfile(sections_path):
        sections_gap = "no sections.json yet"
    else:
        try:
            sections = _rehearsal_sections_ordered(_read_sections_doc(sections_path))
        except PipelineError as e:
            sections_gap = str(e)
    rehearsal_reason = None
    if sections_gap:
        rehearsal_reason = sections_gap
    elif nam_gap:
        rehearsal_reason = nam_gap
    elif not rehearsal or not rdeploy:
        rehearsal_reason = "no Band Backing deploy recorded"
    elif rdeploy.get("board") != BAND_BOARD_TITLE or not rdeploy.get("verification"):
        rehearsal_reason = "recorded rehearsal deploy is incomplete or on another board"
    elif rehearsal.get("job_id") != job_id:
        rehearsal_reason = "recorded rehearsal uses job %r, not %r" % (rehearsal.get("job_id"), job_id)
    elif rdeploy.get("nam_target") != USER_FILES + "/" + NAM_FOLDER + "/" + os.path.basename(nam_path):
        rehearsal_reason = "recorded rehearsal uses another NAM capture"
    else:
        section_names = [entry["name"] for entry in sections]
        expected_keys = ["whole"] + ["section:" + name for name in section_names]
        expected_snapshots = [_rehearsal_snapshot_name(song_title)]
        for name in section_names:
            expected_snapshots.append(_rehearsal_snapshot_name(song_title, name))
        recorded_snapshots = [
            (sets.get(key) or {}).get("snapshot_name") for key in expected_keys]
        if sections_changed or rehearsal.get("explicit_sections") != section_names:
            rehearsal_reason = "sections changed since the last rehearsal deploy"
        elif set(sets.keys()) != set(expected_keys):
            rehearsal_reason = "recorded rehearsal sets do not match sections.json"
        elif recorded_snapshots != expected_snapshots:
            rehearsal_reason = "recorded rehearsal snapshot names are stale"
        elif not isinstance(rehearsal.get("song_tag"), int) or not 1 <= rehearsal["song_tag"] <= 127:
            rehearsal_reason = "recorded rehearsal has no song tag"
    if rehearsal_reason:
        gaps["rehearsal"] = rehearsal_reason
    return gaps


def _sync_complete_stages(args, song_title, song_dir, state, songs_dir, dry, sections_changed=False):
    """Run the Pi-Stomp stages a synced song lacks, in backing, deploy, rehearsal order."""
    gaps = _sync_song_stage_gaps(song_dir, song_title, state, sections_changed=sections_changed)
    if "rehearsal" in gaps and not os.path.isfile(os.path.join(song_dir, "sections.json")):
        gaps.pop("rehearsal")
        if not dry:
            print("sync: rehearsal pending for %s: no sections.json yet" % song_title)
    if not gaps:
        return "up_to_date"
    ordered = [stage for stage in ("backing", "deploy", "rehearsal") if stage in gaps]
    reason = "; ".join("%s: %s" % (stage, gaps[stage]) for stage in ordered)
    if dry:
        print("sync: would deploy %s: %s" % (song_title, reason))
        return "would_deploy"
    print("sync: deploying %s: %s" % (song_title, reason))
    common = argparse.Namespace(
        song=song_title, songs_dir=songs_dir, dry_run=False,
        pistomp=getattr(args, "pistomp", PISTOMP_URL),
        backups_dir=getattr(args, "backups_dir", DEFAULT_BACKUPS_DIR),
        stemdeck=_stemdeck_base(args),
    )
    runners = {}
    backing_args = argparse.Namespace(**vars(common))
    backing_args.job = None
    backing_args.omit = []
    backing_args.format = "flac"
    runners["backing"] = (cmd_backing, backing_args)
    deploy_args = argparse.Namespace(**vars(common))
    deploy_args.nam = None
    deploy_args.backing = None
    runners["deploy"] = (cmd_deploy, deploy_args)
    rehearsal_args = argparse.Namespace(**vars(common))
    runners["rehearsal"] = (cmd_rehearsal, rehearsal_args)
    for stage in ordered:
        print("sync: running %s for %s" % (stage, song_title))
        runner, stage_args = runners[stage]
        try:
            runner(stage_args)
        except PipelineError as e:
            raise PipelineError("%s stage failed: %s" % (stage, e))
    return "deployed"


def cmd_sync(args):
    dry = bool(getattr(args, "dry_run", False))
    songs_dir = getattr(args, "songs_dir", None) or DEFAULT_SONGS_DIR
    config = _load_sheet_config(
        getattr(args, "sheet_config", None), getattr(args, "sheet", None), getattr(args, "sheet_key", None))
    client = SheetsClient(config)
    titles = client.tab_titles()
    cover_rows = _cover_rows(client, config["cover_tab"])
    if not cover_rows:
        print("Sheet has no songs in the Cover tab.")
        return
    imported = updated = skipped = deployed = 0
    failures = []
    for row in cover_rows:
        song_title = row.get("title") or ""
        if not song_title.strip():
            continue
        song_dir = os.path.join(songs_dir, clean_name(song_title))
        state = _load_state(song_dir) if os.path.isdir(song_dir) else {}
        sheet_state = state.get("sheet_sync") if isinstance(state.get("sheet_sync"), dict) else {}
        cover_hash = _cover_sha256(row)
        tab = (row.get("song_map_tab") or "").strip()
        map_hash = None
        map_rows = None
        map_error = None
        if tab:
            try:
                map_rows = _read_map_tab_rows(client, tab, titles)
                map_hash = _section_rows_sha256(map_rows)
            except PipelineError as e:
                map_error = str(e)
        recorded_job = state.get("job_id") or ""
        cover_job = (row.get("stemdeck_job") or "").strip()
        if not recorded_job and cover_job:
            if not dry:
                os.makedirs(song_dir, exist_ok=True)
                if not state:
                    state = _load_state(song_dir)
                state["job_id"] = cover_job
                _save_state(song_dir, state)
            recorded_job = cover_job
        is_new = not recorded_job or not os.path.isdir(song_dir)
        map_changed = bool(map_hash) and sheet_state.get("map_sha256") != map_hash
        cover_changed = sheet_state.get("cover_sha256") != cover_hash
        try:
            if is_new:
                source = (row.get("source_link") or "").strip()
                if not source:
                    raise PipelineError("new song has no Source link")
                if dry:
                    print("sync: would import %s from %s" % (song_title, source))
                    if map_rows:
                        print("sync: would PATCH sections from map tab %r" % tab)
                    continue
                print("sync: importing %s from %s" % (song_title, source))
                yt_args = argparse.Namespace(
                    url=source, song=song_title, browser=getattr(args, "browser", DEFAULT_FIREFOX_PROFILE),
                    cookies=getattr(args, "cookies", None), table=None, job=cover_job or None,
                    omit=[], format="flac", nam=None, backing=None,
                    pistomp=getattr(args, "pistomp", PISTOMP_URL),
                    backups_dir=getattr(args, "backups_dir", DEFAULT_BACKUPS_DIR),
                    skip_sections=not bool(tab), stemdeck=_stemdeck_base(args),
                    songs_dir=songs_dir, timeout=getattr(args, "timeout", 7200),
                    poll=getattr(args, "poll", 2.0), dry_run=False, from_sheet=True,
                    sheet=getattr(args, "sheet", None), sheet_key=getattr(args, "sheet_key", None),
                    sheet_config=getattr(args, "sheet_config", None),
                )
                cmd_youtube(yt_args)
                state = _load_state(song_dir) if os.path.isdir(song_dir) else {}
                state["sheet_sync"] = {
                    "cover_sha256": cover_hash, "map_sha256": map_hash,
                    "sheet_tab": tab, "updated_utc": _utc_now(),
                }
                if os.path.isdir(song_dir):
                    _save_state(song_dir, state)
                imported += 1
                if os.path.isdir(song_dir):
                    outcome = _sync_complete_stages(args, song_title, song_dir, state, songs_dir, dry=False)
                    if outcome == "deployed":
                        deployed += 1
                continue
            if map_error:
                raise PipelineError(map_error)
            if map_changed or (cover_changed and map_rows is not None):
                if dry:
                    print("sync: would update sections for %s from map tab %r" % (song_title, tab))
                    outcome = _sync_complete_stages(
                        args, song_title, song_dir, state, songs_dir, dry=True,
                        sections_changed=map_changed)
                    if outcome == "would_deploy":
                        deployed += 1
                    elif outcome == "up_to_date":
                        skipped += 1
                    continue
                print("sync: updating sections for %s from map tab %r" % (song_title, tab))
                sections_before = _sync_sections_signature(song_dir)
                sec_args = argparse.Namespace(
                    song=song_title, songs_dir=songs_dir, table="sections.txt", job=recorded_job or None,
                    stemdeck=_stemdeck_base(args), dry_run=False, from_sheet=True, from_stemdeck=False,
                    sheet=getattr(args, "sheet", None), sheet_key=getattr(args, "sheet_key", None),
                    sheet_config=getattr(args, "sheet_config", None),
                )
                cmd_sections(sec_args)
                state = _load_state(song_dir)
                state["sheet_sync"] = {
                    "cover_sha256": cover_hash, "map_sha256": map_hash,
                    "sheet_tab": tab, "updated_utc": _utc_now(),
                }
                _save_state(song_dir, state)
                updated += 1
                sections_changed = _sync_sections_signature(song_dir) != sections_before
            else:
                outcome = _sync_complete_stages(args, song_title, song_dir, state, songs_dir, dry)
                if outcome in ("deployed", "would_deploy"):
                    deployed += 1
                else:
                    print("sync: up to date: %s" % song_title)
                    skipped += 1
                continue
            outcome = _sync_complete_stages(
                args, song_title, song_dir, state, songs_dir, dry,
                sections_changed=sections_changed)
            if outcome in ("deployed", "would_deploy"):
                deployed += 1
            elif outcome == "up_to_date":
                print("sync: up to date: %s" % song_title)
                skipped += 1
        except PipelineError as e:
            failures.append("%s: %s" % (song_title, e))
            print("sync: failed %s: %s" % (song_title, e))
    print("Sync summary: %d imported, %d sections updated, %d %s, %d up to date, %d failed" % (
        imported, updated, deployed, "would deploy" if dry else "deployed", skipped, len(failures)))
    if failures:
        raise PipelineError("sync failed for %d song(s): %s" % (len(failures), "; ".join(failures)))


def _mixdown_url(stemdeck, job_id, fmt, stems):
    query = urllib.parse.urlencode({
        "stems": ",".join(stems),
        "gains": ",".join("1" for _ in stems),
    })
    return "%s/api/jobs/%s/mixdown.%s?%s" % (
        stemdeck, urllib.parse.quote(job_id, safe=""), fmt, query)


def _backing_name(song_title, omitted, fmt):
    label = ", ".join(omitted)
    return clean_name("%s - backing (no %s).%s" % (song_title, label, fmt))


def cmd_backing(args):
    song_dir = _song_dir(args)
    state = _load_state(song_dir)
    stemdeck = _stemdeck_base(args)
    dry = bool(getattr(args, "dry_run", False))
    job_id = getattr(args, "job", None) or state.get("job_id")
    if not job_id:
        raise PipelineError("no job id in practice.json; run split first or pass --job <id>")
    fmt = (getattr(args, "format", None) or "flac").lower()
    if fmt not in ("flac", "mp3"):
        raise PipelineError("format must be flac or mp3")
    job = _get_job(stemdeck, job_id)
    if job.get("status") != "done":
        raise PipelineError("StemDeck job %s is %s; backing needs a done job" % (job_id, job.get("status")))
    all_stems = _job_stems(job)
    if not all_stems:
        raise PipelineError("StemDeck job %s reported no stems" % job_id)
    if "guitar" not in all_stems:
        raise PipelineError("StemDeck job %s has no guitar stem (stems: %s); refusing a no-guitar backing" % (
            job_id, ", ".join(all_stems)))
    omissions = set(["guitar"])
    for name in getattr(args, "omit", None) or []:
        if name:
            omissions.add(name.strip())
    unknown = [name for name in sorted(omissions) if name not in all_stems]
    if unknown:
        raise PipelineError("cannot omit %s; job stems are %s" % (", ".join(unknown), ", ".join(all_stems)))
    omitted = [name for name in all_stems if name in omissions]
    remaining = [name for name in all_stems if name not in omissions]
    if not remaining:
        raise PipelineError("omitting %s leaves no stems" % ", ".join(omitted))
    key = "%s|%s" % (fmt, ",".join(omitted))
    filename = _backing_name(getattr(args, "song"), omitted, fmt)
    rel_path = "backing/" + filename
    dest = os.path.join(song_dir, "backing", filename)
    url = _mixdown_url(stemdeck, job_id, fmt, remaining)

    existing = (state.get("backing") or {}).get(key)
    if existing and existing.get("path") == rel_path and existing.get("stems") == remaining:
        if os.path.isfile(dest) and os.path.getsize(dest) == existing.get("bytes"):
            try:
                same_hash = _sha256_file(dest) == existing.get("sha256")
            except OSError:
                same_hash = False
            if same_hash:
                if dry:
                    print("dry-run: would reuse %s (sha256 %s)" % (dest, existing.get("sha256")))
                    return
                state.setdefault("backing", {})[key] = existing
                state["backing_last"] = {"key": key, "path": rel_path, "format": fmt, "omit": omitted}
                _save_state(song_dir, state)
                print("Reusing backing %s (%d bytes, sha256 %s)" % (
                    dest, existing["bytes"], existing["sha256"]))
                return
    if dry:
        print("dry-run: would export %s" % url)
        print("dry-run: would save %s with a sha256 record in practice.json" % dest)
        return
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = dest + ".part"
    digest = hashlib.sha256()
    size = 0
    try:
        req = urllib.request.Request(url)
        try:
            with _opener().open(req, timeout=600) as resp, open(tmp, "wb") as out:
                while True:
                    chunk = resp.read(1024 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
                    digest.update(chunk)
                    size += len(chunk)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            raise PipelineError("StemDeck mixdown failed: HTTP %s: %s" % (e.code, body[:500]))
        except urllib.error.URLError as e:
            raise PipelineError("cannot reach StemDeck mixdown %s: %s" % (url, e.reason))
        if size <= 0:
            raise PipelineError("StemDeck mixdown returned an empty file")
        os.replace(tmp, dest)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    sha = digest.hexdigest()
    entry = {
        "path": rel_path,
        "file": filename,
        "format": fmt,
        "bytes": size,
        "sha256": sha,
        "stems": remaining,
        "omitted": omitted,
        "gains": [1.0] * len(remaining),
        "job_id": job_id,
        "export_url": url,
        "updated_utc": _utc_now(),
    }
    state.setdefault("backing", {})[key] = entry
    state["backing_last"] = {"key": key, "path": rel_path, "format": fmt, "omit": omitted}
    _save_state(song_dir, state)
    print("Saved backing %s (%d bytes, sha256 %s)" % (dest, size, sha))
    print("  stems: %s; omitted: %s; gains: all 1" % (", ".join(remaining), ", ".join(omitted)))


class _WebSocket:
    def __init__(self, host, port=80):
        # Windows mDNS lookups make each connection wait seconds; resolve once to IPv4
        # while keeping the host name in the HTTP Host header.
        connect_host = host
        try:
            connect_host = socket.gethostbyname(host)
        except OSError:
            pass
        self.sock = socket.create_connection((connect_host, port), timeout=8)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        host_header = host if port == 80 else "%s:%d" % (host, port)
        req = (
            "GET /websocket HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\n"
            "Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n"
            % (host_header, key)
        )
        self.sock.sendall(req.encode("ascii"))
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise PipelineError("MOD-UI closed the websocket handshake")
            buf += chunk
        head, rest = buf.split(b"\r\n\r\n", 1)
        if b"101" not in head.split(b"\r\n", 1)[0]:
            raise PipelineError("MOD-UI websocket handshake failed: %r" % head[:200])
        self.buf = rest
        # Long Audio File loads can leave the observer quiet past the handshake
        # timeout; the daemon thread should wait for close instead of dying.
        self.sock.settimeout(None)
        self.messages = []
        self.stop = False
        self._send_lock = threading.Lock()
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def _recvn(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise EOFError("websocket closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _send_frame(self, opcode, payload=b""):
        mask = os.urandom(4)
        header = bytes([0x80 | opcode])
        n = len(payload)
        if n < 126:
            header += bytes([0x80 | n])
        elif n < 65536:
            header += bytes([0x80 | 126]) + struct.pack("!H", n)
        else:
            header += bytes([0x80 | 127]) + struct.pack("!Q", n)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        with self._send_lock:
            self.sock.sendall(header + mask + masked)

    def send_text(self, text):
        self._send_frame(1, text.encode("utf-8"))

    def _loop(self):
        try:
            while not self.stop:
                b0, b1 = self._recvn(2)
                opcode = b0 & 0x0F
                n = b1 & 0x7F
                if n == 126:
                    n = struct.unpack("!H", self._recvn(2))[0]
                elif n == 127:
                    n = struct.unpack("!Q", self._recvn(8))[0]
                mask = self._recvn(4) if b1 & 0x80 else None
                payload = self._recvn(n)
                if mask:
                    payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
                if opcode == 9:
                    self._send_frame(10, payload)
                elif opcode == 1:
                    text = payload.decode("utf-8", "replace")
                    self.messages.append(text)
                    # MOD-UI holds plugin_cpu_load back from non-local clients until
                    # each data_ready counter it sent is echoed; other clients stay
                    # unacknowledged and lose meter traffic once playback starts.
                    if text.startswith("data_ready "):
                        try:
                            self.send_text(text)
                        except OSError:
                            pass
                elif opcode == 8:
                    break
        except Exception:
            pass

    def close(self):
        self.stop = True
        try:
            self.sock.close()
        except OSError:
            pass


def _parse_patch_message(msg):
    if not msg.startswith("patch_set "):
        return None
    parts = msg.split(" ", 5)
    if len(parts) < 6:
        return None
    return {"instance": parts[1], "writable": parts[2], "uri": parts[3], "type": parts[4], "value": parts[5]}


def _parse_output_message(msg):
    if not msg.startswith("output_set "):
        return None
    parts = msg.split(" ")
    if len(parts) < 4:
        return None
    try:
        value = float(parts[-1])
    except ValueError:
        return None
    return parts[1], parts[2], value


def _modui_patch_set(sender, observer, instance, uri, target, timeout=10):
    for attempt in range(4):
        start = len(observer.messages)
        sender.send_text("patch_set %s %s p %s" % (instance, uri, target))
        deadline = time.time() + timeout / 4.0
        saw_reject = False
        while time.time() < deadline:
            for msg in observer.messages[start:]:
                parsed = _parse_patch_message(msg)
                if not parsed or parsed["instance"] != instance or parsed["uri"] != uri:
                    continue
                if parsed["writable"] == "1" and parsed["value"] == target:
                    return msg
                if parsed["writable"] == "1":
                    saw_reject = True
            time.sleep(0.05)
        if saw_reject:
            time.sleep(0.3)
        else:
            time.sleep(0.5)
    raise PipelineError("MOD-UI did not accept %s path for %s (%s)" % (instance, uri, target))


def _modui_param_set(sender, observer, port, value, timeout=8):
    for attempt in range(4):
        start = len(observer.messages)
        sender.send_text("param_set %s %s" % (port, value))
        deadline = time.time() + timeout / 4.0
        instance, symbol = port.rsplit("/", 1)
        while time.time() < deadline:
            for msg in observer.messages[start:]:
                if not msg.startswith("param_set "):
                    continue
                parts = msg.split(" ", 3)
                if len(parts) == 4 and parts[1] == instance and parts[2] == symbol:
                    try:
                        got = float(parts[3])
                    except ValueError:
                        continue
                    if abs(got - float(value)) <= 0.0005:
                        return msg
            time.sleep(0.05)
        time.sleep(0.3)
    raise PipelineError("MOD-UI did not confirm param_set %s %s" % (port, value))


def _park_cycler_flips(sender, observer):
    """Write the neutral 0.5 default into the Stem Cycler flip triggers.

    A flip toggles its stem on any level away from neutral, and mod-host
    resets a trigger port to its default after one block. A board or snapshot
    that stored a flip at 0.0 would toggle on every load or snapshot switch,
    so the saved state keeps 0.5 and deploy rewrites it before saving.
    """
    for symbol in STEM_CYCLER_FLIPS:
        _modui_param_set(sender, observer, STEM_CYCLER_INSTANCE + "/" + symbol, STEM_CYCLER_FLIP_NEUTRAL)


def _reset_cycler_state(sender, observer, tag):
    """Bounce Tag off its stored value and back so the mix resets to 000."""
    if tag is None:
        return
    tag_value = float(tag)
    base = int(round(tag_value))
    other = (base % 127) + 1
    if other == base:
        other = (other % 127) + 1
    _modui_param_set(sender, observer, STEM_CYCLER_INSTANCE + "/tag", float(other))
    time.sleep(0.15)
    _modui_param_set(sender, observer, STEM_CYCLER_INSTANCE + "/tag", tag_value)


def _touchosc_midi_cc(host, value, controller=63, channel=14):
    # TouchOSC bridge /midi payload order is port id, data2 (CC value), data1
    # (controller) and the status byte; this is the same packet the Pi-Stomp
    # footswitch D MIDI learn uses.
    ip = host
    try:
        ip = socket.gethostbyname(host)
    except OSError:
        pass
    status = 0xB0 | ((int(channel) - 1) & 0x0F)
    osc = b"/midi\x00\x00\x00" + b",m\x00\x00" + bytes([
        0, int(value) & 0x7F, int(controller) & 0x7F, status])
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.sendto(osc, (ip, TOUCHOSC_PORT))
    finally:
        sock.close()


def _enable_touchosc_midi(base, opener):
    devices = _json_request(opener, "GET", base + "/jack/get_midi_devices", timeout=20)
    original = list(devices.get("devsInUse") or [])
    devlist = devices.get("devList") or []
    if TOUCHOSC_DEVICE not in devlist:
        raise PipelineError("MIDI device %s is not available on the Pi-Stomp" % TOUCHOSC_DEVICE)
    changed = TOUCHOSC_DEVICE not in original
    if changed:
        _json_request(opener, "POST", base + "/jack/set_midi_devices", payload={
            "devs": original + [TOUCHOSC_DEVICE],
            "midiAggregatedMode": bool(devices.get("midiAggregatedMode", False)),
            "midiLoopback": bool(devices.get("midiLoopback", False)),
        }, timeout=30)
        time.sleep(1.0)
    return original, devices, changed


def _restore_touchosc_midi(base, opener, original, devices, changed):
    if not changed:
        return
    try:
        _json_request(opener, "POST", base + "/jack/set_midi_devices", payload={
            "devs": original,
            "midiAggregatedMode": bool(devices.get("midiAggregatedMode", False)),
            "midiLoopback": bool(devices.get("midiLoopback", False)),
        }, timeout=30)
    except PipelineError as e:
        print("Warning: could not restore MIDI devices: %s" % e)
    time.sleep(0.5)


def _modui_learn_footswitch_d(base, observer, opener, instance=AUDIOFILE_INSTANCE,
                              port="enabled", label="Enabled", value=1.0,
                              controller=63, channel=14):
    # Loading a saved bundle drops addressings on specially designated ports such
    # as Audio File Enabled, so deploy repeats the same MIDI-learn used to create
    # the board before saving it again.
    devices = _json_request(opener, "GET", base + "/jack/get_midi_devices", timeout=20)
    original = list(devices.get("devsInUse") or [])
    devlist = devices.get("devList") or []
    if TOUCHOSC_DEVICE not in devlist:
        raise PipelineError("MIDI learn device %s is not available on the Pi-Stomp" % TOUCHOSC_DEVICE)
    changed = TOUCHOSC_DEVICE not in original
    host = urllib.parse.urlsplit(base).hostname or PISTOMP_URL
    try:
        if changed:
            _json_request(opener, "POST", base + "/jack/set_midi_devices", payload={
                "devs": original + [TOUCHOSC_DEVICE],
                "midiAggregatedMode": bool(devices.get("midiAggregatedMode", False)),
                "midiLoopback": bool(devices.get("midiLoopback", False)),
            }, timeout=30)
            time.sleep(1.0)
        start = len(observer.messages)
        _json_request(
            opener, "POST",
            base + "/effect/parameter/address/" + instance + "/" + port,
            payload={
                "uri": "/midi-learn", "label": label, "minimum": 0.0,
                "maximum": 1.0, "value": value, "steps": 0, "tempo": False,
                "dividers": None, "page": None, "subpage": None,
                "coloured": False, "momentary": None, "operationalMode": "=",
            },
            timeout=30,
        )
        time.sleep(0.3)
        mapped = None
        deadline = time.time() + 8
        stored_channel = int(channel) - 1
        prefix = "midi_map %s %s %d %d " % (instance, port, stored_channel, int(controller))
        while time.time() < deadline:
            _touchosc_midi_cc(host, 127, controller=int(controller), channel=int(channel))
            time.sleep(0.4)
            for msg in observer.messages[start:]:
                if msg.startswith(prefix):
                    mapped = msg
                    break
            if mapped:
                break
        if not mapped:
            raise PipelineError("MIDI learn did not receive footswitch CC %d on channel %d" % (
                int(controller), int(channel)))
        return mapped
    finally:
        if changed:
            try:
                _json_request(opener, "POST", base + "/jack/set_midi_devices", payload={
                    "devs": original,
                    "midiAggregatedMode": bool(devices.get("midiAggregatedMode", False)),
                    "midiLoopback": bool(devices.get("midiLoopback", False)),
                }, timeout=30)
            except PipelineError as e:
                print("Warning: could not restore MIDI devices: %s" % e)
        time.sleep(0.5)


def _load_board(base, bundle, opener):
    last_err = None
    for attempt in range(3):
        try:
            status, _, _ = _request(opener, "GET", base + "/reset", timeout=30)
            if status != 200:
                raise PipelineError("reset returned HTTP %s" % status)
            time.sleep(0.3 + attempt * 0.4)
            data = urllib.parse.urlencode({"bundlepath": bundle}).encode("utf-8")
            status, _, body = _request(
                opener, "POST", base + "/pedalboard/load_bundle/", data=data,
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "X-Requested-With": "XMLHttpRequest",
                },
                timeout=30,
            )
            text = body.decode("utf-8", "replace")
            try:
                resp = json.loads(text)
            except ValueError:
                raise PipelineError("load_bundle returned non-JSON HTTP %s: %s" % (status, text[:200]))
            if status == 200 and resp.get("ok"):
                status, _, cur = _request(opener, "GET", base + "/pedalboard/current", timeout=20)
                current = cur.decode("utf-8", "replace").strip()
                if current == bundle:
                    return resp
                last_err = PipelineError("load_bundle ok but current board is %r" % current)
            else:
                last_err = PipelineError("load_bundle answered HTTP %s %s" % (status, text[:200]))
        except PipelineError as e:
            last_err = e
        time.sleep(0.6 + attempt * 0.5)
    raise last_err or PipelineError("could not load board %s" % bundle)


def _file_manager_head(file_base, folder, filename, opener):
    url = "%s/download/file/%s/%s" % (
        file_base, urllib.parse.quote(folder, safe=""), urllib.parse.quote(filename, safe=""))
    status, headers, _ = _request(opener, "HEAD", url, timeout=30)
    size = None
    if status == 200:
        try:
            size = int(headers.get("Content-Length"))
        except (TypeError, ValueError):
            size = None
    return status, size, url


def _upload_user_file(file_base, folder, local_path, opener, target_name=None):
    filename = target_name or os.path.basename(local_path)
    local_size = os.path.getsize(local_path)
    status, remote_size, url = _file_manager_head(file_base, folder, filename, opener)
    if status == 200 and remote_size == local_size:
        return "skipped", url
    if status not in (200, 404):
        raise PipelineError("cannot check %s/%s: HTTP %s" % (folder, filename, status))
    if status == 200:
        # MOD File Manager renames an upload that collides with a different
        # existing file; remove the old target first so the path stays exact.
        _delete_user_file(file_base, folder, filename, opener)
    boundary = "----GuitarPipeline" + uuid.uuid4().hex
    with open(local_path, "rb") as fh:
        content = fh.read()
    safe_name = filename.replace('"', "_").replace("\r", "").replace("\n", "")
    body = (
        ("--%s\r\nContent-Disposition: form-data; name=\"file[]\"; filename=\"%s\"\r\n"
         "Content-Type: application/octet-stream\r\n\r\n" % (boundary, safe_name)).encode("utf-8")
        + content
        + ("\r\n--%s--\r\n" % boundary).encode("utf-8")
    )
    upload_url = "%s/upload/%s" % (file_base, urllib.parse.quote(folder, safe=""))
    status, _, resp = _request(
        opener, "POST", upload_url, data=body,
        headers={"Content-Type": "multipart/form-data; boundary=" + boundary}, timeout=600,
    )
    text = resp.decode("utf-8", "replace")
    if status not in (200, 201, 302):
        raise PipelineError("upload %s to %s failed: HTTP %s: %s" % (filename, folder, status, text[:300]))
    time.sleep(0.3)
    status, remote_size, _ = _file_manager_head(file_base, folder, filename, opener)
    if status != 200 or remote_size != local_size:
        raise PipelineError("uploaded %s to %s but remote size is %s (expected %d)" % (
            filename, folder, remote_size, local_size))
    return "uploaded", url


def _delete_user_file(file_base, folder, filename, opener):
    # MOD File Manager answers GET /remove/... with a confirmation page and
    # deletes only when the same URL is posted.
    url = "%s/remove/%s/%s" % (
        file_base, urllib.parse.quote(folder, safe=""), urllib.parse.quote(filename, safe=""))
    status, _, body = _request(opener, "POST", url, data=b"", timeout=30)
    if status != 200:
        raise PipelineError("could not delete %s/%s: HTTP %s %s" % (folder, filename, status, body[:200]))
    status, _, _ = _file_manager_head(file_base, folder, filename, opener)
    if status == 200:
        raise PipelineError("delete %s/%s still exists after remove" % (folder, filename))
    return True


def _list_user_files(file_base, folder, opener):
    url = "%s/browse/%s" % (file_base, urllib.parse.quote(folder, safe=""))
    status, _, body = _request(opener, "GET", url, timeout=30)
    if status != 200:
        raise PipelineError("could not list %s: HTTP %s %s" % (folder, status, body[:200]))
    prefix = "/download/file/" + urllib.parse.quote(folder, safe="") + "/"
    names = []
    for href, label in re.findall(r'href="([^"]+)"[^>]*>([^<]+)</a>', body.decode("utf-8", "replace")):
        if href.startswith(prefix):
            names.append(html.unescape(label))
    return names


def _resolve_local(song_dir, value):
    if os.path.isabs(value):
        return value
    if os.path.isfile(value):
        return os.path.abspath(value)
    candidate = os.path.join(song_dir, value)
    if os.path.isfile(candidate):
        return candidate
    return os.path.abspath(value)


def _resolve_nam(args, song_dir, state):
    value = getattr(args, "nam", None)
    if value:
        path = _resolve_local(song_dir, value)
        if not os.path.isfile(path):
            raise PipelineError("NAM model not found: %s" % path)
        return path
    recorded = state.get("nam")
    if isinstance(recorded, dict):
        rel = recorded.get("path")
        if rel:
            path = _resolve_local(song_dir, rel)
            if os.path.isfile(path):
                return path
    pistol = os.path.join(song_dir, "pistomp.txt")
    model = ""
    if os.path.isfile(pistol):
        keys = {}
        with open(pistol, "r", encoding="utf-8-sig") as fh:
            for line in fh:
                if "=" in line:
                    key, value = line.strip().split("=", 1)
                    keys[key.strip()] = value.strip()
        for key in ("model", "model_a2_after_update", "model_on_board"):
            if keys.get(key):
                model = keys[key]
                break
    if model == "":
        tone_dir = os.path.join(song_dir, "tone")
        found = sorted(name for name in os.listdir(tone_dir)
                       if name.lower().endswith(".nam") and os.path.isfile(os.path.join(tone_dir, name))) if os.path.isdir(tone_dir) else []
        if len(found) == 1:
            return os.path.join(tone_dir, found[0])
    if not model:
        raise PipelineError("no NAM model in pistomp.txt; pass --nam <file>")
    path = os.path.join(song_dir, "tone", model)
    if not os.path.isfile(path):
        raise PipelineError("pistomp.txt model not found: %s" % path)
    return path


def _resolve_backing(args, song_dir, state):
    requested = getattr(args, "backing", None)
    if requested:
        path = _resolve_local(song_dir, requested)
        if not os.path.isfile(path):
            raise PipelineError("backing file not found: %s" % path)
        return path, None
    backings = state.get("backing") or {}
    last = state.get("backing_last")
    entry = None
    key = None
    if isinstance(last, dict) and last.get("key") in backings:
        key = last["key"]
        entry = backings[key]
    elif len(backings) == 1:
        key, entry = next(iter(backings.items()))
    elif not backings:
        raise PipelineError("no backing recorded in practice.json; run backing first or pass --backing <file>")
    else:
        raise PipelineError("several backings recorded in practice.json; pass --backing <file> or rerun backing to choose one")
    rel = entry.get("path")
    if not rel:
        raise PipelineError("recorded backing has no path")
    path = _resolve_local(song_dir, rel)
    if not os.path.isfile(path):
        raise PipelineError("recorded backing file is missing: %s" % path)
    return path, key


def _read_base_nam_levels(base, bundle, opener):
    # NAM input/output levels a practice snapshot keeps: a Default snapshot's
    # levels while one is still present, else the first saved snapshot's (the
    # song snapshot on a board whose empty Default has been removed).
    url = base + "/pedalboard/pack_bundle/?bundlepath=" + urllib.parse.quote(bundle, safe="/")
    last_error = None
    for attempt in range(5):
        status, _, data = _request(opener, "GET", url, timeout=120)
        if status == 200:
            break
        last_error = "pack_bundle failed: HTTP %s" % status
        time.sleep(1.0 + attempt * 0.5)
    else:
        raise PipelineError(last_error or "pack_bundle failed")
    tf = tarfile.open(fileobj=io.BytesIO(data), mode="r:gz")
    name = next((n for n in tf.getnames() if n.endswith("/snapshots.json") or n == "snapshots.json"), None)
    if not name:
        return {"input_level": 0.0, "output_level": 0.0}
    snaps = json.loads(tf.extractfile(name).read().decode("utf-8")).get("snapshots") or []
    base_snap = next((s for s in snaps if s.get("name") == "Default"), snaps[0] if snaps else {})
    ports = ((base_snap.get("data") or {}).get("nam") or {}).get("ports") or {}
    return {
        "input_level": float(ports.get("input_level", 0.0)),
        "output_level": float(ports.get("output_level", 0.0)),
    }


def _read_bundle_snapshots(base, bundle, opener):
    url = base + "/pedalboard/pack_bundle/?bundlepath=" + urllib.parse.quote(bundle, safe="/")
    last_error = None
    for attempt in range(5):
        status, _, data = _request(opener, "GET", url, timeout=120)
        if status == 200:
            break
        last_error = "pack_bundle failed: HTTP %s" % status
        time.sleep(1.0 + attempt * 0.5)
    else:
        raise PipelineError(last_error or "pack_bundle failed")
    tf = tarfile.open(fileobj=io.BytesIO(data), mode="r:gz")
    name = next((n for n in tf.getnames() if n.endswith("/snapshots.json") or n == "snapshots.json"), None)
    if not name:
        return []
    return json.loads(tf.extractfile(name).read().decode("utf-8")).get("snapshots") or []


def _read_snapshot_nam_levels(base, bundle, opener, snapshot_index=0):
    snaps = _read_bundle_snapshots(base, bundle, opener)
    if not snaps:
        return {"input_level": 0.0, "output_level": 0.0}
    idx = max(0, min(int(snapshot_index), len(snaps) - 1))
    ports = ((snaps[idx].get("data") or {}).get("nam") or {}).get("ports") or {}
    return {
        "input_level": float(ports.get("input_level", 0.0)),
        "output_level": float(ports.get("output_level", 0.0)),
    }


def _remove_default_snapshot(base, snapshot_name, opener, stale_names=()):
    """Remove the empty Default snapshot and stale names for the song.

    Loading Default after the board loads sends the empty NAM model and
    Audio File paths, so the board opens silent and unprocessed. A board
    deployed before the song abbreviation change can also hold the song
    snapshot under its old full name; removing it keeps one scene per song.
    The board is left selecting the song snapshot at its shifted index because
    MOD-UI keeps current_pedalboard_snapshot_id unchanged when an earlier
    snapshot is removed.
    """
    snapshots = _json_request(opener, "GET", base + "/snapshot/list", timeout=20)
    by_index = {int(k): v for k, v in snapshots.items() if str(k).isdigit()}
    default_idx = next((i for i in sorted(by_index) if by_index[i] == "Default"), None)
    if default_idx is not None and len(by_index) <= 1:
        raise PipelineError("board has only the Default snapshot; cannot remove it")
    song_matches = [i for i in sorted(by_index) if by_index[i] == snapshot_name]
    if len(song_matches) != 1:
        raise PipelineError("board has %d snapshots named %r before cleanup: %r" % (
            len(song_matches), snapshot_name, [by_index[i] for i in sorted(by_index)]))
    song_index = song_matches[0]
    stale = set(stale_names) - {snapshot_name}
    to_remove = [i for i in sorted(by_index)
                 if i != song_index and (i == default_idx or by_index[i] in stale)]
    if not to_remove:
        return {"removed": False, "removed_names": [], "song_index": song_index,
                "snapshot_names": [by_index[i] for i in sorted(by_index)]}
    _json_request(opener, "GET", base + "/snapshot/load?id=%d" % song_index, timeout=30)
    time.sleep(0.6)
    removed = []
    # Remove from the highest index down so the stored indices of lower
    # snapshots do not shift under the next remove call.
    for idx in reversed(to_remove):
        name = by_index[idx]
        ok = _json_request(opener, "GET", base + "/snapshot/remove?id=%d" % idx, timeout=30)
        if not ok:
            raise PipelineError("snapshot/remove for %r (id %d) returned %r" % (name, idx, ok))
        removed.append((idx, name))
        time.sleep(0.4)
    new_index = song_index - sum(1 for idx in to_remove if idx < song_index)
    _json_request(opener, "GET", base + "/snapshot/load?id=%d" % new_index, timeout=30)
    time.sleep(0.5)
    after = _json_request(opener, "GET", base + "/snapshot/list", timeout=20)
    after_names = [after[str(i)] for i in sorted(int(k) for k in after)]
    after_song = [int(k) for k, v in after.items() if v == snapshot_name]
    if len(after_song) != 1 or "Default" in after_names or any(n in stale for n in after_names):
        raise PipelineError("snapshot/remove left unexpected snapshots: %r" % (after_names,))
    removed.sort()
    return {"removed": True, "removed_index": removed[0][0],
            "removed_indices": [idx for idx, _name in removed],
            "removed_names": [name for _idx, name in removed],
            "song_index": after_song[0], "snapshot_names": after_names}


def _materialize_snapshot(base, bundle, snapshot_name, nam_target, audio_target, base_levels, opener):
    status, _, cur = _request(opener, "GET", base + "/pedalboard/current", timeout=20)
    if cur.decode("utf-8", "replace").strip() != bundle:
        _load_board(base, bundle, opener)
    time.sleep(1.5)
    snapshots = _json_request(opener, "GET", base + "/snapshot/list", timeout=20)
    matches = [int(idx) for idx, name in snapshots.items() if name == snapshot_name]
    if len(matches) > 1:
        raise PipelineError("board has duplicate snapshots named %r: %s" % (snapshot_name, matches))
    existing_idx = matches[0] if matches else None
    if existing_idx is not None:
        _json_request(opener, "GET", base + "/snapshot/load?id=%d" % existing_idx, timeout=30)
        time.sleep(0.8)
    sender = _WebSocket(base.split("://", 1)[1])
    observer = None
    try:
        time.sleep(0.4)
        observer = _WebSocket(base.split("://", 1)[1])
        time.sleep(0.6)
        midi_learn = _modui_learn_footswitch_d(base, observer, opener)
        # Learn sends the loopback CC, which can flip Enabled; clear bypass first so
        # the host's designated port state and the final snapshot agree (Enabled 0
        # with bypassed True). Audio File Plus only updates its live outputs while
        # it processes, so keep volume at 0 during the load instead of bypassing it.
        _modui_param_set(sender, observer, AUDIOFILE_INSTANCE + "/:bypass", 0)
        for sym, value in (("volume", 0), ("host_sync", 0), ("loop_mode", 1),
                           ("seek", 0), ("loop_start", 0), ("loop_end", 100),
                           ("keep_loop_on_track", 0), ("quad_channels", 0)):
            _modui_param_set(sender, observer, AUDIOFILE_INSTANCE + "/" + sym, value)
        _modui_param_set(sender, observer, NAM_INSTANCE + "/input_level", base_levels["input_level"])
        _modui_param_set(sender, observer, NAM_INSTANCE + "/output_level", base_levels["output_level"])
        nam_echo = _modui_patch_set(sender, observer, NAM_INSTANCE, NAM_MODEL_PARAM, nam_target)
        audio_echo = _modui_patch_set(sender, observer, AUDIOFILE_INSTANCE, AUDIOFILE_PATH_PARAM, audio_target)
        outputs = {}
        try:
            live = _wait_audiofile_live(base, timeout=45.0)
            outputs = dict(live["outputs"])
        except PipelineError:
            outputs = {}
        _modui_param_set(sender, observer, AUDIOFILE_INSTANCE + "/:bypass", 1)
        for sym, value in (("volume", 100), ("host_sync", 0), ("loop_mode", 1),
                           ("seek", 0), ("loop_start", 0), ("loop_end", 100),
                           ("keep_loop_on_track", 0), ("quad_channels", 0)):
            _modui_param_set(sender, observer, AUDIOFILE_INSTANCE + "/" + sym, value)
        if existing_idx is None:
            saveas = _json_request(
                opener, "GET",
                base + "/snapshot/saveas?title=" + urllib.parse.quote(snapshot_name, safe=""), timeout=30,
            )
            if not saveas.get("ok") or saveas.get("title") != snapshot_name:
                raise PipelineError("snapshot/saveas failed or renamed title: %r" % (saveas,))
            snap_idx = int(saveas.get("id"))
        else:
            ok = _json_request(opener, "POST", base + "/snapshot/save", payload=None, timeout=30)
            if not ok:
                raise PipelineError("snapshot/save returned %r" % (ok,))
            snap_idx = existing_idx
        return {
            "snapshot_index": snap_idx,
            "updated_existing": existing_idx is not None,
            "nam_echo": nam_echo,
            "audio_echo": audio_echo,
            "audio_outputs": outputs,
            "midi_learn": midi_learn,
        }
    finally:
        if observer is not None:
            observer.close()
        sender.close()


def _verify_bundle(base, bundle, snapshot_name, nam_target, audio_target, opener, base_levels=None, stale_names=()):
    url = base + "/pedalboard/pack_bundle/?bundlepath=" + urllib.parse.quote(bundle, safe="/")
    last_error = None
    for attempt in range(5):
        status, _, data = _request(opener, "GET", url, timeout=120)
        if status == 200:
            break
        last_error = "pack_bundle failed: HTTP %s: %s" % (status, data[:200].decode("utf-8", "replace"))
        time.sleep(1.0 + attempt * 0.5)
    else:
        raise PipelineError(last_error or "pack_bundle failed")
    tf = tarfile.open(fileobj=io.BytesIO(data), mode="r:gz")
    names = tf.getnames()
    snap_name = next((n for n in names if n.endswith("/snapshots.json") or n == "snapshots.json"), None)
    addr_name = next((n for n in names if n.endswith("/addressings.json") or n == "addressings.json"), None)
    if not snap_name:
        raise PipelineError("saved bundle has no snapshots.json")
    snapshots_doc = json.loads(tf.extractfile(snap_name).read().decode("utf-8"))
    addr = json.loads(tf.extractfile(addr_name).read().decode("utf-8")) if addr_name else {}
    ttl_name = None
    ttl = None
    for name in names:
        if not name.endswith(".ttl") or name.endswith("/manifest.ttl") or name.endswith("/effect.ttl") or name.endswith("manifest.ttl") or name.endswith("effect.ttl"):
            continue
        text = tf.extractfile(name).read().decode("utf-8", "replace")
        if 'doap:name "' + BOARD_TITLE + '"' in text:
            ttl_name, ttl = name, text
            break
    if ttl is None:
        raise PipelineError("saved bundle has no main TTL naming %r" % BOARD_TITLE)

    snaps = snapshots_doc.get("snapshots") or []
    matches = [i for i, s in enumerate(snaps) if s.get("name") == snapshot_name]
    if len(matches) != 1:
        raise PipelineError("snapshots.json has %d entries named %r (expected 1): %s" % (
            len(matches), snapshot_name, [s.get("name") for s in snaps]))
    snap_idx = matches[0]
    snap = snaps[snap_idx]
    plugin_data = snap.get("data") or {}
    if "nam" not in plugin_data or "audiofile" not in plugin_data:
        raise PipelineError("song snapshot lacks nam/audiofile data: %s" % sorted(plugin_data))

    def param_value(inst, uri):
        entry = (plugin_data[inst].get("parameters") or {}).get(uri)
        if isinstance(entry, list) and entry:
            return entry[0]
        return entry

    def ports(inst):
        return plugin_data[inst].get("ports") or {}

    problems = []
    if param_value("nam", NAM_MODEL_PARAM) != nam_target:
        problems.append("NAM model path is %r, expected %r" % (param_value("nam", NAM_MODEL_PARAM), nam_target))
    if param_value("audiofile", AUDIOFILE_PATH_PARAM) != audio_target:
        problems.append("Audio File path is %r, expected %r" % (param_value("audiofile", AUDIOFILE_PATH_PARAM), audio_target))
    audio_ports = ports("audiofile")
    nam_ports = ports("nam")
    expected_audio = {"volume": 100.0, "host_sync": 0.0, "loop_mode": 1.0,
                      "seek": 0.0, "loop_start": 0.0, "loop_end": 100.0,
                      "keep_loop_on_track": 0.0, "quad_channels": 0.0}
    for sym, want in expected_audio.items():
        got = audio_ports.get(sym)
        if got is None or abs(float(got) - want) > 0.0005:
            problems.append("Audio File %s is %r, expected %s" % (sym, got, want))
    got_enabled = audio_ports.get("enabled")
    if got_enabled is None or float(got_enabled) not in (0.0, 1.0):
        problems.append("Audio File enabled is %r, expected 0 or 1" % (got_enabled,))
    if any(s.get("name") == "Default" for s in snaps):
        problems.append("snapshots.json still has a Default snapshot")
    stale = set(stale_names) - {snapshot_name}
    for name in [s.get("name") for s in snaps]:
        if name in stale:
            problems.append("snapshots.json still has old song snapshot %r" % name)
    current_snapshot = snapshots_doc.get("current")
    if current_snapshot != snap_idx:
        problems.append("snapshots.json current snapshot is %r, expected %d" % (current_snapshot, snap_idx))
    for sym in ("input_level", "output_level"):
        got = nam_ports.get(sym)
        want = (base_levels or {}).get(sym, 0.0)
        if got is None or abs(float(got) - float(want)) > 0.0005:
            problems.append("NAM %s is %r, expected base %r" % (sym, got, want))
    audiofile_bypassed = plugin_data["audiofile"].get("bypassed")
    if audiofile_bypassed is not True:
        problems.append("Audio File bypassed is %r, expected True so snapshot recall turns Enabled off" % (audiofile_bypassed,))
    if problems:
        raise PipelineError("snapshot verification failed: " + "; ".join(problems))

    compact_ttl = " ".join(ttl.split())
    arcs = [
        ("capture_1", "nam/input"),
        ("nam/output", "playback_1"),
        ("nam/output", "playback_2"),
        ("audiofile/lv2_audio_out_1", "playback_1"),
        ("audiofile/lv2_audio_out_2", "playback_2"),
    ]
    for src, dst in arcs:
        if ("ingen:tail <%s> ; ingen:head <%s> ." % (src, dst)) not in compact_ttl:
            problems.append("missing connection %s -> %s" % (src, dst))
    if "<" + NAM_URI + ">" not in ttl:
        problems.append("missing NAM 2.0 plugin prototype")
    if "<" + AUDIOFILE_PLUS_URI + ">" not in ttl:
        problems.append("missing Audio File Plus plugin prototype")

    bindings = re.findall(r"<([^>\s/]+/[^>\s]+)>\s*[^<]*?midi:binding \[([^\]]*)\]", ttl, flags=re.S)
    found = []
    for port_name, body in bindings:
        ch = re.search(r"midi:channel\s+(\d+)", body)
        cc = re.search(r"midi:controllerNumber\s+(\d+)", body)
        if ch and cc:
            found.append({"port": port_name, "channel": int(ch.group(1)), "controller": int(cc.group(1))})
    if len(found) != 1 or found[0] != {"port": "audiofile/enabled", "channel": 13, "controller": 63}:
        problems.append("expected exactly audiofile/enabled MIDI channel 13 CC 63, got %r" % (found,))
    if problems:
        raise PipelineError("saved TTL verification failed: " + "; ".join(problems))
    return {
        "snapshot_index": snap_idx,
        "current_snapshot": current_snapshot,
        "snapshot_count": len(snaps),
        "snapshot_names": [s.get("name") for s in snaps],
        "nam_path": nam_target,
        "audio_path": audio_target,
        "audio_ports": {k: audio_ports.get(k) for k in ("volume", "enabled", "host_sync", "loop_mode",
                                                            "seek", "loop_start", "loop_end",
                                                            "keep_loop_on_track", "quad_channels")},
        "nam_levels": {k: nam_ports.get(k) for k in ("input_level", "output_level")},
        "connections": ["%s -> %s" % pair for pair in arcs],
        "midi_binding": {"port": "audiofile/enabled", "channel": 13, "controller": 63,
                         "saved_in": os.path.basename(ttl_name)},
        "addressings_json_keys": sorted(addr.keys()),
        "ttl_name": ttl_name,
    }


def _read_sections_doc(path):
    if not os.path.isfile(path):
        raise PipelineError("sections.json not found: %s" % path)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError) as e:
        raise PipelineError("could not read %s: %s" % (path, e))
    entries = doc.get("sections") if isinstance(doc, dict) else None
    if not isinstance(entries, list) or not entries:
        raise PipelineError("%s has no sections list" % path)
    sections = []
    for idx, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise PipelineError("%s section %d is not an object" % (path, idx))
        name = str(entry.get("name") or "").strip()
        if not name:
            raise PipelineError("%s section %d has no name" % (path, idx))
        try:
            start = float(entry["start"])
            end = float(entry["end"])
        except (KeyError, TypeError, ValueError):
            raise PipelineError("%s section %r needs numeric start and end" % (path, name))
        if not (math.isfinite(start) and math.isfinite(end)) or start < 0.0 or end <= start:
            raise PipelineError("%s section %r has invalid range %.3f-%.3f" % (path, name, start, end))
        sections.append({"name": name, "start": start, "end": end})
    return sections


def _rehearsal_sections_ordered(sections):
    """Sort sections by start time and give repeated names an in-order suffix."""
    ordered = sorted(enumerate(sections), key=lambda pair: (pair[1]["start"], pair[1]["end"], pair[0]))
    counts = {}
    used = set()
    result = []
    for _idx, entry in ordered:
        original = entry["name"]
        counts[original] = counts.get(original, 0) + 1
        final = original if counts[original] == 1 else "%s (%d)" % (original, counts[original])
        while final in used:
            counts[original] += 1
            final = "%s (%d)" % (original, counts[original])
        used.add(final)
        item = dict(entry)
        item["original_name"] = original
        item["name"] = final
        result.append(item)
    return result


def _find_named_section(sections, wanted):
    wanted = (wanted or "").strip()
    exact = [entry for entry in sections
             if entry["name"] == wanted or entry.get("original_name") == wanted]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        raise PipelineError("section name %r is ambiguous in sections.json; use one of: %s" % (
            wanted, ", ".join(entry["name"] for entry in exact)))
    folded = [entry for entry in sections
              if entry["name"].casefold() == wanted.casefold()]
    if len(folded) == 1:
        return folded[0]
    raise PipelineError("section %r not found in sections.json; available: %s" % (
        wanted, ", ".join(entry["name"] for entry in sections)))


def _section_percent(seconds, length, label):
    if length <= 0.0:
        raise PipelineError("Audio File Plus reports track length %.6f s, cannot map %s" % (length, label))
    percent = 100.0 * seconds / length
    if percent < -0.01 or percent > 100.01:
        raise PipelineError("%s at %.3f s is outside Audio File Plus length %.3f s" % (label, seconds, length))
    return round(max(0.0, min(100.0, percent)), 6)


def _ui_host_port(base):
    parts = urllib.parse.urlsplit(base)
    return parts.hostname or PISTOMP_URL, parts.port or 80


def _read_ui_state(base, settle=0.8):
    host, port = _ui_host_port(base)
    ws = _WebSocket(host, port)
    try:
        time.sleep(settle)
        return list(ws.messages)
    finally:
        ws.close()


def _parse_audiofile_live(messages, instance=AUDIOFILE_INSTANCE):
    state = {"uri": None, "outputs": {}, "ports": {}, "parameters": {}}
    for msg in messages:
        if msg.startswith("add "):
            parts = msg.split(" ")
            if len(parts) >= 3 and parts[1] == instance:
                state["uri"] = parts[2]
            continue
        parsed = _parse_output_message(msg)
        if parsed and parsed[0] == instance:
            state["outputs"][parsed[1]] = parsed[2]
            continue
        parsed = _parse_patch_message(msg)
        if parsed and parsed["instance"] == instance:
            state["parameters"][parsed["uri"]] = (parsed["writable"], parsed["value"])
            continue
        if msg.startswith("param_set "):
            parts = msg.split(" ", 3)
            if len(parts) == 4 and parts[1] == instance:
                try:
                    state["ports"][parts[2]] = float(parts[3])
                except ValueError:
                    pass
    return state


def _read_audiofile_live(base, settle=0.8):
    return _parse_audiofile_live(_read_ui_state(base, settle=settle))


def _wait_audiofile_live(base, timeout=45.0, settle=0.7):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = _read_audiofile_live(base, settle=settle)
        if last.get("uri") not in (None, AUDIOFILE_PLUS_URI):
            raise PipelineError("Stage Backing uses %r instead of Audio File Plus (%s); rebuild the board" % (
                last.get("uri"), AUDIOFILE_PLUS_URI))
        length = float(last["outputs"].get("length", 0.0) or 0.0)
        channels = int(round(float(last["outputs"].get("num_channels", 0.0) or 0.0)))
        if length > 0.0 and channels > 0:
            return last
        time.sleep(0.45)
    raise PipelineError("Audio File Plus reported no file outputs after %.0f s: %r" % (timeout, last))


def cmd_section(args):
    song_dir = _song_dir(args)
    state = _load_state(song_dir)
    sections_arg = getattr(args, "sections", None) or "sections.json"
    sections_path = sections_arg if os.path.isabs(sections_arg) else os.path.join(song_dir, sections_arg)
    sections = _read_sections_doc(sections_path)
    start_info = _find_named_section(sections, args.start_section)
    end_info = _find_named_section(sections, args.end_section) if getattr(args, "end_section", None) else None
    start_seconds = float(start_info["start"])
    end_seconds = float(end_info["end"]) if end_info else None
    if end_seconds is not None and end_seconds <= start_seconds:
        raise PipelineError("loop end section %r ends at %.3f s, not after %r start %.3f s" % (
            end_info["name"], end_seconds, start_info["name"], start_seconds))
    loop = end_seconds is not None
    keep_loop = bool(getattr(args, "keep_loop_on_track", False))
    no_enable = bool(getattr(args, "no_enable", False))

    deploy = state.get("deploy") or {}
    audio_target = deploy.get("backing_target")
    if not audio_target:
        backing_path, _ = _resolve_backing(args, song_dir, state)
        audio_target = USER_FILES + "/" + AUDIO_FOLDER + "/" + os.path.basename(backing_path)
    song_title = os.path.basename(song_dir)
    snapshot_name = song_label(song_title)
    base, _, _ = _pistomp_hosts(args)
    opener = _opener()
    dry = bool(getattr(args, "dry_run", False))

    status, _, cur = _request(opener, "GET", base + "/pedalboard/current", timeout=20)
    current_bundle = cur.decode("utf-8", "replace").strip() if status == 200 else ""
    live = _read_audiofile_live(base, settle=0.8)
    path_now = live["parameters"].get(AUDIOFILE_PATH_PARAM, (0, ""))[1].strip()
    length_now = float(live["outputs"].get("length", 0.0) or 0.0)
    need_board = current_bundle != BOARD_BUNDLE
    need_snapshot = (need_board or live.get("uri") != AUDIOFILE_PLUS_URI
                     or path_now != audio_target)

    if dry:
        if length_now <= 0.0:
            raise PipelineError("dry-run needs %r loaded with Audio File Plus length output; run without --dry-run first" % song_title)
        pct_start = _section_percent(start_seconds, length_now, start_info["name"])
        pct_loop_end = _section_percent(end_seconds, length_now, end_info["name"]) if loop else 100.0
        print("dry-run: would load %s snapshot %r: %s" % (BOARD_TITLE, snapshot_name, need_snapshot))
        print("dry-run: would set host_sync 0, loop_mode 1, keep_loop_on_track %d, loop_start %s%%, loop_end %s%%, seek %s%%" % (
            int(keep_loop), 0.0 if not loop else pct_start, pct_loop_end, pct_start))
        return {"dry_run": True, "song": song_title, "length": length_now,
                "start_section": start_info["name"], "start_seconds": start_seconds,
                "start_percent": pct_start, "loop": loop,
                "loop_start_percent": pct_start if loop else 0.0,
                "loop_end_percent": pct_loop_end, "keep_loop_on_track": keep_loop}

    if need_board:
        _load_board(base, BOARD_BUNDLE, opener)
        time.sleep(1.2)
    if need_snapshot:
        snapshots = _json_request(opener, "GET", base + "/snapshot/list", timeout=20)
        names = {name: int(idx) for idx, name in snapshots.items()}
        legacy_names = _legacy_song_labels(song_title)
        snap_name = next((name for name in [snapshot_name, song_title] + sorted(legacy_names)
                          if name in names), getattr(args, "song", ""))
        if snap_name not in names:
            raise PipelineError("Stage Backing has no snapshot named %r: %r" % (snapshot_name, snapshots))
        ok = _json_request(opener, "GET", base + "/snapshot/load?id=%d" % names[snap_name], timeout=30)
        if ok is False:
            raise PipelineError("MOD-UI refused to load snapshot %r" % snap_name)
        time.sleep(0.8)

    host, port = _ui_host_port(base)
    sender = _WebSocket(host, port)
    time.sleep(0.4)
    observer = _WebSocket(host, port)
    time.sleep(0.5)
    try:
        if not no_enable:
            _modui_param_set(sender, observer, AUDIOFILE_INSTANCE + "/:bypass", 0)
        live = _read_audiofile_live(base, settle=0.6)
        path_now = live["parameters"].get(AUDIOFILE_PATH_PARAM, (0, ""))[1].strip()
        if path_now != audio_target:
            _modui_patch_set(sender, observer, AUDIOFILE_INSTANCE, AUDIOFILE_PATH_PARAM, audio_target)
            time.sleep(0.25)
            if not no_enable:
                _modui_param_set(sender, observer, AUDIOFILE_INSTANCE + "/:bypass", 0)
        live = _wait_audiofile_live(base, timeout=45.0)
        length = float(live["outputs"]["length"])
        pct_start = _section_percent(start_seconds, length, start_info["name"])
        if loop:
            pct_loop_start = pct_start
            pct_loop_end = _section_percent(end_seconds, length, end_info["name"])
        else:
            pct_loop_start = 0.0
            pct_loop_end = 100.0
        if loop and pct_loop_end <= pct_loop_start:
            raise PipelineError("loop range %.6f%%-%.6f%% is empty" % (pct_loop_start, pct_loop_end))

        for sym, value in (("host_sync", 0.0), ("loop_mode", 1.0),
                           ("keep_loop_on_track", 1.0 if keep_loop else 0.0),
                           ("loop_start", pct_loop_start), ("loop_end", pct_loop_end)):
            echo = _modui_param_set(sender, observer, AUDIOFILE_INSTANCE + "/" + sym, value)
            print("Audio File Plus %s=%s: %s" % (sym, value, echo))
        # mod-host ignores a port write equal to the port's previous value, so a
        # repeated seek to the last cue would not move after loop edits reset the
        # transport. Nudge seek to another value first, then set the target.
        seek_nudge = 0.0 if abs(pct_start) > 0.000001 else 100.0
        _modui_param_set(sender, observer, AUDIOFILE_INSTANCE + "/seek", seek_nudge)
        echo = _modui_param_set(sender, observer, AUDIOFILE_INSTANCE + "/seek", pct_start)
        print("Audio File Plus seek=%s: %s" % (pct_start, echo))

        time.sleep(0.4)
        verify = _read_audiofile_live(base, settle=0.6)
        expected_ports = {"host_sync": 0.0, "loop_mode": 1.0,
                          "keep_loop_on_track": 1.0 if keep_loop else 0.0,
                          "loop_start": pct_loop_start, "loop_end": pct_loop_end, "seek": pct_start}
        for sym, want in expected_ports.items():
            got = verify["ports"].get(sym)
            if got is None or abs(got - want) > 0.001:
                raise PipelineError("Audio File Plus %s read back %r, expected %.6f" % (sym, got, want))

        samples = []
        if not no_enable:
            tol_loop = max(0.35, 1.0 * 100.0 / length)
            tol_jump = max(0.8, 5.0 * 100.0 / length)
            interval = max(0.0, float(getattr(args, "verify_seconds", 1.5)))
            first_pos = verify["outputs"].get("position")
            if first_pos is not None:
                if loop:
                    if not (pct_loop_start - tol_loop <= first_pos <= pct_loop_end + tol_loop):
                        first_pos = None
                elif not (pct_start - tol_jump <= first_pos <= pct_start + tol_jump):
                    first_pos = None
            probe = verify
            if first_pos is None:
                deadline = time.time() + max(3.0, interval + 1.5)
                while time.time() < deadline:
                    probe = _read_audiofile_live(base, settle=0.45)
                    pos = probe["outputs"].get("position")
                    if pos is not None:
                        if loop:
                            if pct_loop_start - tol_loop <= pos <= pct_loop_end + tol_loop:
                                first_pos = pos
                                break
                        elif pct_start - tol_jump <= pos <= pct_start + tol_jump:
                            first_pos = pos
                            break
                    time.sleep(0.15)
            if first_pos is None:
                raise PipelineError("seek to %.6f%% did not move the playhead; last position %r (expected near %.6f%%)" % (
                    pct_start, probe["outputs"].get("position") if probe else None, pct_start))
            samples.append(round(first_pos, 5))
            end_wait = time.time() + interval
            while time.time() < end_wait:
                probe = _read_audiofile_live(base, settle=0.45)
                pos = probe["outputs"].get("position")
                if pos is not None:
                    samples.append(round(pos, 5))
                    if loop and not (pct_loop_start - tol_loop <= pos <= pct_loop_end + tol_loop):
                        raise PipelineError("playhead %.5f%% escaped loop %.6f%%-%.6f%% (tolerance %.2f%%)" % (
                            pos, pct_loop_start, pct_loop_end, tol_loop))
                time.sleep(0.1)
        print("Section %r: %.3f-%.3f s -> seek %.6f%%" % (
            start_info["name"], start_seconds, start_info["end"], pct_start))
        if loop:
            print("A/B loop %r..%r: %.3f-%.3f s -> loop_start %.6f%%, loop_end %.6f%%, keep_loop_on_track %d" % (
                start_info["name"], end_info["name"], start_seconds, end_seconds,
                pct_loop_start, pct_loop_end, int(keep_loop)))
        else:
            print("Loop reset to full track 0-100%; keep_loop_on_track 0")
        if samples:
            print("Playhead samples (percent): %s" % ", ".join("%.4f" % v for v in samples))
        return {
            "song": song_title,
            "length": length,
            "snapshot_loaded": need_snapshot,
            "start_section": start_info["name"],
            "start_seconds": start_seconds,
            "start_percent": pct_start,
            "loop": loop,
            "end_section": end_info["name"] if end_info else None,
            "end_seconds": end_seconds,
            "loop_start_percent": pct_loop_start,
            "loop_end_percent": pct_loop_end,
            "keep_loop_on_track": keep_loop,
            "ports": expected_ports,
            "position_samples": samples,
        }
    finally:
        observer.close()
        sender.close()


def _run_fresh_backup(hostname, backups_dir):
    import importlib.util
    mod_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pistomp_backup.py")
    if not os.path.isfile(mod_path):
        raise PipelineError("pistomp_backup.py is missing beside guitar_pipeline.py: %s" % mod_path)
    spec = importlib.util.spec_from_file_location("pistomp_backup", mod_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    # Keep the folder name short: deep NAM model paths stay readable in Windows
    # tools that do not use extended-length paths.
    base = os.path.join(backups_dir, "pistomp-%s" % stamp)
    out = base
    n = 2
    while os.path.exists(out):
        out = "%s-%d" % (base, n)
        n += 1
    rc = mod.main(["--host", hostname, "--out", out])
    if rc != 0:
        raise PipelineError("Pi-Stomp backup failed with exit code %r" % (rc,))
    manifest_path = os.path.join(out, "backup-manifest.json")
    with open(manifest_path, "r", encoding="utf-8") as fh:
        manifest = json.load(fh)
    return {
        "dir": out,
        "manifest": manifest_path,
        "archive": os.path.join(out, manifest["restore_archive"]["path"]),
        "archive_sha256": manifest["restore_archive"]["sha256"],
        "created_utc": manifest.get("created_utc"),
        "boards": len(manifest.get("boards", {}).get("all", [])),
    }


def _documents_dir():
    # Windows redirects Documents to OneDrive on this PC; ask the shell for the real
    # known folder instead of assuming ~/Documents so MOD Desktop's files are found.
    if os.name == "nt":
        try:
            import ctypes
            import ctypes.wintypes
            import uuid as _uuid

            class _Guid(ctypes.Structure):
                _fields_ = [
                    ("Data1", ctypes.c_ulong),
                    ("Data2", ctypes.c_ushort),
                    ("Data3", ctypes.c_ushort),
                    ("Data4", ctypes.c_ubyte * 8),
                ]

            guid = _Guid.from_buffer_copy(_uuid.UUID("{FDD39AD0-238F-46AF-ADB4-6C85480369C7}").bytes_le)
            ptr = ctypes.c_wchar_p()
            shell32 = ctypes.windll.shell32
            shell32.SHGetKnownFolderPath.argtypes = [
                ctypes.POINTER(_Guid), ctypes.wintypes.DWORD,
                ctypes.wintypes.HANDLE, ctypes.POINTER(ctypes.c_wchar_p),
            ]
            shell32.SHGetKnownFolderPath.restype = ctypes.c_long
            if shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(ptr)) == 0 and ptr.value:
                path = ptr.value
                ctypes.windll.ole32.CoTaskMemFree(ptr)
                return path
        except Exception:
            pass
    return os.path.join(os.path.expanduser("~"), "Documents")


def _desktop_install_dir(args):
    return os.path.normpath(
        getattr(args, "mod_desktop_dir", None) or os.environ.get("MOD_DESKTOP_DIR") or DESKTOP_DEFAULT_DIR)


def _desktop_data_dir():
    env = os.environ.get("MOD_DATA_DIR")
    if env:
        return os.path.normpath(env)
    candidates = [os.path.join(_documents_dir(), "MOD Desktop")]
    for key in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        root = os.environ.get(key)
        if root:
            candidates.append(os.path.join(root, "Documents", "MOD Desktop"))
    candidates.append(os.path.join(os.path.expanduser("~"), "Documents", "MOD Desktop"))
    seen = set()
    for candidate in candidates:
        norm = os.path.normpath(candidate)
        if norm in seen:
            continue
        seen.add(norm)
        if os.path.isdir(norm):
            return norm
    return os.path.normpath(candidates[0])


def _desktop_paths(args):
    data_dir = getattr(args, "mod_data_dir", None) or _desktop_data_dir()
    user_files = (getattr(args, "user_files", None) or os.environ.get("MOD_USER_FILES_DIR")
                  or os.path.join(data_dir, "user-files"))
    pedalboards = (getattr(args, "pedalboards_dir", None) or os.environ.get("MOD_USER_PEDALBOARDS_DIR")
                   or os.path.join(data_dir, "pedalboards"))
    return {
        "data_dir": os.path.normpath(data_dir),
        "user_files": os.path.normpath(user_files),
        "pedalboards": os.path.normpath(pedalboards),
    }


def _desktop_plugin_uris(mod_desktop_dir):
    """Return the LV2 plugin URIs the installed MOD Desktop exposes."""
    plugins_dir = os.path.join(mod_desktop_dir, "plugins")
    uris = set()
    if not os.path.isdir(plugins_dir):
        return uris
    for name in sorted(os.listdir(plugins_dir)):
        if not name.endswith(".lv2"):
            continue
        manifest = os.path.join(plugins_dir, name, "manifest.ttl")
        if not os.path.isfile(manifest):
            continue
        try:
            with open(manifest, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            continue
        for subject in re.findall(r"<([^<>\s]+)>", text):
            if subject.startswith(("http://", "https://", "urn:")):
                uris.add(subject)
    return uris


def _desktop_capabilities(args):
    install_dir = _desktop_install_dir(args)
    paths = _desktop_paths(args)
    info = {
        "available": False,
        "mod_desktop_dir": install_dir,
        "paths": paths,
        "uris": set(),
        "nam_ttl": None,
        "reason": None,
    }
    if not os.path.isdir(install_dir):
        info["reason"] = "MOD Desktop install folder not found at %s" % install_dir
        return info
    try:
        info["nam_ttl"] = _check_desktop_nam_ttl(install_dir)
    except PipelineError as e:
        info["reason"] = str(e)
        return info
    uris = _desktop_plugin_uris(install_dir)
    info["uris"] = uris
    if NAM_URI not in uris:
        info["reason"] = "MOD Desktop at %s has no Neural Amp Modeler plugin" % install_dir
        return info
    if AUDIOFILE_URI not in uris and AUDIOFILE_PLUS_URI not in uris:
        info["reason"] = "MOD Desktop at %s has no Audio File plugin" % install_dir
        return info
    if not os.path.isdir(paths["data_dir"]):
        info["reason"] = "MOD Desktop data folder not found at %s" % paths["data_dir"]
        return info
    if not os.path.isdir(paths["user_files"]) and not os.path.isdir(os.path.dirname(paths["user_files"])):
        info["reason"] = "MOD Desktop user-files folder not found at %s" % paths["user_files"]
        return info
    if not os.path.isdir(paths["pedalboards"]) and not os.path.isdir(os.path.dirname(paths["pedalboards"])):
        info["reason"] = "MOD Desktop pedalboards folder not found at %s" % paths["pedalboards"]
        return info
    info["available"] = True
    return info


def _check_desktop_nam_ttl(mod_desktop_dir):
    ttl = os.path.join(mod_desktop_dir, "plugins", "neural_amp_modeler.lv2", "neural_amp_modeler.ttl")
    if not os.path.isfile(ttl):
        raise PipelineError(
            "MOD Desktop NAM plugin TTL not found at %s; install MOD Desktop 0.14.4 (NAM 2.x) first" % ttl)
    with open(ttl, "r", encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    m = re.search(r"lv2:minorVersion\s+(\d+)", text)
    minor = int(m.group(1)) if m else None
    if minor is None or minor < 2:
        raise PipelineError(
            "MOD Desktop's Neural Amp Modeler at %s reports lv2:minorVersion %s; 2 or higher is required "
            "for A2 captures (MOD Desktop 0.14.4). Refusing to write." % (ttl, minor if minor is not None else "missing"))
    return {"path": ttl, "minor_version": minor}


def _safe_rel_name(name):
    name = name.replace("\\", "/")
    while name.startswith("./"):
        name = name[2:]
    name = name.lstrip("/")
    parts = [part for part in name.split("/") if part not in ("", ".")]
    if not parts or any(part == ".." for part in parts):
        return None
    return "/".join(parts)


def _bundle_member_rel(name, bundle_names=DESKTOP_BUNDLE_NAME):
    clean = _safe_rel_name(name)
    if not clean:
        return None
    if isinstance(bundle_names, str):
        bundle_names = (bundle_names,)
    parts = clean.split("/")
    idx = None
    for bundle_name in bundle_names:
        try:
            idx = parts.index(bundle_name)
        except ValueError:
            continue
        break
    if idx is None:
        return None
    rel_parts = parts[idx + 1:]
    if not rel_parts:
        return None
    return "/".join(rel_parts)


def _extract_bundle_archive(archive, dest_dir, bundle_names=DESKTOP_BUNDLE_NAME, skip_suffixes=()):
    os.makedirs(dest_dir, exist_ok=True)
    if isinstance(bundle_names, str):
        bundle_names = (bundle_names,)
    skip_suffixes = tuple(suffix.lower() for suffix in skip_suffixes)
    count = 0
    if archive.lower().endswith(".zip"):
        with zipfile.ZipFile(archive) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                rel = _bundle_member_rel(info.filename, bundle_names)
                if not rel or (skip_suffixes and rel.lower().endswith(skip_suffixes)):
                    continue
                target = os.path.join(dest_dir, *rel.split("/"))
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with zf.open(info) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
                count += 1
    else:
        with tarfile.open(archive, "r:*") as tf:
            for member in tf.getmembers():
                if member.isdir():
                    continue
                if not member.isfile():
                    raise PipelineError("unsupported member in bundle archive: %r" % member.name)
                rel = _bundle_member_rel(member.name, bundle_names)
                if not rel or (skip_suffixes and rel.lower().endswith(skip_suffixes)):
                    continue
                target = os.path.join(dest_dir, *rel.split("/"))
                os.makedirs(os.path.dirname(target), exist_ok=True)
                src = tf.extractfile(member)
                with open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
                count += 1
    if count == 0 or not os.path.isfile(os.path.join(dest_dir, "snapshots.json")):
        raise PipelineError("archive %s has no %s bundle with snapshots.json" % (
            archive, " or ".join(bundle_names)))


def _fetch_pistomp_bundle(base, candidates, opener, timeout):
    attempts = []
    for bundle_path in candidates:
        if not bundle_path:
            continue
        url = base + "/pedalboard/pack_bundle/?bundlepath=" + urllib.parse.quote(bundle_path, safe="/")
        try:
            status, _, data = _request(opener, "GET", url, timeout=timeout)
        except PipelineError as e:
            attempts.append("%s: %s" % (bundle_path, e))
            continue
        if status == 200:
            return url, data
        attempts.append("%s: HTTP %s" % (bundle_path, status))
    raise PipelineError("; ".join(attempts) or "no bundle path supplied")


def _load_desktop_bundle_source(args, temp_root):
    names = (DESKTOP_BUNDLE_NAME, LEGACY_DESKTOP_BUNDLE_NAME)
    source = getattr(args, "bundle_source", None)
    if source:
        src, found = _find_local_bundle_source(source, names)
        if found is not None:
            return src, found
        bundle_dir = os.path.join(temp_root, "bundle")
        _extract_bundle_archive(
            src, bundle_dir, names,
            skip_suffixes=(".flac", ".wav", ".mp3", ".ogg", ".nam", ".aif", ".aiff"))
        return src, bundle_dir

    base, _, _ = _pistomp_hosts(args)
    opener = _opener()
    try:
        url, data = _fetch_pistomp_bundle(
            base, (BOARD_BUNDLE, LEGACY_BOARD_BUNDLE), opener, 180)
    except PipelineError as e:
        raise PipelineError(
            "could not read %s from the Pi-Stomp (%s); pass --bundle-source with a local backup or bundle"
            % (BOARD_BUNDLE, e))
    archive = os.path.join(temp_root, "source.tar.gz")
    with open(archive, "wb") as fh:
        fh.write(data)
    bundle_dir = os.path.join(temp_root, "bundle")
    _extract_bundle_archive(
        archive, bundle_dir, names,
        skip_suffixes=(".flac", ".wav", ".mp3", ".ogg", ".nam", ".aif", ".aiff"))
    return url, bundle_dir


def _find_local_bundle_source(source, bundle_names):
    src = os.path.abspath(os.path.expanduser(source))
    if not os.path.exists(src):
        raise PipelineError("bundle source not found: %s" % src)
    if not os.path.isdir(src):
        return src, None
    candidates = []
    if os.path.basename(src.rstrip("\\/")) in bundle_names:
        candidates.append(src)
    for bundle_name in bundle_names:
        candidates += [
            os.path.join(src, "data", ".pedalboards", bundle_name),
            os.path.join(src, ".pedalboards", bundle_name),
            os.path.join(src, bundle_name),
        ]
    candidates.append(src)
    for candidate in candidates:
        if os.path.isdir(candidate) and os.path.isfile(os.path.join(candidate, "snapshots.json")):
            return src, candidate
    raise PipelineError("no %s bundle with snapshots.json found in %s" % (
        " or ".join(bundle_names), src))


def _load_desktop_rehearsal_source(args, temp_root):
    names = (BAND_BUNDLE_NAME, LEGACY_BAND_BUNDLE_NAME,
             DESKTOP_BAND_BUNDLE_NAME, LEGACY_DESKTOP_BAND_BUNDLE_NAME)
    source = getattr(args, "rehearsal_bundle_source", None)
    if source:
        src, bundle_dir = _find_local_bundle_source(source, names)
        if bundle_dir is not None:
            return src, bundle_dir
        bundle_dir = os.path.join(temp_root, "rehearsal-bundle")
        _extract_bundle_archive(
            src, bundle_dir, names,
            skip_suffixes=(".flac", ".wav", ".mp3", ".ogg", ".nam", ".aif", ".aiff"))
        return src, bundle_dir
    base, _, _ = _pistomp_hosts(args)
    explicit = getattr(args, "rehearsal_bundle", None)
    candidates = (explicit,) if explicit else (BAND_BUNDLE, LEGACY_BAND_BUNDLE)
    opener = _opener()
    try:
        url, data = _fetch_pistomp_bundle(base, candidates, opener, 300)
    except PipelineError as e:
        raise PipelineError(
            "could not read %s from the Pi-Stomp (%s); pass --rehearsal-bundle-source with a local backup or bundle"
            % (explicit or BAND_BUNDLE, e))
    archive = os.path.join(temp_root, "rehearsal-source.tar.gz")
    with open(archive, "wb") as fh:
        fh.write(data)
    bundle_dir = os.path.join(temp_root, "rehearsal-bundle")
    _extract_bundle_archive(
        archive, bundle_dir, names,
        skip_suffixes=(".flac", ".wav", ".mp3", ".ogg", ".nam", ".aif", ".aiff"))
    return url, bundle_dir


def _read_bundle_tree(root):
    files = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        filenames.sort()
        for name in filenames:
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            with open(full, "rb") as fh:
                files[rel] = fh.read()
    return files


def _snapshot_plugin(snapshot, instance):
    data = snapshot.setdefault("data", {})
    plugin = data.get(instance)
    if not isinstance(plugin, dict):
        plugin = {}
        data[instance] = plugin
    return plugin


def _snapshot_param(plugin, uri):
    params = plugin.get("parameters")
    if not isinstance(params, dict):
        params = {}
        plugin["parameters"] = params
    entry = params.get(uri)
    if isinstance(entry, list) and entry:
        return entry[0], entry
    if isinstance(entry, str):
        return entry, None
    return "", None


def _snapshot_set_param(plugin, uri, value):
    params = plugin.setdefault("parameters", {})
    entry = params.get(uri)
    if isinstance(entry, list) and entry:
        changed = list(entry)
        changed[0] = value
        params[uri] = changed
    elif isinstance(entry, str):
        params[uri] = [value, "p"]
    else:
        params[uri] = [value, "p"]


def _rewrite_desktop_snapshots(doc, song_title, user_files, nam_target, audio_target):
    snapshot_name = song_label(song_title)
    legacy_names = _legacy_song_labels(song_title) - {snapshot_name}
    snaps = doc.get("snapshots")
    if not isinstance(snaps, list) or not snaps:
        raise PipelineError("bundle snapshots.json has no snapshots list")
    # The empty Default snapshot is dropped so the board opens on a song
    # snapshot; a board whose Default was already removed is accepted as is.
    base_snap = next((s for s in snaps if s.get("name") == "Default"), snaps[0])
    for snap in snaps:
        if isinstance(snap, dict):
            _desktop_prune_snapshot_data(snap, ("nam", "audiofile"))
    base_nam_ports = ((base_snap.get("data") or {}).get("nam") or {}).get("ports") or {}
    prefix = USER_FILES.rstrip("/") + "/"

    def win_from_old(old):
        rel_parts = [p for p in old[len(prefix):].split("/") if p]
        return os.path.normpath(os.path.join(user_files, *rel_parts))

    created = False
    song_snap = next((s for s in snaps if s.get("name") == snapshot_name), None)
    if song_snap is None:
        legacy_matches = [s for s in snaps if s.get("name") in legacy_names]
        if len(legacy_matches) > 1:
            raise PipelineError("bundle snapshots.json has old song snapshots %r" % (
                [s.get("name") for s in legacy_matches],))
        if legacy_matches:
            song_snap = legacy_matches[0]
            song_snap["name"] = snapshot_name
        else:
            song_snap = copy.deepcopy(base_snap)
            song_snap["name"] = snapshot_name
            snaps.append(song_snap)
            created = True
    snaps[:] = [s for s in snaps if s.get("name") != "Default"]
    snaps[:] = [s for s in snaps if s is song_snap or s.get("name") not in legacy_names]
    matches = [i for i, s in enumerate(snaps) if s.get("name") == snapshot_name]
    if len(matches) != 1:
        raise PipelineError("bundle snapshots.json has %d snapshots named %r" % (len(matches), snapshot_name))
    song_index = matches[0]
    doc["current"] = song_index

    for snap in snaps:
        name = snap.get("name")
        nam = _snapshot_plugin(snap, "nam")
        audio = _snapshot_plugin(snap, "audiofile")
        for plugin, uri in ((nam, NAM_MODEL_PARAM), (audio, AUDIOFILE_PATH_PARAM)):
            old, _ = _snapshot_param(plugin, uri)
            if old.startswith(prefix):
                _snapshot_set_param(plugin, uri, win_from_old(old))
        if name == snapshot_name:
            _snapshot_set_param(nam, NAM_MODEL_PARAM, os.path.normpath(nam_target))
            nam["bypassed"] = False
            nam_ports = nam.setdefault("ports", {})
            nam_ports["input_level"] = float(base_nam_ports.get("input_level", 0.0))
            nam_ports["output_level"] = float(base_nam_ports.get("output_level", 0.0))
            nam_ports["quality_scale"] = 1.0
            _snapshot_set_param(audio, AUDIOFILE_PATH_PARAM, os.path.normpath(audio_target))
            audio["bypassed"] = True
            audio_ports = audio.setdefault("ports", {})
            audio_ports["enabled"] = 0.0
            audio_ports["volume"] = 100.0
            audio_ports["host_sync"] = 0.0
            audio_ports["loop_mode"] = 1.0
        _desktop_set_snapshot_note(snap, STAGE_NOTE_TEXT)

    return {
        "created_snapshot": created,
        "snapshot_index": song_index,
        "snapshot_names": [s.get("name") for s in snaps],
        "note": _desktop_note_record(STAGE_NOTE_TEXT),
        "nam_levels": {
            "input_level": float(base_nam_ports.get("input_level", 0.0)),
            "output_level": float(base_nam_ports.get("output_level", 0.0)),
        },
    }


def _bundle_files_sha256(files):
    digest = hashlib.sha256()
    for rel in sorted(files):
        digest.update(rel.encode("utf-8") + b"\0")
        digest.update(hashlib.sha256(files[rel]).hexdigest().encode("ascii") + b"\n")
    return digest.hexdigest()


def _bundle_is_unchanged(files, target_dir):
    if not os.path.isdir(target_dir):
        return False
    existing = _read_bundle_tree(target_dir)
    if set(existing) != set(files):
        return False
    return all(existing[rel] == data for rel, data in files.items())


def _write_desktop_bundle_in_place(files, target_dir):
    existing = _read_bundle_tree(target_dir) if os.path.isdir(target_dir) else {}
    temps = []
    try:
        for rel in sorted(files):
            full = os.path.join(target_dir, *rel.split("/"))
            os.makedirs(os.path.dirname(full), exist_ok=True)
            tmp = "%s.tmp-%d-%s" % (full, os.getpid(), uuid.uuid4().hex[:8])
            temps.append(tmp)
            with open(tmp, "wb") as fh:
                fh.write(files[rel])
            os.replace(tmp, full)
        for rel in sorted(existing):
            if rel in files:
                continue
            full = os.path.join(target_dir, *rel.split("/"))
            if os.path.isfile(full):
                try:
                    os.remove(full)
                except OSError:
                    pass
    except Exception:
        for rel, data in existing.items():
            try:
                full = os.path.join(target_dir, *rel.split("/"))
                os.makedirs(os.path.dirname(full), exist_ok=True)
                with open(full, "wb") as fh:
                    fh.write(data)
            except OSError:
                pass
        for rel in files:
            if rel in existing:
                continue
            try:
                full = os.path.join(target_dir, *rel.split("/"))
                if os.path.isfile(full):
                    os.remove(full)
            except OSError:
                pass
        raise
    finally:
        for tmp in temps:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass


def _write_desktop_bundle(files, target_dir):
    parent = os.path.dirname(target_dir)
    os.makedirs(parent, exist_ok=True)
    bundle_label = os.path.basename(target_dir.rstrip("\\/"))
    tmpdir = os.path.join(parent, ".%s.tmp-%d-%s" % (bundle_label, os.getpid(), uuid.uuid4().hex[:8]))
    os.makedirs(tmpdir)
    backup = None
    try:
        for rel in sorted(files):
            full = os.path.join(tmpdir, *rel.split("/"))
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "wb") as fh:
                fh.write(files[rel])
        if os.path.exists(target_dir):
            backup = os.path.join(parent, ".%s.old-%s" % (bundle_label, uuid.uuid4().hex[:8]))
            try:
                os.replace(target_dir, backup)
            except OSError:
                # MOD Desktop keeps its loaded pedalboard folder open on Windows,
                # which blocks renaming the folder; update its files in place instead.
                if not os.path.isdir(target_dir):
                    raise
                _write_desktop_bundle_in_place(files, target_dir)
                shutil.rmtree(tmpdir, ignore_errors=True)
                return
        try:
            os.replace(tmpdir, target_dir)
        except Exception:
            if backup and not os.path.exists(target_dir):
                os.replace(backup, target_dir)
                backup = None
            raise
        if backup:
            shutil.rmtree(backup, ignore_errors=True)
    finally:
        if os.path.exists(tmpdir):
            shutil.rmtree(tmpdir, ignore_errors=True)


def _desktop_manifest_text(ttl_name):
    return (
        "@prefix ingen: <http://drobilla.net/ns/ingen#> .\n"
        "@prefix lv2:   <http://lv2plug.in/ns/lv2core#> .\n"
        "@prefix pedal: <http://moddevices.com/ns/modpedal#> .\n"
        "@prefix rdfs:  <http://www.w3.org/2000/01/rdf-schema#> .\n\n"
        "<%s>\n"
        "    lv2:prototype ingen:GraphPrototype ;\n"
        "    a lv2:Plugin ,\n"
        "        ingen:Graph ,\n"
        "        pedal:Pedalboard ;\n"
        "    rdfs:seeAlso <%s> .\n" % (ttl_name, ttl_name)
    )


def _migrate_desktop_board_dir(pedalboards_dir, old_name, new_name, title, note_text,
                               legacy_title=None):
    """Rename a MOD Desktop board folder and main TTL while keeping snapshots."""
    old_dir = os.path.join(pedalboards_dir, old_name)
    new_dir = os.path.join(pedalboards_dir, new_name)
    if not os.path.isdir(old_dir):
        if os.path.isdir(new_dir):
            return {"status": "already", "bundle": new_dir}
        raise PipelineError("MOD Desktop board folder not found: %s" % old_dir)
    if os.path.exists(new_dir):
        raise PipelineError("both %s and %s exist; resolve before migrating" % (old_dir, new_dir))
    snapshots_path = os.path.join(old_dir, "snapshots.json")
    if not os.path.isfile(snapshots_path):
        raise PipelineError("board folder has no snapshots.json: %s" % old_dir)
    with open(snapshots_path, "r", encoding="utf-8") as fh:
        snap_doc = json.load(fh)
    if not isinstance(snap_doc, dict) or not isinstance(snap_doc.get("snapshots"), list):
        raise PipelineError("board snapshots.json has no snapshots list: %s" % snapshots_path)
    before_names = [snap.get("name") for snap in snap_doc["snapshots"] if isinstance(snap, dict)]
    before_current = snap_doc.get("current")
    addr_path = os.path.join(old_dir, "addressings.json")
    addr_before = None
    if os.path.isfile(addr_path):
        with open(addr_path, "rb") as fh:
            addr_before = fh.read()
    new_ttl_name = os.path.splitext(new_name)[0] + ".ttl"
    old_ttl_name = os.path.splitext(old_name)[0] + ".ttl"
    ttl_candidates = sorted(
        name for name in os.listdir(old_dir)
        if name.endswith(".ttl") and name != "manifest.ttl"
        and os.path.isfile(os.path.join(old_dir, name)))
    if not ttl_candidates:
        raise PipelineError("board folder has no main TTL: %s" % old_dir)
    # The manifest names the graph the app actually loads; a leftover TTL from an
    # earlier name can still carry the old title and must not win the pick.
    manifest_ttl = None
    manifest_path = os.path.join(old_dir, "manifest.ttl")
    if os.path.isfile(manifest_path):
        with open(manifest_path, "r", encoding="utf-8", errors="replace") as fh:
            manifest_match = re.search(r'<([^<>/]+\.ttl)>', fh.read())
        if manifest_match and manifest_match.group(1) in ttl_candidates:
            manifest_ttl = manifest_match.group(1)
    preferred_order = []
    for preferred in (manifest_ttl, new_ttl_name, old_ttl_name):
        if preferred and preferred not in preferred_order:
            preferred_order.append(preferred)
    titles = {title, legacy_title} - {None}
    main_ttl = None
    main_text = None
    for preferred in preferred_order:
        if preferred in ttl_candidates:
            with open(os.path.join(old_dir, preferred), "r", encoding="utf-8", errors="replace") as fh:
                candidate_text = fh.read()
            if any(re.search(r'doap:name\s+"%s"' % re.escape(item), candidate_text)
                   for item in titles):
                main_ttl, main_text = preferred, candidate_text
                break
    if main_text is None:
        for name in ttl_candidates:
            with open(os.path.join(old_dir, name), "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            if any(re.search(r'doap:name\s+"%s"' % re.escape(item), text) for item in titles):
                main_ttl, main_text = name, text
                break
    if main_text is None:
        main_ttl = old_ttl_name if old_ttl_name in ttl_candidates else ttl_candidates[0]
        with open(os.path.join(old_dir, main_ttl), "r", encoding="utf-8", errors="replace") as fh:
            main_text = fh.read()
    renamed_ttl = _ttl_set_board_title(main_text, title)
    files = {}
    for dirpath, dirnames, filenames in os.walk(old_dir):
        dirnames.sort()
        filenames.sort()
        for name in filenames:
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, old_dir).replace(os.sep, "/")
            if "/" not in rel and rel.endswith(".ttl"):
                continue
            if rel in ("snapshots.json", "addressings.json"):
                continue
            with open(full, "rb") as fh:
                files[rel] = fh.read()
    files[new_ttl_name] = renamed_ttl.encode("utf-8")
    files["manifest.ttl"] = _desktop_manifest_text(new_ttl_name).encode("utf-8")
    for snap in snap_doc["snapshots"]:
        if isinstance(snap, dict):
            _desktop_set_snapshot_note(snap, note_text)
    files["snapshots.json"] = (
        json.dumps(snap_doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    if addr_before is not None:
        files["addressings.json"] = addr_before
    _write_desktop_bundle(files, new_dir)
    after_names = [snap.get("name") for snap in snap_doc["snapshots"] if isinstance(snap, dict)]
    if after_names != before_names or snap_doc.get("current") != before_current:
        raise PipelineError("migrated snapshots changed in %s" % old_dir)
    shutil.rmtree(old_dir)
    return {
        "status": "migrated",
        "bundle": new_dir,
        "ttl_name": new_ttl_name,
        "snapshot_count": len(after_names),
        "snapshot_names": after_names,
        "current": snap_doc.get("current"),
        "addressings_preserved": addr_before is not None,
    }


def _verify_desktop_bundle(bundle_dir, song_title, nam_target, audio_target, expected):
    snapshot_name = song_label(song_title)
    problems = []
    ttl = None
    ttl_name = None
    for name in sorted(os.listdir(bundle_dir)):
        if not name.endswith(".ttl") or name == "manifest.ttl":
            continue
        path = os.path.join(bundle_dir, name)
        if not os.path.isfile(path):
            continue
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        if re.search(r'doap:name\s+"%s"' % re.escape(BOARD_TITLE), text):
            ttl_name, ttl = name, text
            break
    if ttl is None:
        raise PipelineError("staged bundle has no main TTL naming %r" % BOARD_TITLE)
    compact_ttl = " ".join(ttl.split())
    if not re.search(r'doap:name\s+"%s"' % re.escape(BOARD_TITLE), ttl):
        problems.append("TTL title is not %r" % BOARD_TITLE)
    chunks = _ttl_split(ttl)
    instances = _ttl_plugin_instances(chunks)
    allowed_instances = {
        "nam": (NAM_URI,),
        "audiofile": (AUDIOFILE_URI, AUDIOFILE_PLUS_URI),
        NOTES_INSTANCE: (NOTES_URI,),
    }
    for inst, uri in sorted(instances.items()):
        if inst not in allowed_instances:
            problems.append("unexpected plugin block <%s> (%s)" % (inst, uri))
        elif uri not in allowed_instances[inst]:
            problems.append("plugin block <%s> has unexpected prototype %s" % (inst, uri))
    for required in ("nam", "audiofile", NOTES_INSTANCE):
        if required not in instances:
            problems.append("TTL lacks the %s plugin block" % required)
    if ("<" + NAM_URI + ">") not in ttl:
        problems.append("missing NAM 2.0 plugin prototype")
    if ("<" + AUDIOFILE_URI + ">") not in ttl and ("<" + AUDIOFILE_PLUS_URI + ">") not in ttl:
        problems.append("missing Audio File plugin prototype")
    if ("<" + NOTES_URI + ">") not in ttl:
        problems.append("missing Notes documentation plugin prototype")
    arcs = [
        ("capture_1", "nam/input"),
        ("nam/output", "playback_1"),
        ("nam/output", "playback_2"),
        ("audiofile/lv2_audio_out_1", "playback_1"),
        ("audiofile/lv2_audio_out_2", "playback_2"),
    ]
    for src, dst in arcs:
        if ("ingen:tail <%s> ; ingen:head <%s> ." % (src, dst)) not in compact_ttl:
            problems.append("missing connection %s -> %s" % (src, dst))
    actual_arcs = _ttl_arc_pairs(chunks)
    for pair in actual_arcs:
        if pair not in arcs:
            problems.append("unexpected connection %s -> %s" % pair)
    if len(actual_arcs) != len(arcs):
        problems.append("TTL has %d connections, expected %d" % (len(actual_arcs), len(arcs)))

    expected_note = expected.get("note") or _desktop_note_record(STAGE_NOTE_TEXT)
    allowed_data = {"nam", "audiofile", NOTES_INSTANCE}

    snapshots_path = os.path.join(bundle_dir, "snapshots.json")
    if not os.path.isfile(snapshots_path):
        raise PipelineError("staged bundle has no snapshots.json")
    try:
        with open(snapshots_path, "r", encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError) as e:
        raise PipelineError("staged snapshots.json is not valid JSON: %s" % e)
    snaps = doc.get("snapshots") or []
    names = [s.get("name") for s in snaps]
    if names != expected["snapshot_names"]:
        problems.append("snapshot names are %r, expected %r" % (names, expected["snapshot_names"]))
    for snap in snaps:
        if not isinstance(snap, dict):
            continue
        data = snap.get("data") if isinstance(snap.get("data"), dict) else {}
        for key in data:
            if key not in allowed_data:
                problems.append("snapshot %r has stray plugin data %s" % (snap.get("name"), key))
        note_plugin = data.get(NOTES_INSTANCE)
        if not isinstance(note_plugin, dict):
            problems.append("snapshot %r lacks the Notes documentation block" % (snap.get("name"),))
            continue
        params = note_plugin.get("parameters") if isinstance(note_plugin.get("parameters"), dict) else {}
        text_entry = params.get(NOTES_TEXT_PARAM)
        if not (isinstance(text_entry, list) and len(text_entry) >= 2
                and text_entry[0] == expected_note["text"] and text_entry[1] == "s"):
            problems.append("snapshot %r Notes text does not match the board note" % (snap.get("name"),))
        font_entry = params.get(NOTES_FONT_HEIGHT_PARAM)
        want_font = str(expected_note["font_height"])
        if not (isinstance(font_entry, list) and len(font_entry) >= 2
                and str(font_entry[0]) == want_font and font_entry[1] == "i"):
            problems.append("snapshot %r Notes font height is not %s" % (snap.get("name"), want_font))
        if note_plugin.get("bypassed") is not False:
            problems.append("snapshot %r Notes should not be bypassed" % (snap.get("name"),))
    matches = [i for i, s in enumerate(snaps) if s.get("name") == snapshot_name]
    if len(matches) != 1:
        raise PipelineError("staged snapshots.json has %d snapshots named %r" % (len(matches), snapshot_name))
    snap_idx = matches[0]
    if snap_idx != expected["snapshot_index"]:
        problems.append("snapshot index is %d, expected %d" % (snap_idx, expected["snapshot_index"]))
    if "Default" in names:
        problems.append("staged snapshots.json still has a Default snapshot")
    current_snapshot = doc.get("current")
    if current_snapshot != snap_idx:
        problems.append("staged snapshots.json current snapshot is %r, expected %d" % (current_snapshot, snap_idx))
    song = snaps[snap_idx]
    nam = _snapshot_plugin(song, "nam")
    audio = _snapshot_plugin(song, "audiofile")
    nam_path, _ = _snapshot_param(nam, NAM_MODEL_PARAM)
    audio_path, _ = _snapshot_param(audio, AUDIOFILE_PATH_PARAM)
    if nam_path != os.path.normpath(nam_target):
        problems.append("song NAM path is %r, expected %r" % (nam_path, os.path.normpath(nam_target)))
    if audio_path != os.path.normpath(audio_target):
        problems.append("song Audio File path is %r, expected %r" % (audio_path, os.path.normpath(audio_target)))
    if audio.get("bypassed") is not True:
        problems.append("song Audio File bypassed is %r, expected True" % (audio.get("bypassed"),))
    if nam.get("bypassed") is not False:
        problems.append("song NAM bypassed is %r, expected False" % (nam.get("bypassed"),))
    audio_ports = audio.get("ports") or {}
    for sym, want in (("enabled", 0.0), ("volume", 100.0), ("host_sync", 0.0), ("loop_mode", 1.0)):
        got = audio_ports.get(sym)
        if got is None or abs(float(got) - want) > 0.0005:
            problems.append("song Audio File %s is %r, expected %s" % (sym, got, want))
    nam_ports = nam.get("ports") or {}
    for sym in ("input_level", "output_level"):
        got = nam_ports.get(sym)
        want = expected["nam_levels"][sym]
        if got is None or abs(float(got) - float(want)) > 0.0005:
            problems.append("song NAM %s is %r, expected base %r" % (sym, got, want))
    if nam_ports.get("quality_scale") is None or abs(float(nam_ports["quality_scale"]) - 1.0) > 0.0005:
        problems.append("song NAM quality_scale is %r, expected 1.0" % (nam_ports.get("quality_scale"),))
    if not os.path.isfile(nam_target):
        problems.append("staged NAM file does not exist: %s" % nam_target)
    if not os.path.isfile(audio_target):
        problems.append("staged backing file does not exist: %s" % audio_target)
    addressings_name = os.path.join(bundle_dir, "addressings.json")
    addr_keys = []
    if os.path.isfile(addressings_name):
        with open(addressings_name, "r", encoding="utf-8") as fh:
            addr_keys = sorted(json.load(fh).keys())
    else:
        problems.append("bundle has no addressings.json")
    if problems:
        raise PipelineError("desktop bundle verification failed: " + "; ".join(problems))
    return {
        "bundle": bundle_dir,
        "title": BOARD_TITLE,
        "ttl_name": ttl_name,
        "snapshot_index": snap_idx,
        "current_snapshot": current_snapshot,
        "snapshot_name": snapshot_name,
        "snapshot_names": names,
        "nam_path": nam_path,
        "audiofile_path": audio_path,
        "nam_ports": {k: nam_ports.get(k) for k in ("input_level", "output_level", "quality_scale")},
        "audio_ports": {k: audio_ports.get(k) for k in ("enabled", "volume", "host_sync", "loop_mode")},
        "audio_bypassed": audio.get("bypassed"),
        "blocks": [name for name in ("nam", "audiofile", NOTES_INSTANCE) if name in instances],
        "note": expected_note,
        "connections": ["%s -> %s" % pair for pair in arcs],
        "addressings_json_keys": addr_keys,
    }


def _copy_desktop_user_file(source, target):
    src_size = os.path.getsize(source)
    if os.path.isfile(target) and os.path.getsize(target) == src_size:
        action = "skipped"
    else:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        tmp = target + ".tmp-%d" % os.getpid()
        try:
            shutil.copyfile(source, tmp)
            os.replace(tmp, target)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
        action = "copied"
    src_sha = _sha256_file(source)
    dst_sha = _sha256_file(target)
    if dst_sha != src_sha:
        raise PipelineError("staged file %s has SHA-256 %s, source has %s; remove it and rerun" % (
            target, dst_sha, src_sha))
    return {"action": action, "bytes": src_size, "sha256": dst_sha}


def _desktop_host_port(url):
    parts = urllib.parse.urlsplit(url)
    return parts.hostname or "127.0.0.1", parts.port or 80


def _desktop_find_board(boards, target_bundle):
    want = os.path.normcase(os.path.normpath(target_bundle))
    for board in boards:
        bundle = (board.get("bundle") or "").rstrip("\\/")
        if bundle and os.path.normcase(os.path.normpath(bundle)) == want:
            return board
    name = os.path.basename(os.path.normpath(target_bundle))
    if name == DESKTOP_BUNDLE_NAME:
        title = BOARD_TITLE
    elif name == DESKTOP_BAND_BUNDLE_NAME:
        title = BAND_BOARD_TITLE
    else:
        title = None
    if title:
        for board in boards:
            if board.get("title") == title:
                return board
    return None


def _desktop_refresh_board_list(desktop_url, pedalboards_dir, opener):
    # A running MOD Desktop caches its pedalboard list in memory. Nudge that cache
    # through its own remove endpoint on an empty throwaway directory, then delete
    # anything the app left behind.
    os.makedirs(pedalboards_dir, exist_ok=True)
    scratch = os.path.join(pedalboards_dir, ".guitar-pipeline-cache-probe-%s" % uuid.uuid4().hex[:8])
    os.makedirs(scratch, exist_ok=True)
    try:
        query = urllib.parse.urlencode({"bundlepath": scratch})
        try:
            _request(opener, "GET", desktop_url + "/pedalboard/remove/?" + query, timeout=15)
        except PipelineError:
            pass
    finally:
        if os.path.isdir(scratch):
            shutil.rmtree(scratch, ignore_errors=True)


def _load_desktop_board(desktop_url, bundle_dir, opener):
    last_err = None
    for attempt in range(3):
        try:
            status, _, _ = _request(opener, "GET", desktop_url + "/reset", timeout=30)
            if status != 200:
                raise PipelineError("reset returned HTTP %s" % status)
            time.sleep(0.3 + attempt * 0.4)
            data = urllib.parse.urlencode({"bundlepath": bundle_dir}).encode("utf-8")
            status, _, body = _request(
                opener, "POST", desktop_url + "/pedalboard/load_bundle/", data=data,
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "X-Requested-With": "XMLHttpRequest",
                },
                timeout=60,
            )
            text = body.decode("utf-8", "replace")
            try:
                resp = json.loads(text)
            except ValueError:
                raise PipelineError("load_bundle returned non-JSON HTTP %s: %s" % (status, text[:200]))
            if status == 200 and resp.get("ok"):
                return resp
            last_err = PipelineError("load_bundle answered HTTP %s %s" % (status, text[:200]))
        except PipelineError as e:
            last_err = e
        time.sleep(0.6 + attempt * 0.5)
    raise last_err or PipelineError("could not load desktop board %s" % bundle_dir)


def _verify_desktop_live(desktop_url, pedalboards_dir, target_bundle, song_title, nam_target, audio_target):
    snapshot_name = song_label(song_title)
    opener = _opener()
    try:
        boards = _json_request(opener, "GET", desktop_url + "/pedalboard/list", timeout=4)
    except PipelineError as e:
        return {"available": False, "reason": str(e)}
    board = _desktop_find_board(boards, target_bundle)
    if not board:
        try:
            _desktop_refresh_board_list(desktop_url, pedalboards_dir, opener)
        except Exception as e:
            raise PipelineError("could not refresh MOD Desktop board list: %s" % e)
        deadline = time.time() + 8
        while time.time() < deadline:
            time.sleep(0.4)
            boards = _json_request(opener, "GET", desktop_url + "/pedalboard/list", timeout=4)
            board = _desktop_find_board(boards, target_bundle)
            if board:
                break
    if not board:
        raise PipelineError(
            "MOD Desktop at %s did not list %r after staging %s (list: %s)" % (
                desktop_url, BOARD_TITLE, target_bundle,
                [b.get("title") for b in boards]))
    if board.get("broken"):
        raise PipelineError("MOD Desktop lists %r as broken (bundle %s)" % (BOARD_TITLE, board.get("bundle")))

    _load_desktop_board(desktop_url, target_bundle, opener)
    snapshots = None
    deadline = time.time() + 10
    while time.time() < deadline:
        snapshots = _json_request(opener, "GET", desktop_url + "/snapshot/list", timeout=10)
        if isinstance(snapshots, dict) and snapshot_name in snapshots.values():
            break
        time.sleep(0.4)
    else:
        raise PipelineError("MOD Desktop snapshot list after loading %r is %r" % (BOARD_TITLE, snapshots))
    snap_by_name = {v: int(k) for k, v in snapshots.items()}
    if snapshot_name not in snap_by_name:
        raise PipelineError("MOD Desktop has no snapshot named %r: %r" % (snapshot_name, snapshots))
    song_index = snap_by_name[snapshot_name]
    default_index = snap_by_name.get("Default")

    host, port = _desktop_host_port(desktop_url)
    ws = _WebSocket(host, port)
    nam_echo = None
    audio_echo = None
    outputs = {}
    snapshot_load = None
    try:
        time.sleep(0.6)
        if default_index is not None:
            _json_request(opener, "GET", desktop_url + "/snapshot/load?id=%d" % default_index, timeout=30)
            time.sleep(0.8)
        start = len(ws.messages)
        snapshot_load = _json_request(opener, "GET", desktop_url + "/snapshot/load?id=%d" % song_index, timeout=30)
        deadline = time.time() + 15
        while time.time() < deadline:
            for msg in ws.messages[start:]:
                parsed = _parse_patch_message(msg)
                if parsed:
                    if (parsed["instance"] == NAM_INSTANCE and parsed["uri"] == NAM_MODEL_PARAM
                            and parsed["writable"] == "1" and parsed["value"].strip()):
                        if nam_echo is None:
                            nam_echo = msg
                    if (parsed["instance"] == AUDIOFILE_INSTANCE and parsed["uri"] == AUDIOFILE_PATH_PARAM
                            and parsed["writable"] == "1" and parsed["value"].strip()):
                        if audio_echo is None:
                            audio_echo = msg
            if nam_echo:
                break
            time.sleep(0.1)
    finally:
        ws.close()
    if snapshot_load is False:
        raise PipelineError("MOD Desktop refused snapshot/load for %r (id %d)" % (snapshot_name, song_index))
    if not nam_echo:
        raise PipelineError("loading snapshot %r gave no non-empty NAM patch_set echo" % snapshot_name)
    # Audio File reports its loaded file's length and channel count as monitored
    # outputs. The plugin only pushes changes while a file loads, so read the live
    # mod-ui plugin state through a fresh websocket after the snapshot is active.
    deadline = time.time() + 10
    while time.time() < deadline:
        ws2 = _WebSocket(host, port)
        try:
            time.sleep(1.0)
            messages = list(ws2.messages)
        finally:
            ws2.close()
        outputs = {}
        for msg in messages:
            out = _parse_output_message(msg)
            if out and out[0] == AUDIOFILE_INSTANCE:
                outputs[out[1]] = out[2]
        if outputs.get("length", 0) > 0 and outputs.get("num_channels", 0) > 0:
            break
        time.sleep(0.4)
    length = float(outputs.get("length", 0.0))
    channels = int(round(float(outputs.get("num_channels", 0.0))))
    if length <= 0 or channels <= 0:
        raise PipelineError(
            "loading snapshot %r gave Audio File length %s and num_channels %s" % (snapshot_name, length, channels))
    return {
        "available": True,
        "url": desktop_url,
        "board_title": board.get("title"),
        "board_broken": bool(board.get("broken")),
        "board_bundle": board.get("bundle"),
        "snapshot_index": song_index,
        "snapshot_name": snapshot_name,
        "snapshot_load": True,
        "nam_patch_echo": nam_echo,
        "audio_patch_echo": audio_echo,
        "audio_length": round(length, 3),
        "audio_channels": channels,
        "nam_target": os.path.normpath(nam_target),
        "audio_target": os.path.normpath(audio_target),
    }


def _verify_desktop_rehearsal_live(desktop_url, pedalboards_dir, target_bundle,
                                   nam_target, rehearsal_state, paths):
    entries = _rehearsal_set_entries(rehearsal_state)
    expected_names = [entry["snapshot_name"] for entry in entries]
    opener = _opener()
    try:
        boards = _json_request(opener, "GET", desktop_url + "/pedalboard/list", timeout=4)
    except PipelineError as e:
        return {"available": False, "reason": str(e)}
    board = _desktop_find_board(boards, target_bundle)
    if not board:
        try:
            _desktop_refresh_board_list(desktop_url, pedalboards_dir, opener)
        except Exception as e:
            raise PipelineError("could not refresh MOD Desktop board list: %s" % e)
        deadline = time.time() + 8
        while time.time() < deadline:
            time.sleep(0.4)
            boards = _json_request(opener, "GET", desktop_url + "/pedalboard/list", timeout=4)
            board = _desktop_find_board(boards, target_bundle)
            if board:
                break
    if not board:
        raise PipelineError(
            "MOD Desktop at %s did not list %r after staging %s (list: %s)" % (
                desktop_url, BAND_BOARD_TITLE, target_bundle,
                [b.get("title") for b in boards]))
    if board.get("broken"):
        raise PipelineError("MOD Desktop lists %r as broken (bundle %s)" % (
            BAND_BOARD_TITLE, board.get("bundle")))
    _load_desktop_board(desktop_url, target_bundle, opener)
    snapshots = None
    deadline = time.time() + 10
    while time.time() < deadline:
        snapshots = _json_request(opener, "GET", desktop_url + "/snapshot/list", timeout=10)
        if isinstance(snapshots, dict) and all(name in snapshots.values() for name in expected_names):
            break
        time.sleep(0.4)
    else:
        raise PipelineError("MOD Desktop snapshot list after loading %r is %r" % (
            BAND_BOARD_TITLE, snapshots))
    snap_by_name = {value: int(key) for key, value in snapshots.items()}
    missing = [name for name in expected_names if name not in snap_by_name]
    if missing:
        raise PipelineError("MOD Desktop has no snapshot(s) %s: %r" % (
            ", ".join(repr(name) for name in missing), snapshots))
    host, port = _desktop_host_port(desktop_url)

    def same_path(left, right):
        return os.path.normcase(os.path.normpath(left)) == os.path.normcase(os.path.normpath(right))

    def check_snapshot(entry, before_paths=None, require_echo=False):
        snapshot_name = entry["snapshot_name"]
        snapshot_index = snap_by_name[snapshot_name]
        files = entry.get("files") or {}
        expected_paths = {"/graph/nam": os.path.normpath(nam_target)}
        for role in REHEARSAL_PLAYER_NAMES:
            info = files.get(role) or {}
            filename = info.get("file") or os.path.basename(info.get("path") or "")
            expected_paths["/graph/" + role] = os.path.normpath(
                os.path.join(paths["user_files"], AUDIO_FOLDER, filename))
        changed = [instance for instance, expected in expected_paths.items()
                   if before_paths is None or not same_path(before_paths.get(instance, ""), expected)]
        ws = _WebSocket(host, port)
        echoes = {}
        try:
            time.sleep(0.5)
            start = len(ws.messages)
            loaded = _json_request(
                opener, "GET", desktop_url + "/snapshot/load?id=%d" % snapshot_index, timeout=30)
            deadline = time.time() + 15
            while time.time() < deadline:
                for msg in ws.messages[start:]:
                    parsed = _parse_patch_message(msg)
                    if not parsed or parsed["writable"] != "1":
                        continue
                    instance = parsed["instance"]
                    if instance in expected_paths and parsed["value"].strip():
                        if instance not in echoes:
                            echoes[instance] = msg
                if before_paths is None:
                    if len(echoes) >= len(expected_paths):
                        break
                elif all(instance in echoes for instance in changed):
                    if changed or echoes:
                        break
                time.sleep(0.1)
        finally:
            ws.close()
        if loaded is False:
            raise PipelineError("MOD Desktop refused snapshot/load for %r (id %d)" % (
                snapshot_name, snapshot_index))
        if before_paths is not None:
            missing_changed = [instance for instance in changed if instance not in echoes]
            if missing_changed:
                raise PipelineError("loading snapshot %r gave no patch_set echo for changed %s" % (
                    snapshot_name, ", ".join(missing_changed)))
        elif require_echo and not echoes:
            raise PipelineError("loading snapshot %r gave no patch_set echo" % snapshot_name)
        for instance, msg in echoes.items():
            parsed = _parse_patch_message(msg)
            if parsed and not same_path(parsed["value"].strip(), expected_paths[instance]):
                raise PipelineError("snapshot %r %s echoed %r, expected %r" % (
                    snapshot_name, instance, parsed["value"].strip(), expected_paths[instance]))
        deadline = time.time() + 12
        outputs = {}
        while time.time() < deadline:
            ws2 = _WebSocket(host, port)
            try:
                time.sleep(0.8)
                messages = list(ws2.messages)
            finally:
                ws2.close()
            for msg in messages:
                out = _parse_output_message(msg)
                if out and out[0].startswith("/graph/"):
                    outputs.setdefault(out[0], {})[out[1]] = out[2]
            if all(outputs.get("/graph/" + role, {}).get("length", 0) > 0
                   and outputs.get("/graph/" + role, {}).get("num_channels", 0) > 0
                   for role in REHEARSAL_PLAYER_NAMES):
                break
            time.sleep(0.3)
        audio = {}
        for role in REHEARSAL_PLAYER_NAMES:
            values = outputs.get("/graph/" + role, {})
            length = float(values.get("length", 0.0))
            channels = int(round(float(values.get("num_channels", 0.0))))
            if length <= 0 or channels <= 0:
                raise PipelineError(
                    "loading snapshot %r gave Audio File %s length %s and num_channels %s" % (
                        snapshot_name, role, length, channels))
            audio[role] = {"length": round(length, 3), "channels": channels}
        return {
            "snapshot_name": snapshot_name,
            "snapshot_index": snapshot_index,
            "snapshot_load": True,
            "changed": changed,
            "patch_echoes": {name: echoes[name] for name in sorted(echoes)},
            "audio": audio,
            "paths": expected_paths,
        }

    checks = []
    whole = next((entry for entry in entries if entry.get("kind") == "whole"
                  or entry.get("key") == "whole"), entries[0])
    whole_index = snap_by_name[whole["snapshot_name"]]
    other_index = next((index for index in sorted(snap_by_name.values()) if index != whole_index), None)
    if other_index is not None:
        _json_request(opener, "GET", desktop_url + "/snapshot/load?id=%d" % other_index, timeout=30)
        time.sleep(0.5)
    whole_check = check_snapshot(whole, require_echo=other_index is not None)
    checks.append(whole_check)
    section = next((entry for entry in entries if entry is not whole and entry.get("kind") == "section"), None)
    if section is not None:
        checks.append(check_snapshot(section, before_paths=whole_check["paths"]))
    for check in checks:
        check.pop("paths", None)
    return {
        "available": True,
        "url": desktop_url,
        "board_title": board.get("title"),
        "board_broken": bool(board.get("broken")),
        "board_bundle": board.get("bundle"),
        "snapshot_names": expected_names,
        "checks": checks,
        "nam_target": os.path.normpath(nam_target),
    }


PLUS_ONLY_AUDIO_PORTS = ("quad_channels", "seek", "loop_start", "loop_end",
                          "keep_loop_on_track", "view_start", "view_end", "lv2_cv_out_1")


def _ttl_split(text):
    # Group by line-leading subject rather than only blank lines: bundled test
    # fixtures and some compact writers keep a whole board in one paragraph.
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    chunks = []
    current = []
    for line in normalized.split("\n"):
        if not line.strip():
            if current:
                chunks.append("\n".join(current).strip("\n"))
                current = []
            continue
        if current and not line[0].isspace() and line.startswith(("@", "<", "_:")):
            chunks.append("\n".join(current).strip("\n"))
            current = []
        current.append(line)
    if current:
        chunks.append("\n".join(current).strip("\n"))
    return [chunk for chunk in chunks if chunk.strip()]


def _ttl_chunk_subject(chunk):
    stripped = chunk.lstrip()
    if stripped.startswith("@"):
        return None
    match = re.match(r"(<[^>]*>|_:[A-Za-z0-9_.-]+)", stripped)
    return match.group(1) if match else None


def _ttl_plugin_instances(chunks):
    instances = {}
    for chunk in chunks:
        subject = _ttl_chunk_subject(chunk)
        if not subject or not subject.startswith("<") or not subject.endswith(">"):
            continue
        inner = subject[1:-1]
        if not inner or "/" in inner or ":" in inner:
            continue
        proto = re.search(r"lv2:prototype\s+<([^>]+)>", chunk)
        if proto and re.search(r"\ba\s+ingen:Block\b", chunk):
            instances[inner] = proto.group(1)
    return instances


def _ttl_arc_pairs(chunks):
    pairs = []
    for chunk in chunks:
        tail = re.search(r"ingen:tail\s+<([^>]+)>", chunk)
        head = re.search(r"ingen:head\s+<([^>]+)>", chunk)
        if tail and head:
            pairs.append((tail.group(1), head.group(1)))
    return pairs


def _ttl_set_item_list(block, prop, items):
    if not items:
        raise PipelineError("cannot write an empty %s list" % prop)
    pattern = re.compile(
        r"(\b%s\s+)((?:<[^>]+>|_:[A-Za-z0-9_.-]+)(?:\s*,\s*(?:<[^>]+>|_:[A-Za-z0-9_.-]+))*)(\s*[;.])"
        % re.escape(prop))
    joined = " ,\n                ".join(items)

    def repl(match):
        return match.group(1) + joined + match.group(3)

    updated, count = pattern.subn(repl, block, count=1)
    if count != 1:
        raise PipelineError("TTL graph has no %s property to rewrite" % prop)
    return updated


def _ttl_note_chunks(x, y, instance_number):
    return [
        ("<%s>\n"
         "    ingen:canvasX %.1f ;\n"
         "    ingen:canvasY %.1f ;\n"
         "    ingen:enabled true ;\n"
         "    ingen:polyphonic false ;\n"
         "    lv2:microVersion 0 ;\n"
         "    lv2:minorVersion 2 ;\n"
         "    mod:builderVersion 0 ;\n"
         "    mod:releaseNumber 0 ;\n"
         "    pedal:instanceLabel \"\" ;\n"
         "    lv2:port <%s/:bypass> ;\n"
         "    lv2:prototype <%s> ;\n"
         "    pedal:instanceNumber %d ;\n"
         "    pedal:preset <> ;\n"
         "    a ingen:Block ." % (NOTES_INSTANCE, float(x), float(y), NOTES_INSTANCE, NOTES_URI, int(instance_number))),
        ("<%s/:bypass>\n"
         "    ingen:value 0 ;\n"
         "    a lv2:ControlPort ,\n"
         "        lv2:InputPort ." % NOTES_INSTANCE),
    ]


def _ttl_rewrite_board(ttl_text, keep, arcs, note_text=None, note_xy=(0.0, 0.0)):
    """Keep only the board's named plugin blocks and canonical audio arcs.

    Notes is documentation, not audio: its block is recreated without an arc so
    a copied sample-board note or any other stray component cannot survive.
    """
    prefixes = []
    if "@prefix mod:" not in ttl_text:
        prefixes.append("@prefix mod:   <http://moddevices.com/ns/mod#> .")
    if "@prefix pedal:" not in ttl_text:
        prefixes.append("@prefix pedal: <http://moddevices.com/ns/modpedal#> .")
    if prefixes:
        ttl_text = "\n".join(prefixes) + "\n\n" + ttl_text
    chunks = _ttl_split(ttl_text)
    instances = _ttl_plugin_instances(chunks)
    missing = [name for name in keep if name not in instances]
    if missing:
        raise PipelineError("board TTL lacks plugin block(s): %s" % ", ".join(missing))
    kept_order = [name for name in instances if name in keep]
    kept_chunks = []
    for chunk in chunks:
        subject = _ttl_chunk_subject(chunk)
        if subject is None:
            kept_chunks.append(chunk)
            continue
        if subject.startswith("_:"):
            if re.search(r"\bingen:tail\b", chunk) and re.search(r"\bingen:head\b", chunk):
                continue
            kept_chunks.append(chunk)
            continue
        if subject.startswith("<") and subject.endswith(">"):
            inner = subject[1:-1]
            if inner and ":" not in inner:
                if "/" in inner:
                    if inner.split("/", 1)[0] not in keep:
                        continue
                elif inner in instances and inner not in keep:
                    continue
        kept_chunks.append(chunk)
    graph_found = False
    final_chunks = []
    for chunk in kept_chunks:
        if _ttl_chunk_subject(chunk) == "<>":
            graph_found = True
            block_items = ["<%s>" % name for name in kept_order]
            if note_text is not None:
                block_items.append("<%s>" % NOTES_INSTANCE)
            chunk = _ttl_set_item_list(chunk, "ingen:block", block_items)
        final_chunks.append(chunk)
    if not graph_found:
        raise PipelineError("board TTL has no graph block <>")
    arc_chunks = []
    arc_labels = []
    for index, (src, dst) in enumerate(arcs, start=1):
        label = "_:b%d" % index
        arc_labels.append(label)
        arc_chunks.append("%s\n    ingen:tail <%s> ;\n    ingen:head <%s> ." % (label, src, dst))
    updated_graph = []
    for chunk in final_chunks:
        if _ttl_chunk_subject(chunk) == "<>":
            chunk = _ttl_set_item_list(chunk, "ingen:arc", arc_labels)
        updated_graph.append(chunk)
    out_chunks = updated_graph + arc_chunks
    if note_text is not None:
        numbers = [int(n) for n in re.findall(r"pedal:instanceNumber\s+(\d+)", ttl_text)]
        next_number = max(numbers) + 1 if numbers else len(instances)
        out_chunks.extend(_ttl_note_chunks(note_xy[0], note_xy[1], next_number))
    return "\n\n".join(out_chunks) + "\n"


def _ttl_set_board_title(ttl_text, title):
    escaped = title.replace('"', '\\"')
    updated, count = re.subn(
        r'(doap:name\s+)"[^"]*"',
        lambda match: match.group(1) + '"' + escaped + '"',
        ttl_text, count=1)
    if count != 1:
        raise PipelineError("board TTL has no doap:name to set to %r" % title)
    return updated


def _desktop_note_record(note_text):
    return {
        "instance": NOTES_INSTANCE,
        "plugin": NOTES_URI,
        "text": note_text,
        "font_height": int(NOTES_FONT_HEIGHT),
    }


def _desktop_note_snapshot_plugin(note_text):
    return {
        "bypassed": False,
        "parameters": {
            NOTES_TEXT_PARAM: [note_text, "s"],
            NOTES_FONT_HEIGHT_PARAM: [str(NOTES_FONT_HEIGHT), "i"],
        },
        "ports": {},
        "preset": "",
        "bpm": 120.0,
        "bpb": 4.0,
    }


def _desktop_set_snapshot_note(snap, note_text):
    data = snap.get("data")
    if not isinstance(data, dict):
        data = {}
        snap["data"] = data
    data[NOTES_INSTANCE] = _desktop_note_snapshot_plugin(note_text)


def _desktop_prune_snapshot_data(snap, allowed):
    data = snap.get("data")
    if not isinstance(data, dict):
        data = {}
        snap["data"] = data
    for key in list(data):
        if key not in allowed:
            del data[key]


def _desktop_practice_ttl(source_files):
    main_ttl_name = None
    for name in sorted(source_files):
        if not name.endswith(".ttl") or name == "manifest.ttl" or "/" in name:
            continue
        text = source_files[name].decode("utf-8", "replace")
        if any(re.search(r'doap:name\s+"%s"' % re.escape(title), text)
               for title in (BOARD_TITLE, LEGACY_BOARD_TITLE)):
            main_ttl_name = name
            break
    if main_ttl_name is None:
        for name in sorted(source_files):
            if name.endswith(".ttl") and "/" not in name and name != "manifest.ttl":
                main_ttl_name = name
                break
    if main_ttl_name is None:
        raise PipelineError("Stage Backing source bundle has no main TTL")
    return main_ttl_name, source_files[main_ttl_name].decode("utf-8", "replace")


def _desktop_filter_addressings(doc, kept_instances):
    if not isinstance(doc, dict):
        return {}
    filtered = {}
    for key, item in doc.items():
        source_match = re.match(r"^/cv/graph/([^/]+)/", key)
        if source_match and source_match.group(1) not in kept_instances:
            continue
        if isinstance(item, list):
            kept = [addr for addr in item
                    if not isinstance(addr, dict)
                    or str(addr.get("instance") or "").replace("/graph/", "", 1) in kept_instances]
            if item and not kept:
                continue
            filtered[key] = kept
            continue
        if isinstance(item, dict):
            addrs = item.get("addrs") or []
            kept = []
            for addr in addrs:
                if not isinstance(addr, dict):
                    continue
                inst = str(addr.get("instance") or "").replace("/graph/", "", 1)
                if inst in kept_instances:
                    kept.append(addr)
            if addrs and not kept:
                continue
            new_item = dict(item)
            new_item["addrs"] = kept
            filtered[key] = new_item
            continue
        filtered[key] = item
    return filtered


def _desktop_clean_practice_ttl(ttl_text):
    instances = _ttl_plugin_instances(_ttl_split(ttl_text))
    if "nam" not in instances or "audiofile" not in instances:
        raise PipelineError("Stage Backing TTL lacks nam or audiofile plugin block")
    if instances["nam"] != NAM_URI:
        raise PipelineError("Stage Backing TTL has an unexpected NAM prototype %s" % instances["nam"])
    if instances["audiofile"] not in (AUDIOFILE_URI, AUDIOFILE_PLUS_URI):
        raise PipelineError("Stage Backing TTL has an unexpected Audio File prototype %s" % instances["audiofile"])
    keep = {"nam": NAM_URI, "audiofile": instances["audiofile"]}
    arcs = [
        ("capture_1", "nam/input"),
        ("nam/output", "playback_1"),
        ("nam/output", "playback_2"),
        ("audiofile/lv2_audio_out_1", "playback_1"),
        ("audiofile/lv2_audio_out_2", "playback_2"),
    ]
    removed = sorted(name for name in instances if name not in keep)
    ttl = _ttl_set_board_title(
        _ttl_rewrite_board(ttl_text, keep, arcs, STAGE_NOTE_TEXT, STAGE_NOTE_XY),
        BOARD_TITLE)
    return ttl, {
        "main_ttl": None,
        "kept_instances": [name for name in ("nam", "audiofile") if name in instances],
        "removed_instances": removed,
        "blocks": ["nam", "audiofile", NOTES_INSTANCE],
        "connections": ["%s -> %s" % pair for pair in arcs],
        "note": _desktop_note_record(STAGE_NOTE_TEXT),
    }


def _ttl_filter_port_list(block, instance, drop_ports):
    drop = {"<%s/%s>" % (instance, port) for port in drop_ports}

    def keep_ports(match):
        items = re.findall(r"<[^>]+>", match.group(0))
        kept = [item for item in items if item not in drop]
        return "lv2:port " + " ,\n             ".join(kept) + " ;"

    return re.sub(r"lv2:port\s+(?:<[^>]+>\s*(?:,\s*)?)+;", keep_ports, block, count=1)


def _ttl_filter_item_list(block, prop, predicate):
    pattern = re.compile(
        r"(%s\s+)((?:<[^>]+>|_:[A-Za-z0-9_.-]+)(?:\s*,\s*(?:<[^>]+>|_:[A-Za-z0-9_.-]+))*)(\s*;)"
        % re.escape(prop))

    def repl(match):
        items = re.findall(r"<[^>]+>|_:[A-Za-z0-9_.-]+", match.group(2))
        kept = [item for item in items if predicate(item)]
        return match.group(1) + " ,\n                ".join(kept) + " ;"

    return pattern.sub(repl, block, count=1)


def _desktop_source_files_for_stock(source_files):
    """Adapt a Pi-Stomp Audio File Plus bundle for MOD Desktop's stock Audio File."""
    plus_bytes = AUDIOFILE_PLUS_URI.encode("utf-8")
    if not any(name.endswith((".ttl", ".json")) and plus_bytes in data
               for name, data in source_files.items()):
        return source_files, False
    out = {}
    for name, data in source_files.items():
        if name.endswith(".ttl"):
            text = data.decode("utf-8", "replace")
            if AUDIOFILE_PLUS_URI in text:
                text = text.replace("\r\n", "\n").replace("\r", "\n")
                plus_instances = set()
                for chunk in _ttl_split(text):
                    subject = _ttl_chunk_subject(chunk)
                    proto = re.search(r"lv2:prototype\s+<([^>]+)>", chunk)
                    if (subject and subject.startswith("<") and subject.endswith(">")
                            and "/" not in subject[1:-1] and proto
                            and proto.group(1) == AUDIOFILE_PLUS_URI):
                        plus_instances.add(subject[1:-1])
                text = text.replace(AUDIOFILE_PLUS_URI, AUDIOFILE_URI)
                chunks = []
                for chunk in _ttl_split(text):
                    subject = _ttl_chunk_subject(chunk)
                    if subject and subject.startswith("<") and subject.endswith(">"):
                        inner = subject[1:-1]
                        if "/" in inner:
                            inst, sym = inner.split("/", 1)
                            if inst in plus_instances and sym in PLUS_ONLY_AUDIO_PORTS:
                                continue
                        elif inner in plus_instances:
                            chunk = _ttl_filter_port_list(chunk, inner, PLUS_ONLY_AUDIO_PORTS)
                    chunks.append(chunk)
                data = ("\n\n".join(chunks) + "\n").encode("utf-8")
        elif name == "snapshots.json":
            doc = json.loads(data.decode("utf-8"))
            for snap in doc.get("snapshots") or []:
                for plugin in (snap.get("data") or {}).values():
                    if not isinstance(plugin, dict):
                        continue
                    if AUDIOFILE_PATH_PARAM not in (plugin.get("parameters") or {}):
                        continue
                    ports = plugin.get("ports")
                    if isinstance(ports, dict):
                        for port in PLUS_ONLY_AUDIO_PORTS:
                            ports.pop(port, None)
            data = (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        out[name] = data
    return out, True


def _rehearsal_set_entries(rehearsal_state):
    if not isinstance(rehearsal_state, dict):
        return []
    sets = rehearsal_state.get("sets")
    if not isinstance(sets, dict):
        return []
    entries = [entry for entry in sets.values()
               if isinstance(entry, dict) and entry.get("snapshot_name")]
    whole = [entry for entry in entries if entry.get("key") == "whole" or entry.get("kind") == "whole"]
    rest = [entry for entry in entries if entry not in whole]
    return whole + rest


def _desktop_rehearsal_snapshot_data(entry, nam_target, nam_levels, user_files, player_plugins=None):
    player_plugins = player_plugins or {}
    data = {
        "nam": {
            "bypassed": False,
            "parameters": {NAM_MODEL_PARAM: [os.path.normpath(nam_target), "p"]},
            "ports": {
                "input_level": float(nam_levels.get("input_level", 0.0)),
                "output_level": float(nam_levels.get("output_level", 0.0)),
                "quality_scale": 1.0,
            },
            "preset": "",
            "bpm": 120.0,
            "bpb": 4.0,
        }
    }
    files = entry.get("files") or {}
    for role in REHEARSAL_PLAYER_NAMES:
        info = files.get(role) or {}
        filename = info.get("file") or os.path.basename(info.get("path") or "")
        if not filename:
            raise PipelineError("rehearsal set %r has no %s file" % (entry.get("key"), role))
        target = os.path.normpath(os.path.join(user_files, AUDIO_FOLDER, filename))
        ports = {
            "lv2_freewheel": 0.0,
            "loop_mode": 1.0,
            "host_sync": 0.0,
            "volume": 100.0,
            "enabled": 0.0,
        }
        if player_plugins.get(role) == AUDIOFILE_PLUS_URI:
            is_click = role == "click"
            ports.update({
                "quad_channels": 0.0,
                "seek": 100.0,
                "loop_start": float(entry.get(
                    "click_loop_start_percent" if is_click else "stem_loop_start_percent", 0.0)),
                "loop_end": float(entry.get(
                    "click_loop_end_percent" if is_click else "stem_loop_end_percent", 100.0)),
                "keep_loop_on_track": 0.0,
                "view_start": 0.0,
                "view_end": 100.0,
            })
        data[role] = {
            "bypassed": True,
            "parameters": {AUDIOFILE_PATH_PARAM: [target, "p"]},
            "ports": ports,
            "preset": "",
            "bpm": 120.0,
            "bpb": 4.0,
        }
    return data


def _desktop_adapt_rehearsal_bundle(source_files, available_uris, song_title, rehearsal_state,
                                    user_files, nam_target, nam_levels):
    """Convert a Pi-Stomp Band Backing bundle for the plugins MOD Desktop supports."""
    main_ttl_name = None
    for name in sorted(source_files):
        if (not name.endswith(".ttl") or name.endswith("manifest.ttl")
                or name.endswith("effect.ttl")):
            continue
        text = source_files[name].decode("utf-8", "replace")
        if any(re.search(r'doap:name\s+"%s"' % re.escape(title), text)
               for title in (BAND_BOARD_TITLE, LEGACY_BAND_BOARD_TITLE)):
            main_ttl_name = name
            break
    if main_ttl_name is None:
        for name in sorted(source_files):
            if name.endswith(".ttl") and "/" not in name and name != "manifest.ttl":
                main_ttl_name = name
                break
    if main_ttl_name is None:
        raise PipelineError("Band Backing source bundle has no main TTL")
    text = source_files[main_ttl_name].decode("utf-8", "replace")
    chunks = _ttl_split(text)
    instance_uris = _ttl_plugin_instances(chunks)
    if not instance_uris:
        raise PipelineError("Band Backing source TTL has no plugin instances")
    expected_uris = {"nam": (NAM_URI,)}
    for role in REHEARSAL_PLAYER_NAMES:
        expected_uris[role] = (AUDIOFILE_URI, AUDIOFILE_PLUS_URI)
    expected_uris["cycler"] = (STEM_CYCLER_URI,)
    expected_uris["announcer"] = (ANNOUNCER_URI,)
    keep = {}
    converted = set()
    removed = set()
    for inst, uri in instance_uris.items():
        if inst not in expected_uris or uri not in expected_uris[inst]:
            removed.add(inst)
            continue
        if uri == AUDIOFILE_PLUS_URI and AUDIOFILE_PLUS_URI not in available_uris and AUDIOFILE_URI in available_uris:
            keep[inst] = AUDIOFILE_URI
            converted.add(inst)
        elif uri in available_uris:
            keep[inst] = uri
        else:
            removed.add(inst)
    if "nam" not in keep:
        raise PipelineError("MOD Desktop lacks the Neural Amp Modeler plugin")
    missing_players = [name for name in REHEARSAL_PLAYER_NAMES if name not in keep]
    if missing_players:
        raise PipelineError("MOD Desktop lacks an Audio File plugin for rehearsal player(s): %s" % (
            ", ".join(missing_players)))
    converted_chunks = []
    for chunk in chunks:
        subject = _ttl_chunk_subject(chunk)
        if subject is None:
            converted_chunks.append(chunk)
            continue
        if subject.startswith("<") and subject.endswith(">"):
            inner = subject[1:-1]
            if "/" in inner:
                inst, sym = inner.split("/", 1)
                if inst in converted and sym in PLUS_ONLY_AUDIO_PORTS:
                    continue
            elif inner in converted:
                chunk = chunk.replace("<%s>" % AUDIOFILE_PLUS_URI, "<%s>" % AUDIOFILE_URI)
                chunk = _ttl_filter_port_list(chunk, inner, PLUS_ONLY_AUDIO_PORTS)
        converted_chunks.append(chunk)
    arcs = [("capture_1", "nam/input"), ("nam/output", "playback_1"),
            ("nam/output", "playback_2")]
    for role in REHEARSAL_PLAYER_NAMES:
        arcs.append((role + "/lv2_audio_out_1", "playback_1"))
        arcs.append((role + "/lv2_audio_out_2", "playback_2"))
    if "announcer" in keep:
        arcs.append(("announcer/out_l", "playback_1"))
        arcs.append(("announcer/out_r", "playback_2"))
    rewritten = _ttl_set_board_title(
        _ttl_rewrite_board(
            "\n\n".join(converted_chunks) + "\n", keep, arcs,
            BAND_NOTE_TEXT, BAND_NOTE_XY),
        BAND_BOARD_TITLE)
    out = {DESKTOP_BAND_TTL_NAME: rewritten.encode("utf-8")}
    ports_by_inst = {}
    for chunk in _ttl_split(rewritten):
        subject = _ttl_chunk_subject(chunk)
        if subject and subject.startswith("<") and subject.endswith(">"):
            inner = subject[1:-1]
            if "/" in inner:
                inst, sym = inner.split("/", 1)
                if inst in keep:
                    ports_by_inst.setdefault(inst, set()).add(sym)
    base_main = os.path.basename(main_ttl_name)
    manifest_name = "manifest.ttl" if "manifest.ttl" in source_files else None
    if manifest_name:
        manifest = source_files[manifest_name].decode("utf-8", "replace")
        out["manifest.ttl"] = manifest.replace(base_main, DESKTOP_BAND_TTL_NAME).encode("utf-8")
    else:
        out["manifest.ttl"] = (
            "@prefix ingen: <http://drobilla.net/ns/ingen#> .\n"
            "@prefix lv2:   <http://lv2plug.in/ns/lv2core#> .\n"
            "@prefix pedal: <http://moddevices.com/ns/modpedal#> .\n"
            "@prefix rdfs:  <http://www.w3.org/2000/01/rdf-schema#> .\n\n"
            "<%s>\n    lv2:prototype ingen:GraphPrototype ;\n"
            "    a lv2:Plugin ,\n        ingen:Graph ,\n        pedal:Pedalboard ;\n"
            "    rdfs:seeAlso <%s> .\n" % (DESKTOP_BAND_TTL_NAME, DESKTOP_BAND_TTL_NAME)
        ).encode("utf-8")
    for extra in ("screenshot.png", "thumbnail.png"):
        if extra in source_files:
            out[extra] = source_files[extra]
    for name, data in source_files.items():
        if name in (main_ttl_name, manifest_name) or name in out:
            continue
        if name.startswith("effect-") or "/" in name:
            continue
        if name in ("addressings.json", "snapshots.json"):
            continue
        if name.endswith((".flac", ".wav", ".mp3", ".ogg", ".nam")):
            continue
        out[name] = data

    addr_doc = {}
    if "addressings.json" in source_files:
        try:
            addr_doc = json.loads(source_files["addressings.json"].decode("utf-8"))
        except ValueError:
            addr_doc = {}
    filtered_addr = {}
    dropped_addr_keys = []
    for key, item in addr_doc.items():
        if isinstance(item, list):
            source_match = re.match(r"^/cv/graph/([^/]+)/", key)
            if source_match and source_match.group(1) not in keep:
                dropped_addr_keys.append(key)
                continue
            filtered_addr[key] = item
            continue
        if not isinstance(item, dict):
            continue
        addrs = item.get("addrs") or []
        source_match = re.match(r"^/cv/graph/([^/]+)/", key)
        if source_match and source_match.group(1) not in keep:
            dropped_addr_keys.append(key)
            continue
        kept_addrs = []
        for addr in addrs:
            if not isinstance(addr, dict):
                continue
            inst = str(addr.get("instance") or "").replace("/graph/", "", 1)
            port = addr.get("port")
            if inst in keep and (inst not in ports_by_inst or port in ports_by_inst[inst]):
                kept_addrs.append(addr)
        if addrs and not kept_addrs:
            dropped_addr_keys.append(key)
            continue
        new_item = dict(item)
        new_item["addrs"] = kept_addrs
        filtered_addr[key] = new_item
    out["addressings.json"] = (json.dumps(filtered_addr, indent=2, ensure_ascii=False) + "\n").encode("utf-8")

    if "snapshots.json" not in source_files:
        raise PipelineError("Band Backing source bundle has no snapshots.json")
    try:
        snap_doc = json.loads(source_files["snapshots.json"].decode("utf-8"))
    except ValueError as e:
        raise PipelineError("Band Backing source snapshots.json is not valid JSON: %s" % e)
    snaps = snap_doc.get("snapshots")
    if not isinstance(snaps, list):
        raise PipelineError("Band Backing source snapshots.json has no snapshots list")
    prefix = USER_FILES.rstrip("/") + "/"

    def rewrite_path(old):
        if isinstance(old, str) and old.startswith(prefix):
            rel = old[len(prefix):].lstrip("/")
            return os.path.normpath(os.path.join(user_files, *rel.split("/")))
        return old

    adapted_snaps = []
    for snap in snaps:
        if not isinstance(snap, dict):
            continue
        data = snap.get("data") if isinstance(snap.get("data"), dict) else {}
        new_data = {}
        for inst_name, pdata in data.items():
            if inst_name not in keep or not isinstance(pdata, dict):
                continue
            pdata = copy.deepcopy(pdata)
            params = pdata.get("parameters") if isinstance(pdata.get("parameters"), dict) else {}
            for uri in (NAM_MODEL_PARAM, AUDIOFILE_PATH_PARAM):
                entry = params.get(uri)
                if isinstance(entry, list) and entry:
                    new_path = rewrite_path(entry[0])
                    if new_path != entry[0]:
                        changed = list(entry)
                        changed[0] = new_path
                        params[uri] = changed
            pdata["parameters"] = params
            if keep[inst_name] == AUDIOFILE_URI:
                ports = pdata.get("ports") if isinstance(pdata.get("ports"), dict) else {}
                for port in PLUS_ONLY_AUDIO_PORTS:
                    ports.pop(port, None)
                pdata["bypassed"] = True
                ports["enabled"] = 0.0
                ports["volume"] = 100.0
                ports["host_sync"] = 0.0
                ports["loop_mode"] = 1.0
                pdata["ports"] = ports
            new_data[inst_name] = pdata
        adapted_snaps.append({"name": snap.get("name"), "data": new_data})

    entries = _rehearsal_set_entries(rehearsal_state)
    expected_names = [entry["snapshot_name"] for entry in entries]
    legacy_labels = _legacy_song_labels(song_title) - {song_label(song_title)}

    def stale_for_song(name):
        if not name:
            return False
        for label in legacy_labels:
            old_whole = REHEARSAL_SNAPSHOT_PREFIX + label
            old_suffix = " - " + REHEARSAL_SNAPSHOT_PREFIX + label
            if name == old_whole or name.startswith(old_whole + " - ") or name.endswith(old_suffix):
                return True
        return False

    kept_snaps = []
    inserted = False
    for snap in adapted_snaps:
        name = snap.get("name")
        if name == "Default":
            continue
        if name in expected_names or stale_for_song(name):
            if not inserted and name in expected_names:
                for entry in entries:
                    kept_snaps.append({
                        "name": entry["snapshot_name"],
                        "data": _desktop_rehearsal_snapshot_data(
                            entry, nam_target, nam_levels, user_files, keep),
                    })
                inserted = True
            continue
        kept_snaps.append(snap)
    if not inserted:
        for entry in entries:
            kept_snaps.append({
                "name": entry["snapshot_name"],
                "data": _desktop_rehearsal_snapshot_data(
                    entry, nam_target, nam_levels, user_files, keep),
            })
    seen_names = set()
    final_snaps = []
    for snap in kept_snaps:
        name = snap.get("name")
        if name in seen_names:
            continue
        seen_names.add(name)
        final_snaps.append(snap)
    for snap in final_snaps:
        _desktop_set_snapshot_note(snap, BAND_NOTE_TEXT)
    snap_doc["snapshots"] = final_snaps
    final_names = [snap.get("name") for snap in final_snaps]
    if expected_names and expected_names[0] in final_names:
        snap_doc["current"] = final_names.index(expected_names[0])
    elif final_snaps:
        current = snap_doc.get("current")
        if not isinstance(current, int) or isinstance(current, bool) or not (0 <= current < len(final_snaps)):
            snap_doc["current"] = 0
    out["snapshots.json"] = (json.dumps(snap_doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    return out, {
        "main_ttl": DESKTOP_BAND_TTL_NAME,
        "kept_instances": sorted(keep),
        "converted_instances": sorted(converted),
        "removed_instances": sorted(removed),
        "blocks": [name for name in instance_uris if name in keep] + [NOTES_INSTANCE],
        "note": _desktop_note_record(BAND_NOTE_TEXT),
        "connections": ["%s -> %s" % pair for pair in arcs],
        "snapshot_names": [snap.get("name") for snap in final_snaps],
        "song_snapshot_names": expected_names,
        "dropped_addressings": dropped_addr_keys,
        "plugins": {name: keep[name] for name in sorted(keep)},
        "ports": {name: sorted(ports_by_inst.get(name) or ()) for name in sorted(keep)},
    }


def _verify_desktop_rehearsal_bundle(bundle_dir, song_title, nam_target, nam_levels,
                                     rehearsal_state, paths, available_uris):
    problems = []
    ttl_name = None
    ttl_text = None
    for name in sorted(os.listdir(bundle_dir)):
        if not name.endswith(".ttl") or name == "manifest.ttl":
            continue
        if not os.path.isfile(os.path.join(bundle_dir, name)):
            continue
        with open(os.path.join(bundle_dir, name), "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        if re.search(r'doap:name\s+"%s"' % re.escape(BAND_BOARD_TITLE), text):
            ttl_name, ttl_text = name, text
            break
    if ttl_text is None:
        raise PipelineError("staged Band Backing bundle has no main TTL naming %r" % BAND_BOARD_TITLE)
    compact = " ".join(ttl_text.split())
    for forbidden in (STEM_CYCLER_URI, ANNOUNCER_URI, AUDIOFILE_PLUS_URI):
        if forbidden not in available_uris and ("<" + forbidden + ">") in ttl_text:
            problems.append("TTL still names unsupported plugin %s" % forbidden)
    ttl_chunks = _ttl_split(ttl_text)
    instance_uris = _ttl_plugin_instances(ttl_chunks)
    allowed_instances = {"nam": (NAM_URI,), NOTES_INSTANCE: (NOTES_URI,)}
    for role in REHEARSAL_PLAYER_NAMES:
        allowed_instances[role] = (AUDIOFILE_URI, AUDIOFILE_PLUS_URI)
    allowed_instances["cycler"] = (STEM_CYCLER_URI,)
    allowed_instances["announcer"] = (ANNOUNCER_URI,)
    for inst, uri in sorted(instance_uris.items()):
        if inst not in allowed_instances:
            problems.append("unexpected plugin block <%s> (%s)" % (inst, uri))
        elif uri not in allowed_instances[inst]:
            problems.append("plugin block <%s> has unexpected prototype %s" % (inst, uri))
    for required in ("nam", NOTES_INSTANCE) + REHEARSAL_PLAYER_NAMES:
        if required not in instance_uris:
            problems.append("TTL lacks the %s plugin block" % required)
    if NOTES_URI not in [uri for uri in instance_uris.values()]:
        problems.append("missing Notes documentation plugin prototype")
    if ("<" + NAM_URI + ">") not in ttl_text:
        problems.append("missing NAM plugin prototype")
    if ("<" + AUDIOFILE_URI + ">") not in ttl_text and AUDIOFILE_URI in available_uris:
        problems.append("missing stock Audio File plugin prototype")
    arcs = [("capture_1", "nam/input"), ("nam/output", "playback_1"),
            ("nam/output", "playback_2")]
    for role in REHEARSAL_PLAYER_NAMES:
        arcs.append((role + "/lv2_audio_out_1", "playback_1"))
        arcs.append((role + "/lv2_audio_out_2", "playback_2"))
    for src, dst in arcs:
        if ("ingen:tail <%s> ; ingen:head <%s> ." % (src, dst)) not in compact:
            problems.append("missing connection %s -> %s" % (src, dst))
    allowed_arcs = list(arcs)
    if "announcer" in instance_uris:
        allowed_arcs += [("announcer/out_l", "playback_1"), ("announcer/out_r", "playback_2")]
    for pair in _ttl_arc_pairs(ttl_chunks):
        if pair not in allowed_arcs:
            problems.append("unexpected connection %s -> %s" % pair)
    if len(_ttl_arc_pairs(ttl_chunks)) != len(allowed_arcs):
        problems.append("TTL has %d connections, expected %d" % (
            len(_ttl_arc_pairs(ttl_chunks)), len(allowed_arcs)))
    for role in REHEARSAL_PLAYER_NAMES:
        if ("<%s>" % role) not in ttl_text:
            problems.append("TTL lacks %s plugin block" % role)
    snapshots_path = os.path.join(bundle_dir, "snapshots.json")
    if not os.path.isfile(snapshots_path):
        raise PipelineError("staged Band Backing bundle has no snapshots.json")
    with open(snapshots_path, "r", encoding="utf-8") as fh:
        doc = json.load(fh)
    snaps = doc.get("snapshots") or []
    names = [snap.get("name") for snap in snaps]
    entries = _rehearsal_set_entries(rehearsal_state)
    expected_names = [entry["snapshot_name"] for entry in entries]
    if any(name == "Default" for name in names):
        problems.append("staged snapshots.json still has a Default snapshot")
    expected_note = _desktop_note_record(BAND_NOTE_TEXT)
    allowed_data = set(instance_uris)
    for snap in snaps:
        if not isinstance(snap, dict):
            continue
        data = snap.get("data") if isinstance(snap.get("data"), dict) else {}
        for key in data:
            if key not in allowed_data:
                problems.append("snapshot %r has stray plugin data %s" % (snap.get("name"), key))
        note_plugin = data.get(NOTES_INSTANCE)
        if not isinstance(note_plugin, dict):
            problems.append("snapshot %r lacks the Notes documentation block" % (snap.get("name"),))
        else:
            params = note_plugin.get("parameters") if isinstance(note_plugin.get("parameters"), dict) else {}
            text_entry = params.get(NOTES_TEXT_PARAM)
            if not (isinstance(text_entry, list) and len(text_entry) >= 2
                    and text_entry[0] == expected_note["text"] and text_entry[1] == "s"):
                problems.append("snapshot %r Notes text does not match the board note" % (snap.get("name"),))
            font_entry = params.get(NOTES_FONT_HEIGHT_PARAM)
            want_font = str(expected_note["font_height"])
            if not (isinstance(font_entry, list) and len(font_entry) >= 2
                    and str(font_entry[0]) == want_font and font_entry[1] == "i"):
                problems.append("snapshot %r Notes font height is not %s" % (snap.get("name"), want_font))
            if note_plugin.get("bypassed") is not False:
                problems.append("snapshot %r Notes should not be bypassed" % (snap.get("name"),))
    song_positions = []
    for entry in entries:
        title = entry["snapshot_name"]
        matches = [index for index, snap in enumerate(snaps) if snap.get("name") == title]
        if len(matches) != 1:
            problems.append("snapshots.json has %d snapshots named %r (expected 1)" % (len(matches), title))
            continue
        index = matches[0]
        song_positions.append(index)
        data = snaps[index].get("data") or {}
        for needed in ("nam",) + REHEARSAL_PLAYER_NAMES:
            if needed not in data:
                problems.append("snapshot %r lacks plugin data %s" % (title, needed))
        if "nam" in data:
            plugin = data["nam"]
            params = plugin.get("parameters") or {}
            got = (params.get(NAM_MODEL_PARAM) or [""])[0] if isinstance(params.get(NAM_MODEL_PARAM), list) else params.get(NAM_MODEL_PARAM)
            if got != os.path.normpath(nam_target):
                problems.append("snapshot %r NAM path is %r, expected %r" % (title, got, os.path.normpath(nam_target)))
            ports = plugin.get("ports") or {}
            for sym in ("input_level", "output_level"):
                want = float(nam_levels.get(sym, 0.0))
                got_port = ports.get(sym)
                if got_port is None or abs(float(got_port) - want) > 0.0005:
                    problems.append("snapshot %r NAM %s is %r, expected %s" % (title, sym, got_port, want))
            if plugin.get("bypassed") is not False:
                problems.append("snapshot %r NAM bypassed is %r, expected False" % (title, plugin.get("bypassed")))
        files = entry.get("files") or {}
        for role in REHEARSAL_PLAYER_NAMES:
            if role not in data:
                continue
            plugin = data[role]
            info = files.get(role) or {}
            filename = info.get("file") or os.path.basename(info.get("path") or "")
            want_path = os.path.normpath(os.path.join(paths["user_files"], AUDIO_FOLDER, filename))
            params = plugin.get("parameters") or {}
            raw = params.get(AUDIOFILE_PATH_PARAM)
            got = raw[0] if isinstance(raw, list) and raw else raw
            if got != want_path:
                problems.append("snapshot %r %s path is %r, expected %r" % (title, role, got, want_path))
            if not os.path.isfile(want_path):
                problems.append("staged audio file does not exist: %s" % want_path)
            ports = plugin.get("ports") or {}
            for plus_port in PLUS_ONLY_AUDIO_PORTS:
                if plus_port in ports:
                    problems.append("snapshot %r %s still has plus port %s" % (title, role, plus_port))
            if plugin.get("bypassed") is not True:
                problems.append("snapshot %r %s bypassed is %r, expected True" % (title, role, plugin.get("bypassed")))
            for sym, want in (("enabled", 0.0), ("volume", 100.0), ("host_sync", 0.0), ("loop_mode", 1.0)):
                got_port = ports.get(sym)
                if got_port is None or abs(float(got_port) - want) > 0.0005:
                    problems.append("snapshot %r %s %s is %r, expected %s" % (title, role, sym, got_port, want))
    if song_positions and song_positions != sorted(song_positions):
        problems.append("song snapshots are out of order: %r" % (song_positions,))
    if expected_names and expected_names[0] in names and doc.get("current") != names.index(expected_names[0]):
        problems.append("snapshots.json current is %r, expected song whole snapshot index %d" % (
            doc.get("current"), names.index(expected_names[0])))
    addressings_path = os.path.join(bundle_dir, "addressings.json")
    addr_keys = []
    if os.path.isfile(addressings_path):
        with open(addressings_path, "r", encoding="utf-8") as fh:
            addr = json.load(fh)
        addr_keys = sorted(addr.keys())
        for key in addr_keys:
            if key.startswith("/cv/graph/") and not any(
                    key.startswith("/cv/graph/%s/" % inst) for inst in instance_uris if inst != NOTES_INSTANCE):
                problems.append("addressings.json still names unsupported CV source %s" % key)
    else:
        problems.append("bundle has no addressings.json")
    if problems:
        raise PipelineError("desktop Band Backing bundle verification failed: " + "; ".join(problems))
    return {
        "bundle": bundle_dir,
        "title": BAND_BOARD_TITLE,
        "ttl_name": ttl_name,
        "snapshot_names": names,
        "current": doc.get("current"),
        "song_snapshots": {entry["snapshot_name"]: names.index(entry["snapshot_name"])
                           for entry in entries if entry["snapshot_name"] in names},
        "players": list(REHEARSAL_PLAYER_NAMES),
        "blocks": sorted(instance_uris),
        "note": expected_note,
        "connections": ["%s -> %s" % pair for pair in arcs],
        "addressings_json_keys": addr_keys,
        "expected_snapshots": expected_names,
    }


def cmd_desktop(args):
    song_dir = _song_dir(args)
    state = _load_state(song_dir)
    dry = bool(getattr(args, "dry_run", False))
    mod_desktop_dir = _desktop_install_dir(args)
    nam_ttl = _check_desktop_nam_ttl(mod_desktop_dir)
    paths = _desktop_paths(args)
    nam_path = _resolve_nam(args, song_dir, state)
    nam_info, tone_warnings = check_nam_capture(nam_path, song_dir)
    if getattr(args, "show_tone_check", True):
        print_nam_capture_check(nam_info, tone_warnings)
    backing_path, backing_key = _resolve_backing(args, song_dir, state)
    song_title = args.song
    snapshot_name = song_label(song_title)
    nam_name = os.path.basename(nam_path)
    backing_name = os.path.basename(backing_path)
    nam_target = os.path.normpath(os.path.join(paths["user_files"], NAM_FOLDER, nam_name))
    audio_target = os.path.normpath(os.path.join(paths["user_files"], AUDIO_FOLDER, backing_name))
    target_bundle = os.path.normpath(os.path.join(paths["pedalboards"], DESKTOP_BUNDLE_NAME))

    print("MOD Desktop NAM: lv2:minorVersion %d at %s" % (nam_ttl["minor_version"], nam_ttl["path"]))
    print("MOD Desktop paths: data %s; user-files %s; pedalboards %s" % (
        paths["data_dir"], paths["user_files"], paths["pedalboards"]))
    print("Song NAM: %s -> %s" % (nam_path, nam_target))
    print("Backing: %s -> %s" % (backing_path, audio_target))

    with tempfile.TemporaryDirectory(prefix="guitar-pipeline-desktop-") as tmp:
        source_desc, source_bundle = _load_desktop_bundle_source(args, tmp)
        source_files = _read_bundle_tree(source_bundle)
        # Pi-Stomp effect-* folders carry LV2 state presets and media for its own
        # bundle format; MOD Desktop reads the board TTL plus snapshots.json and
        # resolves NAM/audio paths through user-files directly.
        source_files = {name: data for name, data in source_files.items()
                        if not name.startswith("effect-")}
        source_files, converted_from_plus = _desktop_source_files_for_stock(source_files)
        if converted_from_plus:
            print("Converted Audio File Plus source bundle to stock Audio File for MOD Desktop")
        ttl_name, practice_ttl = _desktop_practice_ttl(source_files)
        cleaned_ttl, practice_adapt = _desktop_clean_practice_ttl(practice_ttl)
        practice_adapt["main_ttl"] = DESKTOP_STAGE_TTL_NAME
        source_files.pop(ttl_name, None)
        source_files[DESKTOP_STAGE_TTL_NAME] = cleaned_ttl.encode("utf-8")
        for extra_ttl in list(source_files):
            if (extra_ttl.endswith(".ttl") and "/" not in extra_ttl
                    and extra_ttl not in ("manifest.ttl", DESKTOP_STAGE_TTL_NAME)):
                del source_files[extra_ttl]
        source_files["manifest.ttl"] = _desktop_manifest_text(
            DESKTOP_STAGE_TTL_NAME).encode("utf-8")
        if practice_adapt["removed_instances"]:
            print("MOD Desktop practice omitted unrelated plugins: %s" %
                  ", ".join(practice_adapt["removed_instances"]))
        if "addressings.json" in source_files:
            try:
                addr_doc = json.loads(source_files["addressings.json"].decode("utf-8"))
            except ValueError:
                addr_doc = {}
            filtered_addr = _desktop_filter_addressings(addr_doc, {"nam", "audiofile"})
            source_files["addressings.json"] = (
                json.dumps(filtered_addr, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        if "snapshots.json" not in source_files:
            raise PipelineError("source bundle %s has no snapshots.json" % source_bundle)
        try:
            snap_doc = json.loads(source_files["snapshots.json"].decode("utf-8"))
        except ValueError as e:
            raise PipelineError("source snapshots.json is not valid JSON: %s" % e)
        snapshot_info = _rewrite_desktop_snapshots(
            snap_doc, song_title, paths["user_files"], nam_target, audio_target)
        source_files["snapshots.json"] = (
            json.dumps(snap_doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        bundle_sha = _bundle_files_sha256(source_files)
        bundle_unchanged = _bundle_is_unchanged(source_files, target_bundle)
        if bundle_unchanged:
            bundle_action = "unchanged"
        elif os.path.isdir(target_bundle):
            bundle_action = "replaced"
        else:
            bundle_action = "written"

        nam_copy = None
        audio_copy = None
        if not dry:
            nam_copy = _copy_desktop_user_file(nam_path, nam_target)
            audio_copy = _copy_desktop_user_file(backing_path, audio_target)
            print("NAM copy: %s (%d bytes, sha256 %s)" % (
                nam_copy["action"], nam_copy["bytes"], nam_copy["sha256"]))
            print("Backing copy: %s (%d bytes, sha256 %s)" % (
                audio_copy["action"], audio_copy["bytes"], audio_copy["sha256"]))
            if not bundle_unchanged:
                _write_desktop_bundle(source_files, target_bundle)
            print("Desktop bundle %s: %s (snapshot %r index %d, sha256 %s)" % (
                bundle_action, target_bundle, snapshot_name, snapshot_info["snapshot_index"], bundle_sha))
        else:
            nam_action = "skip" if (os.path.isfile(nam_target) and os.path.getsize(nam_target) == os.path.getsize(nam_path)) else "copy"
            audio_action = "skip" if (os.path.isfile(audio_target) and os.path.getsize(audio_target) == os.path.getsize(backing_path)) else "copy"
            print("dry-run: would %s NAM %s to %s (%d bytes)" % (
                nam_action, nam_name, nam_target, os.path.getsize(nam_path)))
            print("dry-run: would %s backing %s to %s (%d bytes)" % (
                audio_action, backing_name, audio_target, os.path.getsize(backing_path)))
            print("dry-run: would %s %s from %s; snapshots %r; song snapshot %r index %d%s" % (
                {"unchanged": "leave unchanged", "replaced": "replace", "written": "write"}[bundle_action],
                target_bundle, source_desc, snapshot_info["snapshot_names"], snapshot_name,
                snapshot_info["snapshot_index"], " (new)" if snapshot_info["created_snapshot"] else ""))
            print("dry-run: would verify snapshots.json, both staged paths, the three blocks (NAM, Audio File, Notes), the five connections and TTL title")
            live_probe = None
            mod_url = getattr(args, "mod_url", None) or DESKTOP_URL
            try:
                _json_request(_opener(), "GET", mod_url + "/pedalboard/list", timeout=3)
                live_probe = True
            except PipelineError:
                live_probe = False
            print("dry-run: MOD Desktop at %s is %s; would %s live list and snapshot-load check" % (
                mod_url, "answering" if live_probe else "not answering",
                "run the" if live_probe else "skip the"))
            return

        verified = _verify_desktop_bundle(
            target_bundle, song_title, nam_target, audio_target, snapshot_info)
        print("Verified snapshots.json: %r index %d; NAM=%s; Audio=%s" % (
            snapshot_name, verified["snapshot_index"], verified["nam_path"], verified["audiofile_path"]))
        print("Verified Audio File: bypassed=%s Enabled=%s Volume=%s Host Sync=%s Loop Mode=%s; NAM Input=%s Output=%s Quality=%s" % (
            verified["audio_bypassed"], verified["audio_ports"]["enabled"], verified["audio_ports"]["volume"],
            verified["audio_ports"]["host_sync"], verified["audio_ports"]["loop_mode"],
            verified["nam_ports"]["input_level"], verified["nam_ports"]["output_level"],
            verified["nam_ports"]["quality_scale"]))
        print("Verified TTL: title %r, blocks %s, five connections in %s" % (
            verified["title"], ", ".join(verified["blocks"]), verified["ttl_name"]))
        print("Verified Notes: %d-character Stage Backing note in every snapshot" % len(verified["note"]["text"]))

        live = _verify_desktop_live(
            getattr(args, "mod_url", None) or DESKTOP_URL, paths["pedalboards"],
            target_bundle, song_title, nam_target, audio_target)
        if live.get("available"):
            print("MOD Desktop at %s lists %r unbroken; snapshot %r index %d loaded" % (
                live["url"], BOARD_TITLE, snapshot_name, live["snapshot_index"]))
            print("Live NAM patch_set echo: %s" % live["nam_patch_echo"])
            print("Live Audio File output: length %.2f s, %d channels" % (
                live["audio_length"], live["audio_channels"]))
            if live.get("audio_patch_echo"):
                print("Live Audio File patch_set echo: %s" % live["audio_patch_echo"])
        else:
            print("MOD Desktop not checked: %s" % live.get("reason"))

    desktop_record = {
        "board": BOARD_TITLE,
        "bundle": target_bundle,
        "bundle_source": source_desc,
        "bundle_sha256": bundle_sha,
        "removed_instances": practice_adapt["removed_instances"],
        "blocks": verified["blocks"],
        "note": verified["note"],
        "user_files": {
            "dir": paths["user_files"],
            "nam": {
                "path": nam_target,
                "file": nam_name,
                "source": os.path.relpath(nam_path, song_dir).replace(os.sep, "/")
                if os.path.abspath(nam_path).startswith(os.path.abspath(song_dir) + os.sep) else nam_path,
                "action": nam_copy["action"],
                "bytes": nam_copy["bytes"],
                "sha256": nam_copy["sha256"],
            },
            "backing": {
                "path": audio_target,
                "file": backing_name,
                "key": backing_key,
                "source": os.path.relpath(backing_path, song_dir).replace(os.sep, "/")
                if os.path.abspath(backing_path).startswith(os.path.abspath(song_dir) + os.sep) else backing_path,
                "action": audio_copy["action"],
                "bytes": audio_copy["bytes"],
                "sha256": audio_copy["sha256"],
            },
        },
        "snapshot_index": verified["snapshot_index"],
        "snapshot_name": snapshot_name,
        "sizes": {
            "nam": nam_copy["bytes"],
            "backing": audio_copy["bytes"],
            "bundle": sum(len(data) for data in source_files.values()),
        },
        "sha256": {
            "nam": nam_copy["sha256"],
            "backing": audio_copy["sha256"],
            "bundle": bundle_sha,
        },
        "nam_ttl": nam_ttl,
        "nam_capture": nam_info,
        "tone_warnings": tone_warnings,
        "verification": verified,
        "live": live,
    }
    previous = state.get("desktop")
    previous_cmp = {k: v for k, v in previous.items() if k != "updated_utc"} if isinstance(previous, dict) else None
    if previous_cmp == desktop_record:
        print("practice.json desktop record unchanged")
    else:
        desktop_record["updated_utc"] = _utc_now()
        state["desktop"] = desktop_record
        _save_state(song_dir, state)
        print("Recorded desktop stage in %s" % _state_path(song_dir))


def _display_song_source(song_dir, path):
    abs_path = os.path.abspath(path)
    if abs_path.startswith(os.path.abspath(song_dir) + os.sep):
        return os.path.relpath(abs_path, song_dir).replace(os.sep, "/")
    return path


def _record_practice_mirror(state, record):
    mirrors = state.get("desktop_mirror") if isinstance(state.get("desktop_mirror"), dict) else {}
    mirrors = dict(mirrors)
    mirrors["practice"] = record
    mirrors["updated_utc"] = record.get("updated_utc") or _utc_now()
    state["desktop_mirror"] = mirrors


def _record_rehearsal_mirror(state, record):
    rehearsal = state.setdefault("rehearsal", {})
    rehearsal["desktop"] = record
    mirrors = state.get("desktop_mirror") if isinstance(state.get("desktop_mirror"), dict) else {}
    mirrors = dict(mirrors)
    mirrors["rehearsal"] = record
    mirrors["updated_utc"] = record.get("updated_utc") or _utc_now()
    state["desktop_mirror"] = mirrors


def _mirror_practice_to_desktop(args, song_dir, song_title, state):
    caps = _desktop_capabilities(args)
    if not caps["available"]:
        record = {"status": "skipped", "reason": caps["reason"], "updated_utc": _utc_now()}
        _record_practice_mirror(state, record)
        _save_state(song_dir, state)
        print("MOD Desktop mirror skipped (practice): %s" % caps["reason"])
        return record
    desk_args = argparse.Namespace(
        song=song_title,
        songs_dir=getattr(args, "songs_dir", None) or DEFAULT_SONGS_DIR,
        nam=getattr(args, "nam", None),
        backing=getattr(args, "backing", None),
        bundle_source=getattr(args, "bundle_source", None),
        pistomp=getattr(args, "pistomp", None) or PISTOMP_URL,
        mod_url=getattr(args, "mod_url", None) or DESKTOP_URL,
        mod_desktop_dir=getattr(args, "mod_desktop_dir", None),
        mod_data_dir=getattr(args, "mod_data_dir", None),
        user_files=getattr(args, "user_files", None),
        pedalboards_dir=getattr(args, "pedalboards_dir", None),
        dry_run=False,
        show_tone_check=False,
    )
    try:
        cmd_desktop(desk_args)
    except Exception as e:
        current = _load_state(song_dir)
        record = {"status": "failed", "error": str(e), "updated_utc": _utc_now()}
        _record_practice_mirror(current, record)
        _save_state(song_dir, current)
        print("MOD Desktop mirror failed (practice): %s" % e)
        state.clear()
        state.update(current)
        return record
    current = _load_state(song_dir)
    desktop = current.get("desktop") if isinstance(current.get("desktop"), dict) else {}
    record = {
        "status": "mirrored",
        "bundle": desktop.get("bundle"),
        "bundle_sha256": desktop.get("bundle_sha256"),
        "snapshot_name": desktop.get("snapshot_name"),
        "snapshot_index": desktop.get("snapshot_index"),
        "updated_utc": _utc_now(),
    }
    _record_practice_mirror(current, record)
    _save_state(song_dir, current)
    state.clear()
    state.update(current)
    print("MOD Desktop mirror complete (practice): %s snapshot %r" % (
        record.get("bundle"), record.get("snapshot_name")))
    return record


def _mirror_rehearsal_to_desktop(args, song_dir, song_title, state, print_check=False):
    rehearsal = state.setdefault("rehearsal", {})
    entries = _rehearsal_set_entries(rehearsal)
    if not entries:
        record = {"status": "skipped", "reason": "no rehearsal sets recorded", "updated_utc": _utc_now()}
        _record_rehearsal_mirror(state, record)
        _save_state(song_dir, state)
        print("MOD Desktop mirror skipped (rehearsal): no rehearsal sets recorded")
        return record
    caps = _desktop_capabilities(args)
    if not caps["available"]:
        record = {"status": "skipped", "reason": caps["reason"], "updated_utc": _utc_now()}
        _record_rehearsal_mirror(state, record)
        _save_state(song_dir, state)
        print("MOD Desktop mirror skipped (rehearsal): %s" % caps["reason"])
        return record
    paths = caps["paths"]
    mod_url = getattr(args, "mod_url", None) or DESKTOP_URL
    try:
        nam_path = _resolve_nam(args, song_dir, state)
        nam_info, tone_warnings = check_nam_capture(nam_path, song_dir)
        if print_check:
            print_nam_capture_check(nam_info, tone_warnings)
        nam_target = os.path.normpath(os.path.join(
            paths["user_files"], NAM_FOLDER, os.path.basename(nam_path)))
        nam_levels = rehearsal.get("nam_levels") or ((rehearsal.get("deploy") or {}).get("nam_levels")) or {}
        nam_levels = {
            "input_level": float(nam_levels.get("input_level", 0.0)),
            "output_level": float(nam_levels.get("output_level", 0.0)),
        }
        audio_sources = {}
        missing = []
        for entry in entries:
            files = entry.get("files") or {}
            for role in REHEARSAL_PLAYER_NAMES:
                info = files.get(role) or {}
                rel = info.get("path")
                filename = info.get("file") or (os.path.basename(rel) if rel else "")
                local = os.path.join(song_dir, rel) if rel else ""
                if not filename or not os.path.isfile(local):
                    missing.append("%s/%s" % (entry.get("snapshot_name"), role))
                    continue
                audio_sources[filename] = local
        if missing:
            raise PipelineError("missing rehearsal audio sources for MOD Desktop: %s" % ", ".join(missing))
        with tempfile.TemporaryDirectory(prefix="guitar-pipeline-desktop-rehearsal-") as tmp:
            source_desc, source_bundle = _load_desktop_rehearsal_source(args, tmp)
            source_files = _read_bundle_tree(source_bundle)
            adapted_files, adaptation = _desktop_adapt_rehearsal_bundle(
                source_files, caps["uris"], song_title, rehearsal,
                paths["user_files"], nam_target, nam_levels)
            nam_copy = _copy_desktop_user_file(nam_path, nam_target)
            audio_copies = {}
            for filename in sorted(audio_sources):
                target = os.path.normpath(os.path.join(paths["user_files"], AUDIO_FOLDER, filename))
                copied = _copy_desktop_user_file(audio_sources[filename], target)
                audio_copies[filename] = {
                    "path": target,
                    "file": filename,
                    "source": _display_song_source(song_dir, audio_sources[filename]),
                    "action": copied["action"],
                    "bytes": copied["bytes"],
                    "sha256": copied["sha256"],
                }
            target_bundle = os.path.normpath(os.path.join(
                paths["pedalboards"], DESKTOP_BAND_BUNDLE_NAME))
            bundle_sha = _bundle_files_sha256(adapted_files)
            bundle_unchanged = _bundle_is_unchanged(adapted_files, target_bundle)
            if bundle_unchanged:
                bundle_action = "unchanged"
            elif os.path.isdir(target_bundle):
                bundle_action = "replaced"
            else:
                bundle_action = "written"
            if not bundle_unchanged:
                _write_desktop_bundle(adapted_files, target_bundle)
            verified = _verify_desktop_rehearsal_bundle(
                target_bundle, song_title, nam_target, nam_levels, rehearsal, paths, caps["uris"])
            live = _verify_desktop_rehearsal_live(
                mod_url, paths["pedalboards"], target_bundle,
                nam_target, rehearsal, paths)
        print("MOD Desktop Band Backing: %s (%s, snapshot %s)" % (
            target_bundle, bundle_action, ", ".join(repr(name) for name in verified["snapshot_names"])))
        if adaptation["removed_instances"]:
            print("MOD Desktop rehearsal omitted unsupported plugins: %s" %
                  ", ".join(adaptation["removed_instances"]))
        if live.get("available"):
            print("MOD Desktop rehearsal live check: %d snapshot(s) loaded" % len(live.get("checks") or []))
        else:
            print("MOD Desktop rehearsal not checked live: %s" % live.get("reason"))
        print("MOD Desktop rehearsal note: %d characters in every snapshot" %
              len(verified["note"]["text"]))
        record = {
            "status": "mirrored",
            "board": BAND_BOARD_TITLE,
            "bundle": target_bundle,
            "bundle_source": source_desc,
            "bundle_sha256": bundle_sha,
            "bundle_action": bundle_action,
            "removed_instances": adaptation["removed_instances"],
            "converted_instances": adaptation["converted_instances"],
            "blocks": verified["blocks"],
            "note": verified["note"],
            "plugins": adaptation["plugins"],
            "snapshots": adaptation["snapshot_names"],
            "song_snapshots": adaptation["song_snapshot_names"],
            "user_files": {
                "dir": paths["user_files"],
                "nam": {
                    "path": nam_target,
                    "file": os.path.basename(nam_path),
                    "source": _display_song_source(song_dir, nam_path),
                    "action": nam_copy["action"],
                    "bytes": nam_copy["bytes"],
                    "sha256": nam_copy["sha256"],
                },
                "audio": audio_copies,
            },
            "nam_capture": nam_info,
            "tone_warnings": tone_warnings,
            "verification": verified,
            "live": live,
            "updated_utc": _utc_now(),
        }
    except Exception as e:
        record = {"status": "failed", "error": str(e), "updated_utc": _utc_now()}
        _record_rehearsal_mirror(state, record)
        _save_state(song_dir, state)
        print("MOD Desktop mirror failed (rehearsal): %s" % e)
        return record
    _record_rehearsal_mirror(state, record)
    _save_state(song_dir, state)
    print("Recorded rehearsal desktop mirror in %s" % _state_path(song_dir))
    return record


def cmd_desktop_rehearsal(args):
    song_dir = _song_dir(args)
    state = _load_state(song_dir)
    record = _mirror_rehearsal_to_desktop(args, song_dir, args.song, state, print_check=True)
    if record.get("status") != "mirrored":
        raise PipelineError("MOD Desktop rehearsal mirror %s: %s" % (
            record.get("status"), record.get("reason") or record.get("error")))
    return record


def cmd_deploy(args):
    song_dir = _song_dir(args)
    state = _load_state(song_dir)
    dry = bool(getattr(args, "dry_run", False))
    base, file_base, hostname = _pistomp_hosts(args)
    opener = _opener()
    boards = _json_request(opener, "GET", base + "/pedalboard/list", timeout=30)
    board = next((b for b in boards if b.get("title") == BOARD_TITLE), None)
    if not board:
        raise PipelineError("Pi-Stomp board %r was not found; build it first" % BOARD_TITLE)
    bundle = board.get("bundle") or BOARD_BUNDLE
    nam_path = _resolve_nam(args, song_dir, state)
    nam_info, tone_warnings = check_nam_capture(nam_path, song_dir)
    print_nam_capture_check(nam_info, tone_warnings)
    backing_path, backing_key = _resolve_backing(args, song_dir, state)
    nam_name = os.path.basename(nam_path)
    backing_name = os.path.basename(backing_path)
    nam_target = USER_FILES + "/" + NAM_FOLDER + "/" + nam_name
    audio_target = USER_FILES + "/" + AUDIO_FOLDER + "/" + backing_name
    song_title = getattr(args, "song")
    snapshot_name = song_label(song_title)
    stale_snapshot_names = sorted(_legacy_song_labels(song_title) - {snapshot_name})
    status, _, cur = _request(opener, "GET", base + "/pedalboard/current", timeout=20)
    current_before = cur.decode("utf-8", "replace").strip()

    if dry:
        for folder, fname, size in ((NAM_FOLDER, nam_name, os.path.getsize(nam_path)),
                                    (AUDIO_FOLDER, backing_name, os.path.getsize(backing_path))):
            st, rsize, _ = _file_manager_head(file_base, folder, fname, opener)
            action = "skip" if st == 200 and rsize == size else "upload"
            print("dry-run: would %s %s to %s (%d bytes)" % (action, fname, folder, size))
        print("dry-run: would load %s, set snapshot %r to NAM %s and Audio File %s, Enabled 0, Volume 100, Host Sync 0"
              % (bundle, snapshot_name, nam_target, audio_target))
        print("dry-run: would save bundle, verify snapshots.json/TTL, save a fresh backup, and restore current board %s"
              % (current_before or "(none)"))
        return

    uploads = {}
    uploads["nam"] = _upload_user_file(file_base, NAM_FOLDER, nam_path, opener)
    uploads["backing"] = _upload_user_file(file_base, AUDIO_FOLDER, backing_path, opener)
    print("NAM model %s: %s -> %s" % (nam_name, uploads["nam"][0], nam_target))
    print("Audio backing %s: %s -> %s" % (backing_name, uploads["backing"][0], audio_target))

    base_levels = _read_base_nam_levels(base, bundle, opener)
    live = _materialize_snapshot(base, bundle, snapshot_name, nam_target, audio_target, base_levels, opener)
    print("Snapshot %r index %d (%s)" % (
        snapshot_name, live["snapshot_index"], "updated existing" if live["updated_existing"] else "created"))
    print("Bound footswitch D via MIDI learn: %s" % live["midi_learn"])
    removed = _remove_default_snapshot(base, snapshot_name, opener, stale_names=stale_snapshot_names)
    if removed["removed"]:
        print("Removed snapshots %s; snapshot %r is now index %d" % (
            ", ".join(repr(name) for name in removed["removed_names"]),
            snapshot_name, removed["song_index"]))
    live["snapshot_index"] = removed["song_index"]

    save_data = urllib.parse.urlencode({"title": BOARD_TITLE, "asNew": "0"}).encode("utf-8")
    status, _, body = _request(
        opener, "POST", base + "/pedalboard/save", data=save_data,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "X-Requested-With": "XMLHttpRequest",
        },
        timeout=60,
    )
    try:
        saved = json.loads(body.decode("utf-8", "replace"))
    except ValueError:
        saved = {}
    if status != 200 or not saved.get("ok"):
        raise PipelineError("pedalboard/save failed: HTTP %s %s" % (status, body[:300]))
    if os.path.basename(saved.get("bundlepath", "")) != os.path.basename(bundle):
        raise PipelineError("pedalboard/save saved %r instead of %r" % (saved.get("bundlepath"), bundle))
    print("Saved board %r: %s" % (BOARD_TITLE, saved.get("bundlepath")))

    verified = _verify_bundle(base, bundle, snapshot_name, nam_target, audio_target, opener,
                              base_levels=base_levels, stale_names=stale_snapshot_names)
    verified["nam_capture"] = nam_info
    verified["tone_warnings"] = tone_warnings
    if live.get("audio_outputs", {}).get("length", 0) <= 0:
        print("Note: Audio File live length output was not observed; path acceptance came from MOD-UI patch_set feedback.")
    else:
        print("Audio File live output: length %.2f s, %d channels" % (
            live["audio_outputs"].get("length", 0.0), int(live["audio_outputs"].get("num_channels", 0))))
    print("Verified snapshots.json: snapshot %r id %d; NAM path=%s; Audio path=%s" % (
        snapshot_name, verified["snapshot_index"], verified["nam_path"], verified["audio_path"]))
    print("Verified Audio File: Enabled=%s Volume=%s Host Sync=%s Loop Mode=%s; NAM levels Input=%s Output=%s" % (
        verified["audio_ports"]["enabled"], verified["audio_ports"]["volume"],
        verified["audio_ports"]["host_sync"], verified["audio_ports"]["loop_mode"],
        verified["nam_levels"]["input_level"], verified["nam_levels"]["output_level"]))
    print("Verified footswitch D: Audio File Enabled <- MIDI channel 13 (14 on footswitch), CC 63; saved in %s; addressings.json keys %s"
          % (verified["ttl_name"], verified["addressings_json_keys"]))

    backups_dir = getattr(args, "backups_dir", None) or DEFAULT_BACKUPS_DIR
    backup = _run_fresh_backup(hostname, backups_dir)
    print("Fresh backup: %s (boards %d, archive sha256 %s)" % (
        backup["dir"], backup["boards"], backup["archive_sha256"]))

    restored = None
    if current_before and current_before != bundle:
        _load_board(base, current_before, opener)
        restored = current_before
        print("Restored current board: %s" % restored)

    state["nam"] = {
        "path": os.path.relpath(nam_path, song_dir).replace(os.sep, "/")
        if os.path.abspath(nam_path).startswith(os.path.abspath(song_dir) + os.sep) else nam_path,
        "file": nam_name,
    }
    state["deploy"] = {
        "board": BOARD_TITLE,
        "bundle": bundle,
        "snapshot_name": snapshot_name,
        "snapshot_index": verified["snapshot_index"],
        "nam_file": nam_name,
        "nam_target": nam_target,
        "backing_file": backing_name,
        "backing_target": audio_target,
        "backing_key": backing_key,
        "uploads": {
            "nam": {"status": uploads["nam"][0], "url": uploads["nam"][1]},
            "backing": {"status": uploads["backing"][0], "url": uploads["backing"][1]},
        },
        "live": {
            "updated_existing": live["updated_existing"],
            "audio_outputs": live.get("audio_outputs"),
            "nam_patch_echo": live.get("nam_echo"),
            "audio_patch_echo": live.get("audio_echo"),
        },
        "verification": verified,
        "backup": backup,
        "current_before": current_before,
        "restored_board": restored,
        "updated_utc": _utc_now(),
    }
    _save_state(song_dir, state)
    print("Deploy complete; state saved to %s" % _state_path(song_dir))
    _mirror_practice_to_desktop(args, song_dir, song_title, state)


def _find_media_tool(name, explicit=None):
    if explicit:
        if os.path.isfile(explicit) or shutil.which(explicit):
            return explicit
        raise PipelineError("%s not found: %s" % (name, explicit))
    env_key = "%s_PATH" % name.upper()
    if os.environ.get(env_key):
        candidate = os.environ[env_key]
        if os.path.isfile(candidate) or shutil.which(candidate):
            return candidate
    exe = name + (".exe" if os.name == "nt" else "")
    dirs = []
    if os.environ.get("FFMPEG_DIR"):
        dirs.append(os.environ["FFMPEG_DIR"])
    config = os.environ.get("STEMDECK_CONFIG") or r"C:\StemDeck\data\config.json"
    if os.path.isfile(config):
        try:
            with open(config, "r", encoding="utf-8") as fh:
                cfg = json.load(fh)
            key = "ffprobePath" if name == "ffprobe" else "ffmpegPath"
            if cfg.get(key):
                candidate = cfg[key]
                if os.path.isfile(candidate):
                    return candidate
                dirs.append(os.path.dirname(candidate))
        except (OSError, ValueError):
            pass
    for folder in dirs:
        candidate = os.path.join(folder, exe)
        if os.path.isfile(candidate):
            return candidate
    found = shutil.which(name)
    if found:
        return found
    raise PipelineError("%s is required for rehearsal audio assembly; pass it or set %s" % (name, env_key))


def _probe_audio(path, ffprobe=None):
    tool = _find_media_tool("ffprobe", ffprobe)
    proc = subprocess.run(
        [tool, "-v", "error", "-select_streams", "a:0", "-show_entries",
         "stream=codec_name,sample_rate,channels,duration_ts,duration,bits_per_raw_sample",
         "-of", "json", path],
        capture_output=True, text=True, timeout=120,
    )
    if proc.returncode != 0:
        raise PipelineError("ffprobe failed on %s: %s" % (path, proc.stderr.strip()[:300]))
    try:
        doc = json.loads(proc.stdout or "{}")
        streams = doc.get("streams") or []
        if not streams:
            raise PipelineError("ffprobe found no audio stream in %s" % path)
        stream = streams[0]
        codec = str(stream.get("codec_name") or "").lower()
        sample_rate = int(stream.get("sample_rate") or 0)
        channels = int(stream.get("channels") or 0)
        frames = stream.get("duration_ts")
        if frames is None:
            duration = float(stream.get("duration") or 0.0)
            frames = int(round(duration * sample_rate)) if sample_rate else 0
        frames = int(frames)
        duration = float(stream.get("duration") or 0.0)
        if not duration and sample_rate:
            duration = frames / float(sample_rate)
        bits = stream.get("bits_per_raw_sample")
        try:
            bits = int(bits) if bits is not None else None
        except (TypeError, ValueError):
            bits = None
    except (ValueError, TypeError) as e:
        raise PipelineError("could not parse ffprobe output for %s: %s" % (path, e))
    if not sample_rate or not channels or frames <= 0:
        raise PipelineError("ffprobe reported an empty or invalid audio stream for %s" % path)
    return {
        "codec": codec,
        "sample_rate": sample_rate,
        "channels": channels,
        "frames": frames,
        "duration": duration,
        "bits": bits,
    }


def _probe_flac(path, ffprobe=None, label="audio file"):
    info = _probe_audio(path, ffprobe)
    if info["codec"] != "flac":
        raise PipelineError("%s is not FLAC (codec %s): %s" % (label, info["codec"], path))
    return info


def _write_zeros(stream, nbytes):
    chunk = b"\x00" * (1024 * 1024)
    remaining = nbytes
    while remaining > 0:
        part = chunk if remaining >= len(chunk) else chunk[:remaining]
        stream.write(part)
        remaining -= len(part)


def _encode_flac(out_path, sample_rate, channels, sample_fmt, write_fn, ffmpeg=None):
    tool = _find_media_tool("ffmpeg", ffmpeg)
    cmd = [
        tool, "-y", "-v", "error",
        "-f", "s32le" if sample_fmt == "s32le" else "s16le",
        "-ar", str(sample_rate), "-ac", str(channels), "-i", "pipe:0",
        "-c:a", "flac", "-sample_fmt", "s32" if sample_fmt == "s32le" else "s16",
        "-compression_level", "5", out_path,
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        write_fn(proc.stdin)
        proc.stdin.close()
        err = proc.stderr.read()
        rc = proc.wait(timeout=600)
    except Exception:
        try:
            proc.kill()
        except OSError:
            pass
        raise
    finally:
        try:
            proc.stderr.close()
        except OSError:
            pass
    if rc != 0:
        raise PipelineError("ffmpeg failed encoding %s: %s" % (out_path, err.decode("utf-8", "replace").strip()[:400]))


def _copy_decoded_stem(source_path, stdin, sample_rate, channels, music_start_frame, music_frames, ffmpeg=None):
    tool = _find_media_tool("ffmpeg", ffmpeg)
    frame_bytes = channels * 4
    cmd = [
        tool, "-v", "error", "-i", source_path,
        "-f", "s32le", "-ar", str(sample_rate), "-ac", str(channels), "pipe:1",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    completed = False
    try:
        skip = music_start_frame * frame_bytes
        while skip > 0:
            chunk = proc.stdout.read(min(skip, 1024 * 1024))
            if not chunk:
                raise PipelineError("stem ended before section start in %s" % source_path)
            skip -= len(chunk)
        remaining = music_frames * frame_bytes
        while remaining > 0:
            chunk = proc.stdout.read(min(remaining, 1024 * 1024))
            if not chunk:
                raise PipelineError("stem ended at %d bytes short of %d music frames in %s" % (
                    remaining, music_frames, source_path))
            stdin.write(chunk)
            remaining -= len(chunk)
        completed = True
    finally:
        # A section stops before the end of the source, so the decoder is cut
        # off on purpose and may report a broken pipe; only read its error
        # text when the expected range was not fully copied.
        try:
            proc.stdout.close()
        except OSError:
            pass
        if completed:
            err = b""
        else:
            err = proc.stderr.read()
        try:
            proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        try:
            proc.stderr.close()
        except OSError:
            pass
    if not completed:
        raise PipelineError("ffmpeg failed decoding %s: %s" % (source_path, err.decode("utf-8", "replace").strip()[:300]))


def _click_leadin_pcm(sample_rate, channels, leadin_frames, click_offsets_frames):
    buf = bytearray(leadin_frames * channels * 2)
    click_len = max(1, int(round(0.045 * sample_rate)))
    for index, offset in enumerate(click_offsets_frames):
        if offset < 0 or offset >= leadin_frames:
            continue
        # First beat is the accented downbeat: higher pitch and level.
        freq = 1760.0 if index == 0 else 1175.0
        amp = 0.80 if index == 0 else 0.45
        count = min(click_len, leadin_frames - offset)
        for n in range(count):
            env = math.exp(-n / (sample_rate * 0.012))
            sample = int(32767.0 * amp * env * math.sin(2.0 * math.pi * freq * n / sample_rate))
            for ch in range(channels):
                struct.pack_into("<h", buf, ((offset + n) * channels + ch) * 2, sample)
    return bytes(buf)


def _grid_bar_list(grid):
    beats = [float(v) for v in grid["beats"]]
    marks = sorted((int(r["beat"]), int(r["beats_per_bar"])) for r in grid["regions"])
    starts = [int(v) for v in grid["bar_starts"]]
    bars = []
    for bi, start in enumerate(starts):
        meter = next((m for s, m in reversed(marks) if s <= start), marks[0][1] if marks else 4)
        start_time = beats[start]
        next_start = starts[bi + 1] if bi + 1 < len(starts) else None
        if next_start is not None:
            actual_beats = max(1, next_start - start)
            end_time = beats[next_start]
        elif grid.get("partial_beats"):
            actual_beats = max(1, len(beats) - start)
            end_time = float(grid["duration"])
        else:
            actual_beats = max(1, min(meter, len(beats) - start))
            if start + 1 < len(beats):
                interval = beats[start + 1] - beats[start]
            elif start > 0:
                interval = beats[start] - beats[start - 1]
            else:
                interval = float(grid["duration"]) / max(1, actual_beats)
            end_time = start_time + actual_beats * interval
        length = max(0.0, end_time - start_time)
        offsets = [max(0.0, beats[start + i] - start_time) for i in range(actual_beats)]
        bars.append({
            "bar_index": bi + 1,
            "start_beat": start,
            "meter": actual_beats,
            "start_seconds": round(start_time, 6),
            "length_seconds": round(length, 6),
            "click_offsets_seconds": [round(v, 6) for v in offsets],
        })
    return bars


def _select_countin_bar(grid, section_start=None):
    bars = _grid_bar_list(grid)
    if not bars:
        raise PipelineError("StemDeck beat grid has no bars for the count-in")
    if section_start is None or float(section_start) <= 0.05:
        return bars[0]
    best = min(bars, key=lambda b: abs(b["start_seconds"] - float(section_start)))
    if abs(best["start_seconds"] - float(section_start)) <= 0.08:
        return best
    earlier = [b for b in bars if b["start_seconds"] <= float(section_start) + 1e-6]
    return earlier[-1] if earlier else bars[0]


def _plan_rehearsal_set(song_title, grid, sample_rate, channels, stem_frames, section=None):
    if section:
        start_s = float(section["start"])
        end_s = float(section["end"])
        if not (math.isfinite(start_s) and math.isfinite(end_s)) or start_s < 0 or end_s <= start_s:
            raise PipelineError("section %r has invalid range %.3f-%.3f s" % (section["name"], start_s, end_s))
        music_start_frame = int(round(start_s * sample_rate))
        music_end_frame = min(stem_frames, int(round(end_s * sample_rate)))
        if music_start_frame < 0 or music_start_frame >= stem_frames:
            raise PipelineError("section %r start %.3f s is outside the stem length" % (section["name"], start_s))
        if music_end_frame <= music_start_frame:
            raise PipelineError("section %r ends at or before its start" % section["name"])
        music_frames = music_end_frame - music_start_frame
        bar = _select_countin_bar(grid, start_s)
    else:
        music_start_frame = 0
        music_end_frame = stem_frames
        music_frames = stem_frames
        bar = _select_countin_bar(grid, None)
    guard_frames = int(round(GUARD_SECONDS * sample_rate))
    leadin_frames = int(round(bar["length_seconds"] * sample_rate))
    if guard_frames <= 0 or leadin_frames <= 0 or music_frames <= 0:
        raise PipelineError("rehearsal set has an empty guard, lead-in or music region")
    click_offsets = []
    for offset in bar["click_offsets_seconds"]:
        frame = int(round(offset * sample_rate))
        click_offsets.append(max(0, min(leadin_frames - 1, frame)))
    pre_roll_frames = guard_frames + leadin_frames
    click_frames = pre_roll_frames + music_frames
    click_loop_start = round(100.0 * pre_roll_frames / float(click_frames), 9)
    stem_loop_start = round(100.0 * music_start_frame / float(stem_frames), 9)
    stem_loop_end = round(100.0 * music_end_frame / float(stem_frames), 9)
    return {
        "song": song_title,
        "section": ({"name": section["name"], "start": start_s, "end": end_s} if section else None),
        "bar": bar,
        "guard_frames": guard_frames,
        "leadin_frames": leadin_frames,
        "pre_roll_frames": pre_roll_frames,
        "pre_roll_seconds": round(pre_roll_frames / float(sample_rate), 9),
        "music_start_frame": music_start_frame,
        "music_end_frame": music_end_frame,
        "music_frames": music_frames,
        "stem_frames": int(stem_frames),
        "click_frames": click_frames,
        "click_loop_start_percent": click_loop_start,
        "click_loop_end_percent": 100.0,
        "stem_loop_start_percent": stem_loop_start,
        "stem_loop_end_percent": stem_loop_end,
        "click_offsets_frames": click_offsets,
        "sample_rate": sample_rate,
        "channels": channels,
    }


def _rehearsal_role_loop(entry, role):
    # Entries from the full-stem design carry separate click and stem loop
    # points; older saved entries keep one shared range for every player.
    loops = entry.get("loops")
    if isinstance(loops, dict) and loops.get(role) is not None:
        pair = loops[role]
        return float(pair[0]), float(pair[1])
    if role == "click" and entry.get("click_loop_start_percent") is not None:
        return (float(entry["click_loop_start_percent"]),
                float(entry.get("click_loop_end_percent", 100.0)))
    if role != "click" and entry.get("stem_loop_start_percent") is not None:
        return (float(entry["stem_loop_start_percent"]),
                float(entry.get("stem_loop_end_percent", 100.0)))
    return float(entry["loop_start_percent"]), float(entry.get("loop_end_percent", 100.0))


def _rehearsal_role_frames(entry, role):
    frames = entry.get("frames")
    if isinstance(frames, dict) and role in frames and frames.get(role):
        return int(frames[role])
    if role == "click" and entry.get("click_frames"):
        return int(entry["click_frames"])
    if role != "click" and entry.get("stem_frames"):
        return int(entry["stem_frames"])
    return int(entry.get("total_frames") or 0)


def _rehearsal_role_seconds(entry, role):
    frames = _rehearsal_role_frames(entry, role)
    rate = float(entry.get("sample_rate") or 44100.0)
    return frames / rate if frames and rate else 0.0


def _rehearsal_entry_pre_roll(entry):
    if entry.get("pre_roll_seconds") is not None:
        return float(entry["pre_roll_seconds"])
    guard = int(entry.get("guard_frames") or 0)
    leadin = int(entry.get("leadin_frames") or 0)
    rate = float(entry.get("sample_rate") or 44100.0)
    return (guard + leadin) / rate if rate else 0.0


def _rehearsal_shared_stem_file(song_title, role):
    return "%s - rehearsal - %s.flac" % (clean_name(song_title), role)

def _rehearsal_set_key(section):
    return "whole" if not section else "section:%s" % section["name"]


def _rehearsal_snapshot_name(song_title, section_name=None):
    # Section first so the MOD-UI Snapshots menu and the Pi-Stomp title bar
    # lead with the section name; the abbreviated song title fits the LCD.
    label = clean_name(section_name) if section_name else "Whole"
    return label + " - " + REHEARSAL_SNAPSHOT_PREFIX + song_label(song_title)


def _rehearsal_file_base(song_title, section_name=None):
    base = clean_name(song_title) + " - rehearsal"
    if section_name:
        base += " - " + clean_name(section_name)
    return base


def _export_stem_flac(stemdeck, job_id, stem, dest, opener, ffprobe=None):
    if not stem:
        raise PipelineError("stem name is required")
    if not dest.lower().endswith(".flac"):
        raise PipelineError("per-stem export refuses non-FLAC destination: %s" % dest)
    url = _mixdown_url(stemdeck, job_id, "flac", [stem])
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = dest + ".part"
    size = 0
    digest = hashlib.sha256()
    try:
        req = urllib.request.Request(url)
        try:
            with opener.open(req, timeout=600) as resp, open(tmp, "wb") as out:
                while True:
                    chunk = resp.read(1024 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
                    digest.update(chunk)
                    size += len(chunk)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            raise PipelineError("StemDeck export of %s failed: HTTP %s: %s" % (stem, e.code, body[:300]))
        except urllib.error.URLError as e:
            raise PipelineError("cannot reach StemDeck export %s: %s" % (url, e.reason))
        if size <= 0:
            raise PipelineError("StemDeck export of stem %r returned an empty file" % stem)
        os.replace(tmp, dest)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    try:
        info = _probe_flac(dest, ffprobe, label="stem %s export" % stem)
    except PipelineError:
        try:
            os.remove(dest)
        except OSError:
            pass
        raise
    info.update({"stem": stem, "path": dest, "file": os.path.basename(dest), "bytes": size,
                 "sha256": digest.hexdigest(), "export_url": url})
    return info


def _validate_stem_probes(probes):
    rates = {name: info["sample_rate"] for name, info in probes.items()}
    channels = {name: info["channels"] for name, info in probes.items()}
    frames = {name: info["frames"] for name, info in probes.items()}
    if len(set(rates.values())) != 1:
        raise PipelineError("rehearsal stems have mismatched sample rates (%s); refusing to resample" % (
            ", ".join("%s=%s" % pair for pair in sorted(rates.items()))))
    if len(set(channels.values())) != 1:
        raise PipelineError("rehearsal stems have mismatched channel counts (%s)" % (
            ", ".join("%s=%s" % pair for pair in sorted(channels.items()))))
    if len(set(frames.values())) != 1:
        raise PipelineError("rehearsal stems have mismatched frame counts (%s); refusing to pad or resample" % (
            ", ".join("%s=%s" % pair for pair in sorted(frames.items()))))
    return next(iter(rates.values())), next(iter(channels.values())), next(iter(frames.values()))


def _ensure_export_stems(song_dir, song_title, state, job_id, job, stemdeck, opener, dry=False, ffprobe=None):
    stems = _job_stems(job)
    missing = [name for name in REHEARSAL_STEMS if name not in stems]
    if missing:
        raise PipelineError("StemDeck job %s is missing rehearsal stem(s) %s (job stems: %s)" % (
            job_id, ", ".join(missing), ", ".join(stems)))
    rehearsal = state.setdefault("rehearsal", {})
    exports = rehearsal.setdefault("exports", {})
    probes = {}
    for stem in REHEARSAL_STEMS:
        rel = "rehearsal/source/%s - %s.flac" % (clean_name(song_title), stem)
        dest = os.path.join(song_dir, rel)
        existing = exports.get(stem) or {}
        reusable = (
            existing.get("job_id") == job_id
            and existing.get("path") == rel
            and os.path.isfile(dest)
            and os.path.getsize(dest) == existing.get("bytes"))
        if reusable:
            try:
                reusable = _sha256_file(dest) == existing.get("sha256")
            except OSError:
                reusable = False
        if reusable:
            info = dict(existing)
            info.update(_probe_flac(dest, ffprobe, label="stem %s" % stem))
            info["path"] = dest
            print("Reusing stem export %s (%d frames, sha256 %s)" % (dest, info["frames"], info["sha256"]))
        else:
            if dry:
                print("dry-run: would export stem %s from %s" % (stem, _mixdown_url(stemdeck, job_id, "flac", [stem])))
                continue
            info = _export_stem_flac(stemdeck, job_id, stem, dest, opener, ffprobe=ffprobe)
            info["job_id"] = job_id
            export_record = {k: info[k] for k in ("file", "job_id", "bytes", "sha256",
                                                "frames", "sample_rate", "channels", "bits", "duration",
                                                "codec", "export_url")}
            export_record["path"] = rel
            exports[stem] = export_record
            info["path"] = dest
            print("Exported stem %s: %s (%d frames, %d Hz, %d channels, sha256 %s)" % (
                stem, dest, info["frames"], info["sample_rate"], info["channels"], info["sha256"]))
        if not dry:
            probes[stem] = info
    if dry and len(probes) != len(REHEARSAL_STEMS):
        return None
    if not dry:
        rate, ch, frames = _validate_stem_probes(probes)
        rehearsal["countin"] = dict(REHEARSAL_COUNTIN)
        return {"probes": probes, "sample_rate": rate, "channels": ch, "frames": frames}
    return None


def _assemble_rehearsal_set(song_dir, song_title, state, job_id, stem_info, plan, section=None,
                            ffmpeg=None, ffprobe=None):
    rehearsal = state.setdefault("rehearsal", {})
    sets = rehearsal.setdefault("sets", {})
    key = _rehearsal_set_key(section)
    section_name = section["name"] if section else None
    file_base = _rehearsal_file_base(song_title, section_name)
    set_dir_rel = "rehearsal/" + ("whole" if not section else "section-" + clean_name(section_name))
    set_dir = os.path.join(song_dir, set_dir_rel)
    source_hashes = {stem: stem_info["probes"][stem]["sha256"] for stem in REHEARSAL_STEMS}
    config = {
        "design": "full-stems-v1",
        "job_id": job_id,
        "source_hashes": source_hashes,
        "sample_rate": plan["sample_rate"],
        "channels": plan["channels"],
        "stem_frames": plan["stem_frames"],
        "click_frames": plan["click_frames"],
        "pre_roll_frames": plan["pre_roll_frames"],
        "click_loop_start_percent": plan["click_loop_start_percent"],
        "click_loop_end_percent": plan["click_loop_end_percent"],
        "stem_loop_start_percent": plan["stem_loop_start_percent"],
        "stem_loop_end_percent": plan["stem_loop_end_percent"],
        "countin": dict(REHEARSAL_COUNTIN),
        "section": plan["section"],
        "bar": plan["bar"],
    }
    existing = sets.get(key)
    if existing and existing.get("config") == config:
        files = existing.get("files") or {}
        ok = set(files) == set(REHEARSAL_STEMS) | {"click"}
        if ok:
            for role, entry in files.items():
                path = os.path.join(song_dir, entry.get("path", ""))
                if not os.path.isfile(path) or os.path.getsize(path) != entry.get("bytes"):
                    ok = False
                    break
                if _sha256_file(path) != entry.get("sha256"):
                    ok = False
                    break
        if ok:
            existing["snapshot_name"] = _rehearsal_snapshot_name(song_title, section_name)
            existing["original_section_name"] = (
                section.get("original_name", section_name) if section else None)
            print("Reusing rehearsal set %s (%d files, %d click frames / %d full stem frames)" % (
                key, len(files), existing.get("click_frames", 0), existing.get("stem_frames", 0)))
            return existing
    os.makedirs(set_dir, exist_ok=True)
    files = {}
    for role in list(REHEARSAL_STEMS) + ["click"]:
        if role == "click":
            filename = "%s - click.flac" % file_base
            out_path = os.path.join(set_dir, filename)
            tmp_path = out_path + ".part.flac"
            rel = set_dir_rel + "/" + filename
            try:
                def writer(stdin, _sr=plan["sample_rate"], _ch=plan["channels"], _lead=plan["leadin_frames"],
                           _total=plan["click_frames"], _guard=plan["guard_frames"],
                           _music=plan["music_frames"], _offsets=plan["click_offsets_frames"]):
                    _write_zeros(stdin, _guard * _ch * 2)
                    stdin.write(_click_leadin_pcm(_sr, _ch, _lead, _offsets))
                    _write_zeros(stdin, _music * _ch * 2)
                _encode_flac(tmp_path, plan["sample_rate"], plan["channels"], "s16le", writer, ffmpeg=ffmpeg)
                info = _probe_flac(tmp_path, ffprobe, label="assembled %s click" % key)
                if info["frames"] != plan["click_frames"]:
                    raise PipelineError("assembled %s click has %d frames, expected %d" % (
                        key, info["frames"], plan["click_frames"]))
                if info["sample_rate"] != plan["sample_rate"] or info["channels"] != plan["channels"]:
                    raise PipelineError("assembled %s click has %d Hz/%d channels, expected %d Hz/%d" % (
                        key, info["sample_rate"], info["channels"], plan["sample_rate"], plan["channels"]))
                os.replace(tmp_path, out_path)
            finally:
                if os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass
            files[role] = {
                "path": rel,
                "file": filename,
                "bytes": os.path.getsize(out_path),
                "sha256": _sha256_file(out_path),
                "frames": info["frames"],
                "sample_rate": info["sample_rate"],
                "channels": info["channels"],
                "bits": info["bits"],
                "codec": info["codec"],
            }
        else:
            # The three stems share the exported full-length FLAC files; no
            # per-section copy is written or uploaded.
            probe = stem_info["probes"][role]
            source_path = probe["path"]
            if probe["frames"] != plan["stem_frames"]:
                raise PipelineError("full stem %s has %d frames, expected %d" % (
                    role, probe["frames"], plan["stem_frames"]))
            rel = os.path.relpath(source_path, song_dir).replace(os.sep, "/")
            files[role] = {
                "path": rel,
                "file": _rehearsal_shared_stem_file(song_title, role),
                "bytes": probe.get("bytes") or os.path.getsize(source_path),
                "sha256": probe["sha256"],
                "frames": probe["frames"],
                "sample_rate": probe["sample_rate"],
                "channels": probe["channels"],
                "bits": probe.get("bits"),
                "codec": probe.get("codec"),
            }
    snapshot_name = _rehearsal_snapshot_name(song_title, section_name)
    entry = {
        "key": key,
        "kind": "section" if section else "whole",
        "song": song_title,
        "snapshot_name": snapshot_name,
        "original_section_name": section.get("original_name", section_name) if section else None,
        "section": plan["section"],
        "countin": dict(REHEARSAL_COUNTIN),
        "config": config,
        "bar": plan["bar"],
        "guard_frames": plan["guard_frames"],
        "leadin_frames": plan["leadin_frames"],
        "pre_roll_frames": plan["pre_roll_frames"],
        "pre_roll_seconds": plan["pre_roll_seconds"],
        "click_offsets_frames": plan["click_offsets_frames"],
        "music_start_frame": plan["music_start_frame"],
        "music_end_frame": plan["music_end_frame"],
        "music_frames": plan["music_frames"],
        "stem_frames": plan["stem_frames"],
        "click_frames": plan["click_frames"],
        "click_loop_start_percent": plan["click_loop_start_percent"],
        "click_loop_end_percent": plan["click_loop_end_percent"],
        "stem_loop_start_percent": plan["stem_loop_start_percent"],
        "stem_loop_end_percent": plan["stem_loop_end_percent"],
        "sample_rate": plan["sample_rate"],
        "channels": plan["channels"],
        "files": files,
        "updated_utc": _utc_now(),
    }
    sets[key] = entry
    print("Assembled %s set: %s click file and shared full stems (click %d frames, stems %d frames, "
          "pre-roll %.6f s, click loop %.9f-%.1f%%, stem loop %.9f-%.9f%%)" % (
              key, set_dir, plan["click_frames"], plan["stem_frames"], plan["pre_roll_seconds"],
              plan["click_loop_start_percent"], plan["click_loop_end_percent"],
              plan["stem_loop_start_percent"], plan["stem_loop_end_percent"]))
    return entry

def _stem_cycler_missing(info):
    """Return what the installed Stem Cycler lacks for the one-switch board."""
    if not isinstance(info, dict) or not info.get("valid") or not info.get("binary"):
        return ["valid binary"]
    missing = []
    ports = info.get("ports") or {}
    control = ports.get("control") or {}
    cv = ports.get("cv") or {}
    inputs = {p.get("symbol") for p in (control.get("input") or []) if isinstance(p, dict)}
    outputs = {p.get("symbol") for p in (control.get("output") or []) if isinstance(p, dict)}
    outputs.update(p.get("symbol") for p in (cv.get("output") or []) if isinstance(p, dict))
    if "state" not in outputs:
        missing.append("port state")
    for symbol in ("stem_run", "stem_seek", "click_loop_cv"):
        if symbol not in outputs:
            missing.append("port %s" % symbol)
    for symbol in ("flip_bass", "flip_drums", "flip_vocals", "pre_roll", "snapshot", "click_loop"):
        if symbol not in inputs:
            missing.append("port %s" % symbol)
    version = str(info.get("version") or "").strip()
    if version not in ("1.4", "1.4.0"):
        missing.append("version 1.4.0 (got %r)" % version)
    gui = info.get("gui") or {}
    for key in ("resourcesDirectory", "iconTemplate", "settingsTemplate", "javascript", "stylesheet"):
        if not str(gui.get(key) or "").strip():
            missing.append("gui %s" % key)
    if "state" not in (gui.get("monitoredOutputs") or []):
        missing.append("gui monitoredOutputs state")
    return missing


def _announcer_missing(info):
    """Return what the installed Stem Announcer lacks for the Band Backing board."""
    if not isinstance(info, dict) or not info.get("valid") or not info.get("binary"):
        return ["valid binary"]
    missing = []
    ports = info.get("ports") or {}
    control = ports.get("control") or {}
    audio = ports.get("audio") or {}
    inputs = {p.get("symbol") for p in (control.get("input") or []) if isinstance(p, dict)}
    outputs = {p.get("symbol") for p in (audio.get("output") or []) if isinstance(p, dict)}
    for symbol in ANNOUNCER_INPUTS + ("volume",):
        if symbol not in inputs:
            missing.append("port %s" % symbol)
    for symbol in ANNOUNCER_AUDIO_OUTPUTS:
        if symbol not in outputs:
            missing.append("audio output %s" % symbol)
    version = str(info.get("version") or "").strip()
    if version not in ("1.0", "1.0.0"):
        missing.append("version 1.0.0 (got %r)" % version)
    return missing


def _announcer_archive_entries():
    return ["stem-announcer.lv2/manifest.ttl", "stem-announcer.lv2/stem-announcer.ttl",
            "stem-announcer.lv2/stem-announcer.so"] + [
                "stem-announcer.lv2/clips/state%d.wav" % index for index in range(8)]


def _validate_announcer_archive(archive):
    try:
        with tarfile.open(archive, "r:gz") as tf:
            names = set(tf.getnames())
    except (OSError, tarfile.TarError) as e:
        raise PipelineError("Stem Announcer bundle archive is unreadable: %s" % e)
    missing = [entry for entry in _announcer_archive_entries() if entry not in names]
    if missing:
        raise PipelineError("Stem Announcer bundle archive lacks %s" % ", ".join(missing))


def _ensure_stem_cycler_installed(base, opener, repo_dir, bundle_path=None):
    return _ensure_lv2_plugin_installed(
        base, opener, repo_dir, uri=STEM_CYCLER_URI, missing_fn=_stem_cycler_missing,
        label="Stem Cycler", folder="stem-cycler.lv2",
        archive_name="stem-cycler.lv2.tar.gz", build_script="build-aarch64.sh",
        bundle_path=bundle_path)


def _ensure_announcer_installed(base, opener, repo_dir, bundle_path=None):
    return _ensure_lv2_plugin_installed(
        base, opener, repo_dir, uri=ANNOUNCER_URI, missing_fn=_announcer_missing,
        label="Stem Announcer", folder="stem-announcer.lv2",
        archive_name="stem-announcer.lv2.tar.gz", build_script="build-aarch64.sh",
        bundle_path=bundle_path, validate_archive=_validate_announcer_archive)


def _ensure_lv2_plugin_installed(base, opener, repo_dir, uri, missing_fn, label,
                                  folder, archive_name, build_script, bundle_path=None,
                                  validate_archive=None):
    url = base + "/effect/get?uri=" + urllib.parse.quote(uri, safe="")
    status, _, body = _request(opener, "GET", url, timeout=30)
    installed = {}
    if status == 200:
        try:
            installed = json.loads(body.decode("utf-8"))
        except ValueError:
            installed = {}
    missing = missing_fn(installed)
    if not missing:
        return {"installed": False, "binary": installed.get("binary"),
                "version": installed.get("version"), "gui": installed.get("gui"),
                "checked": True}
    if installed.get("valid") and installed.get("binary"):
        print("%s %s needs %s; installing the new bundle" % (
            label, installed.get("version"), ", ".join(missing)))
    if bundle_path:
        if not os.path.isfile(bundle_path):
            raise PipelineError("%s bundle not found: %s" % (label, bundle_path))
        candidates = [bundle_path]
    else:
        candidates = [
            os.path.join(repo_dir, folder, "build", archive_name),
            os.path.join(os.path.dirname(repo_dir), "backups", archive_name),
            os.path.join(DEFAULT_BACKUPS_DIR, archive_name),
        ]
    archive = next((path for path in candidates if path and os.path.isfile(path)), None)
    built_now = False
    if archive is None:
        archive = os.path.join(repo_dir, folder, "build", archive_name)
        script = os.path.join(repo_dir, folder, build_script)
        if not os.path.isfile(script):
            raise PipelineError("%s lacks the new bundle, no bundle archive was found, and build recipe not found: %s" % (
                label, script))
        env = os.environ.copy()
        # Name the engine that actually answers: build-aarch64.sh prefers podman
        # whenever it is installed, even if podman cannot reach a runtime.
        engine = None
        for candidate in (shutil.which("podman"), shutil.which("docker")):
            if not candidate:
                continue
            try:
                probe = subprocess.run([candidate, "images"], capture_output=True, timeout=60)
            except (OSError, subprocess.SubprocessError):
                continue
            if probe.returncode == 0:
                engine = candidate
                break
        if engine:
            env.setdefault("ENGINE", os.path.basename(engine))
            probe = subprocess.run([engine, "image", "exists", "localhost/carla-cross:bookworm"],
                                   capture_output=True, timeout=60)
            if probe.returncode == 0:
                env.setdefault("IMAGE", "localhost/carla-cross:bookworm")
        print("Building %s aarch64 bundle with %s" % (label, script))
        # Run the recipe by name: Git Bash mangles a Windows script path passed
        # to bash as C:\... into one unreadable argument.
        proc = subprocess.run(["bash", build_script], cwd=os.path.join(repo_dir, folder), env=env,
                              capture_output=True, text=True, timeout=900)
        if proc.returncode != 0:
            raise PipelineError("%s build failed: %s" % (label, (proc.stderr or proc.stdout)[-500:]))
        built_now = True
    if not os.path.isfile(archive):
        raise PipelineError("%s bundle archive not found: %s" % (label, archive))
    if validate_archive is not None:
        validate_archive(archive)
    with open(archive, "rb") as fh:
        data = fh.read()
    status, _, body = _request(
        opener, "POST", base + "/effect/install/", data=data,
        headers={"Content-Type": "application/gzip"}, timeout=300)
    text = body.decode("utf-8", "replace")
    try:
        reply = json.loads(text)
    except ValueError:
        reply = {}
    inner = reply.get("result") if isinstance(reply.get("result"), dict) else reply
    if status != 200 or not reply.get("ok") or not inner.get("ok") or uri not in (inner.get("installed") or []):
        raise PipelineError("%s install failed: HTTP %s %s" % (label, status, text[:300]))
    info = None
    last = None
    for attempt in range(8):
        time.sleep(0.8 + 0.4 * attempt)
        status, _, body = _request(opener, "GET", url, timeout=30)
        if status != 200:
            last = "HTTP %s" % status
            continue
        try:
            info = json.loads(body.decode("utf-8"))
        except ValueError:
            last = body[:200].decode("utf-8", "replace")
            continue
        missing_after = missing_fn(info)
        if not missing_after:
            break
        last = ", ".join(missing_after)
    if not info:
        raise PipelineError("%s has no effect/get reply after install: %s" % (label, last or "no reply"))
    missing_after = missing_fn(info)
    if missing_after:
        raise PipelineError("%s is still missing %s after install" % (label, ", ".join(missing_after)))
    return {"installed": True, "built": built_now, "archive": archive,
            "archive_sha256": hashlib.sha256(data).hexdigest(),
            "binary": info.get("binary"), "version": info.get("version"),
            "gui": info.get("gui"), "reply": reply}


def _add_effect(base, opener, instance, uri, x, y):
    query = urllib.parse.urlencode({"x": x, "y": y, "uri": uri})
    url = base + "/effect/add/" + instance + "?" + query
    status, _, body = _request(opener, "GET", url, timeout=60)
    text = body.decode("utf-8", "replace")
    if status != 200 or not text.strip() or text.strip() in ("false", "null"):
        raise PipelineError("could not add %s (%s): HTTP %s %s" % (instance, uri, status, text[:300]))
    return text


def _connect_effect(base, opener, source, target):
    url = base + "/effect/connect/" + source + "," + target
    status, _, body = _request(opener, "GET", url, timeout=30)
    text = body.decode("utf-8", "replace").strip()
    if status != 200 or text.lower() not in ("true", "1"):
        raise PipelineError("could not connect %s -> %s: HTTP %s %s" % (source, target, status, text[:200]))


def _rehearsal_cv_maps(mode="enabled"):
    maps = []
    for source_sym, label, instance, port, minimum, maximum, value in REHEARSAL_CV_MAPS:
        # Only the players' Enabled port falls back to bypass; the announcer's
        # own run input stays on run in both modes. The click player follows
        # run and the three stems follow stem_run.
        target_port = ":bypass" if mode == "bypass" and port == "enabled" else port
        maps.append((source_sym, label, instance, target_port, minimum, maximum, value))
    return tuple(maps)


def _rehearsal_cv_payload(source_sym, label, minimum, maximum, value, uri=None):
    return {
        "uri": uri or ("/cv/graph/cycler/" + source_sym), "label": label,
        "minimum": minimum, "maximum": maximum, "value": value, "steps": 0,
        "tempo": False, "dividers": None, "page": None, "subpage": None,
        "coloured": False, "momentary": None, "operationalMode": "=",
    }


def _post_rehearsal_cv_map(base, opener, source_sym, label, instance, port, minimum, maximum, value):
    payload = _rehearsal_cv_payload(source_sym, label, minimum, maximum, value)
    status, _, body = _request(
        opener, "POST", base + "/effect/parameter/address/" + instance + "/" + port,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}, timeout=30)
    text = body.decode("utf-8", "replace").strip()
    return status == 200 and text.lower() in ("true", "1"), "HTTP %s %s" % (status, text[:200])


def _unaddress_rehearsal_cv(base, opener, source_sym, label, instance, port, minimum, maximum, value):
    payload = _rehearsal_cv_payload(source_sym, label, minimum, maximum, value, uri="null")
    status, _, body = _request(
        opener, "POST", base + "/effect/parameter/address/" + instance + "/" + port,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}, timeout=30)
    text = body.decode("utf-8", "replace").strip()
    if status != 200 or text.lower() not in ("true", "1"):
        raise PipelineError("could not clear %s from %s/%s: HTTP %s %s" % (
            "/cv/graph/cycler/" + source_sym, instance, port, status, text[:200]))


def _setup_rehearsal_cv(base, opener):
    registered = set()
    for source_sym, label, _instance, _port, _minimum, _maximum, _value in REHEARSAL_CV_MAPS:
        uri = "/cv/graph/cycler/" + source_sym
        if uri not in registered:
            data = urllib.parse.urlencode({"uri": uri, "name": label}).encode("utf-8")
            status, _, body = _request(
                opener, "POST", base + "/pedalboard/cv_addressing_plugin_port/add", data=data,
                headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=30)
            try:
                reply = json.loads(body.decode("utf-8", "replace"))
            except ValueError:
                reply = {}
            if status != 200 or not reply.get("ok"):
                raise PipelineError("could not register CV port %s: HTTP %s %s" % (
                    uri, status, body[:200].decode("utf-8", "replace")))
            registered.add(uri)
    for source_sym, label, instance, port, minimum, maximum, value in _rehearsal_cv_maps("enabled"):
        if port == "enabled":
            continue
        ok, detail = _post_rehearsal_cv_map(base, opener, source_sym, label, instance, port,
                                            minimum, maximum, value)
        if not ok:
            raise PipelineError("could not map /cv/graph/cycler/%s to %s/%s: %s" % (
                source_sym, instance, port, detail))
    enabled_runs = [m for m in _rehearsal_cv_maps("enabled") if m[3] == "enabled"]
    mapped_runs = []
    refused = None
    for mapping in enabled_runs:
        source_sym, label, instance, port, minimum, maximum, value = mapping
        ok, detail = _post_rehearsal_cv_map(base, opener, source_sym, label, instance, port,
                                            minimum, maximum, value)
        if not ok:
            refused = (instance, detail)
            break
        mapped_runs.append(mapping)
    if refused is None:
        return "enabled"
    print("MOD-UI refused run CV to Enabled at %s (%s); using the :bypass fallback" % (
        refused[0], refused[1]))
    for source_sym, label, instance, port, minimum, maximum, value in mapped_runs:
        _unaddress_rehearsal_cv(base, opener, source_sym, label, instance, port,
                                minimum, maximum, value)
    for source_sym, label, instance, port, minimum, maximum, value in _rehearsal_cv_maps("bypass"):
        if port != ":bypass":
            continue
        ok, detail = _post_rehearsal_cv_map(base, opener, source_sym, label, instance, port,
                                            minimum, maximum, value)
        if not ok:
            raise PipelineError("could not map /cv/graph/cycler/%s to %s/%s: %s" % (
                source_sym, instance, port, detail))
    return "bypass"


def _parse_rehearsal_state(messages, players=REHEARSAL_PLAYERS, cycler=STEM_CYCLER_INSTANCE,
                           announcer=ANNOUNCER_INSTANCE):
    state = {"players": {}, "cycler": {"uri": None, "outputs": {}, "ports": {}, "parameters": {}},
             "announcer": {"uri": None, "outputs": {}, "ports": {}, "parameters": {}}}
    for name, _instance in players:
        state["players"][name] = {"uri": None, "outputs": {}, "ports": {}, "parameters": {}}
    player_by_instance = {instance: name for name, instance in players}
    for msg in messages:
        if msg.startswith("add "):
            parts = msg.split(" ")
            if len(parts) >= 3:
                if parts[1] in player_by_instance:
                    player = state["players"][player_by_instance[parts[1]]]
                    player["uri"] = parts[2]
                    # MOD-UI's initial websocket report carries a plugin's
                    # bypass state only in this add flag, not in a port message.
                    if len(parts) >= 6:
                        try:
                            player["ports"][":bypass"] = float(parts[5])
                        except ValueError:
                            pass
                elif parts[1] == cycler:
                    state["cycler"]["uri"] = parts[2]
                elif parts[1] == announcer:
                    state["announcer"]["uri"] = parts[2]
            continue
        out = _parse_output_message(msg)
        if out and out[0] in player_by_instance:
            state["players"][player_by_instance[out[0]]]["outputs"][out[1]] = out[2]
            continue
        if out and out[0] == cycler:
            state["cycler"]["outputs"][out[1]] = out[2]
            continue
        if out and out[0] == announcer:
            state["announcer"]["outputs"][out[1]] = out[2]
            continue
        patch = _parse_patch_message(msg)
        if patch:
            if patch["instance"] in player_by_instance:
                state["players"][player_by_instance[patch["instance"]]]["parameters"][patch["uri"]] = (
                    patch["writable"], patch["value"])
            elif patch["instance"] == cycler:
                state["cycler"]["parameters"][patch["uri"]] = (patch["writable"], patch["value"])
            elif patch["instance"] == announcer:
                state["announcer"]["parameters"][patch["uri"]] = (patch["writable"], patch["value"])
            continue
        if msg.startswith("param_set "):
            parts = msg.split(" ", 3)
            if len(parts) == 4:
                try:
                    val = float(parts[3])
                except ValueError:
                    continue
                if parts[1] in player_by_instance:
                    state["players"][player_by_instance[parts[1]]]["ports"][parts[2]] = val
                elif parts[1] == cycler:
                    state["cycler"]["ports"][parts[2]] = val
                elif parts[1] == announcer:
                    state["announcer"]["ports"][parts[2]] = val
    return state


def _read_rehearsal_live(base, settle=0.6):
    return _parse_rehearsal_state(_read_ui_state(base, settle=settle))


def _park_cycler_for_snapshot(base, sender, observer, tag=None):
    """Park the cycler at 000 before configuring a rehearsal snapshot.

    Loading an existing snapshot or running MIDI learn can leave the cycler
    playing (click Seek CV 0), and a new snapshot has no stored state to reset
    it. Bouncing Tag parks it so every player's Seek settles at 100 before save.
    """
    if tag is None:
        live = _read_rehearsal_live(base, settle=0.3)
        tag = ((live.get("cycler") or {}).get("ports") or {}).get("tag")
    if tag is None:
        return
    _reset_cycler_state(sender, observer, float(round(tag)))
    time.sleep(0.25)


def _allocate_cycler_tag(state, exclude):
    rehearsal = state.setdefault("rehearsal", {})
    tags = rehearsal.setdefault("snapshot_tags", {})
    used = set(exclude)
    used.update(tags.values())
    for candidate in range(1, 128):
        if candidate not in used:
            return candidate
    raise PipelineError("all 127 cycler tags are in use; remove an old Band Backing snapshot first")


def _apply_rehearsal_player_settings(sender, observer, instance, loop_start_percent,
                                     loop_end_percent, cv_mode):
    # Loading a file into Audio File Plus resets the transport and loop values
    # asynchronously when decoding finishes, so the final parked values are
    # written again after the file length settles.
    for sym, value in (("host_sync", 0), ("loop_mode", 1), ("keep_loop_on_track", 0),
                       ("quad_channels", 0), ("volume", 100),
                       ("seek", 100), ("loop_start", loop_start_percent),
                       ("loop_end", loop_end_percent)):
        _modui_param_set(sender, observer, instance + "/" + sym, value)
    _modui_param_set(sender, observer, instance + "/:bypass", 1 if cv_mode == "bypass" else 0)


def _configure_rehearsal_player(sender, observer, role, instance, targets, loop_start_percent,
                                  loop_end_percent, cv_mode):
    # The plugin processes during the load (bypass off, volume 0) so the path
    # and loop settings take effect before bypass is applied for bypass CV
    # mode. Enabled is MOD-UI's designated bypass port, so it is driven only
    # through :bypass here and by the run CV map; param_set on enabled is
    # rejected by MOD-UI while its websocket still echoes the requested value.
    target = targets[role]
    _modui_param_set(sender, observer, instance + "/:bypass", 0)
    for sym, value in (("host_sync", 0), ("loop_mode", 1), ("keep_loop_on_track", 0),
                       ("quad_channels", 0), ("volume", 0),
                       ("seek", 100), ("loop_start", loop_start_percent),
                       ("loop_end", loop_end_percent)):
        _modui_param_set(sender, observer, instance + "/" + sym, value)
    _modui_patch_set(sender, observer, instance, AUDIOFILE_PATH_PARAM, target)
    _apply_rehearsal_player_settings(sender, observer, instance, loop_start_percent,
                                     loop_end_percent, cv_mode)


def _wait_rehearsal_files_loaded(base, entry, timeout=30.0):
    rate = float(entry.get("sample_rate") or 44100.0)
    expected = {}
    for name, _instance in REHEARSAL_PLAYERS:
        frames = _rehearsal_role_frames(entry, name)
        expected[name] = (frames, (frames / rate if frames else 0.0))
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            live = _read_rehearsal_live(base, settle=0.25)
        except PipelineError:
            time.sleep(0.25)
            continue
        lengths = {}
        ready = True
        for name, _instance in REHEARSAL_PLAYERS:
            frames, seconds = expected[name]
            value = ((live.get("players") or {}).get(name, {}).get("outputs") or {}).get("length")
            lengths[name] = value
            if value is None or float(value) <= 0:
                ready = False
                break
            got = float(value)
            if not ((seconds > 0 and abs(got - seconds) <= max(0.05, seconds * 0.002)) or
                    (frames > 0 and abs(got - frames) <= max(2.0, frames * 0.002))):
                ready = False
                break
        if ready:
            return lengths
        last = lengths
        time.sleep(0.25)
    raise PipelineError("player files did not finish loading for %r within %.0fs: %r (expected %r)" % (
        entry.get("snapshot_name"), timeout, last,
        {name: round(expected[name][1], 3) for name in expected}))

def _wait_rehearsal_player_lengths(base, targets=None, timeout=30.0, stable_seconds=0.8):
    deadline = time.time() + timeout
    last = None
    previous = None
    stable_since = None
    while time.time() < deadline:
        try:
            live = _read_rehearsal_live(base, settle=0.25)
        except PipelineError as exc:
            last = str(exc)
            time.sleep(0.25)
            continue
        lengths = {}
        ready = True
        for name in ("drums", "bass", "vocals", "click"):
            player = (live.get("players") or {}).get(name) or {}
            value = (player.get("outputs") or {}).get("length")
            lengths[name] = value
            if value is None or float(value) <= 0:
                ready = False
                break
            raw = (player.get("parameters") or {}).get(AUDIOFILE_PATH_PARAM)
            path = raw[-1] if isinstance(raw, (list, tuple)) and raw else raw
            if targets and targets.get(name) and path != targets[name]:
                ready = False
                break
        last = lengths
        if ready:
            if previous and all(abs(float(lengths[name]) - previous[name]) <= max(
                    0.05, previous[name] * 0.002) for name in lengths):
                if stable_since is None:
                    stable_since = time.time()
                elif time.time() - stable_since >= stable_seconds:
                    return {name: float(value) for name, value in lengths.items()}
            else:
                stable_since = None
            previous = {name: float(value) for name, value in lengths.items()}
        else:
            stable_since = None
            previous = None
        time.sleep(0.25)
    raise PipelineError("snapshot 0 player files did not finish loading within %.0fs: %r" % (timeout, last))


def _settle_rehearsal_player_settings(base, sender, observer, entry, cv_mode,
                                      stable_seconds=1.2, timeout=30.0, expected_seconds=None):
    rate = float(entry.get("sample_rate") or 44100.0)
    expected = {}
    for name, _instance in REHEARSAL_PLAYERS:
        frames = _rehearsal_role_frames(entry, name)
        if isinstance(expected_seconds, dict) and expected_seconds.get(name) is not None:
            seconds = float(expected_seconds[name])
        elif expected_seconds is not None and not isinstance(expected_seconds, dict):
            seconds = float(expected_seconds)
        else:
            seconds = frames / rate if frames else 0.0
        loop_start, loop_end = _rehearsal_role_loop(entry, name)
        expected[name] = {"frames": frames, "seconds": seconds,
                          "loop_start": loop_start, "loop_end": loop_end}
    deadline = time.time() + timeout
    stable_since = None
    last = None
    while time.time() < deadline:
        try:
            live = _read_rehearsal_live(base, settle=0.25)
        except PipelineError as exc:
            last = str(exc)
            time.sleep(0.25)
            continue
        lengths_ok = True
        params_ok = True
        last = {}
        for name, _instance in REHEARSAL_PLAYERS:
            want = expected[name]
            player = (live.get("players") or {}).get(name) or {}
            outputs = player.get("outputs") or {}
            ports = player.get("ports") or {}
            value = outputs.get("length")
            last[name] = {"length": value, "loop_start": ports.get("loop_start"),
                          "loop_end": ports.get("loop_end"), "volume": ports.get("volume"),
                          "seek": ports.get("seek")}
            if value is None or float(value) <= 0:
                lengths_ok = False
            else:
                got = float(value)
                if not ((want["seconds"] > 0 and abs(got - want["seconds"]) <= max(
                            0.05, want["seconds"] * 0.002)) or
                        (want["frames"] > 0 and abs(got - want["frames"]) <= max(
                            2.0, want["frames"] * 0.002))):
                    lengths_ok = False
            try:
                if abs(float(ports.get("loop_start")) - want["loop_start"]) > 0.0005:
                    params_ok = False
                if abs(float(ports.get("loop_end")) - want["loop_end"]) > 0.0005:
                    params_ok = False
                if abs(float(ports.get("volume")) - 100.0) > 0.6:
                    params_ok = False
                # Audio File Plus resets Seek to 0 when a newly loaded file
                # finishes decoding; a snapshot saved after that reset would
                # open at the start instead of the loop entry point.
                if ports.get("seek") is None or abs(float(ports.get("seek")) - 100.0) > 0.6:
                    params_ok = False
            except (TypeError, ValueError):
                params_ok = False
        if lengths_ok and params_ok:
            if stable_since is None:
                stable_since = time.time()
            elif time.time() - stable_since >= stable_seconds:
                return live
        else:
            stable_since = None
            if lengths_ok:
                for role, instance in REHEARSAL_PLAYERS:
                    loop_start, loop_end = _rehearsal_role_loop(entry, role)
                    _apply_rehearsal_player_settings(
                        sender, observer, instance, loop_start, loop_end, cv_mode)
        time.sleep(0.25)
    raise PipelineError("player settings did not settle for %r within %.0fs: %r" % (
        entry.get("snapshot_name"), timeout, last))

def _verify_rehearsal_bundle(base, bundle, expected_sets, nam_target, base_nam_levels, opener, cv_mode="enabled", timeout=900):
    url = base + "/pedalboard/pack_bundle/?bundlepath=" + urllib.parse.quote(bundle, safe="/")
    last_error = None
    data = None
    for attempt in range(2):
        status, _, body = _request(opener, "GET", url, timeout=timeout)
        if status == 200:
            data = body
            break
        last_error = "pack_bundle failed: HTTP %s: %s" % (status, body[:200].decode("utf-8", "replace"))
        time.sleep(1.0)
    if data is None:
        raise PipelineError(last_error or "pack_bundle failed")
    tf = tarfile.open(fileobj=io.BytesIO(data), mode="r:gz")
    names = tf.getnames()
    snap_name = next((n for n in names if n.endswith("/snapshots.json") or n == "snapshots.json"), None)
    addr_name = next((n for n in names if n.endswith("/addressings.json") or n == "addressings.json"), None)
    if not snap_name:
        raise PipelineError("saved Band Backing bundle has no snapshots.json")
    snapshots_doc = json.loads(tf.extractfile(snap_name).read().decode("utf-8"))
    addr = json.loads(tf.extractfile(addr_name).read().decode("utf-8")) if addr_name else {}
    ttl_name = None
    ttl = None
    for name in names:
        if not name.endswith(".ttl") or name.endswith("/manifest.ttl") or name.endswith("/effect.ttl") or name.endswith("manifest.ttl") or name.endswith("effect.ttl"):
            continue
        text = tf.extractfile(name).read().decode("utf-8", "replace")
        if 'doap:name "' + BAND_BOARD_TITLE + '"' in text:
            ttl_name, ttl = name, text
            break
    if ttl is None:
        raise PipelineError("saved Band Backing bundle has no main TTL naming %r" % BAND_BOARD_TITLE)
    problems = []
    snaps = snapshots_doc.get("snapshots") or []
    for snap in snaps:
        if "stem backing" in str(snap.get("name") or "").lower():
            problems.append("snapshot name uses forbidden stem backing wording: %r" % snap.get("name"))
    forbidden = ["stem backing"]
    if "stem backing" in ttl.lower():
        problems.append("board TTL uses forbidden stem backing wording")
    if any(s.get("name") == "Default" for s in snaps):
        problems.append("bundle still has an empty Default snapshot")
    names_in_order = [s.get("name") for s in snaps]
    expected_titles = [entry["snapshot_name"] for entry in expected_sets]
    current_index = snapshots_doc.get("current")
    if current_index is not None and int(current_index) != 0:
        problems.append("saved current snapshot is %s, expected 0" % current_index)
    if expected_titles and (not snaps or (
            set(names_in_order) == set(expected_titles)
            and snaps[0].get("name") != expected_titles[0])):
        problems.append("snapshot 0 is %r, expected whole song %r" % (
            snaps[0].get("name") if snaps else None, expected_titles[0]))
    present_expected = [name for name in names_in_order if name in set(expected_titles)]
    if present_expected != expected_titles:
        problems.append("snapshot names are %r, expected order %r" % (
            present_expected, expected_titles))
    songs = {entry.get("song") for entry in expected_sets if entry.get("song")}
    for song in songs:
        current_label = clean_name(song_label(song))
        legacy_labels = _legacy_song_labels(song) - {current_label}
        for label in sorted(legacy_labels):
            old_whole = REHEARSAL_SNAPSHOT_PREFIX + label
            old_suffix = " - " + old_whole
            for name in names_in_order:
                if name and (name == old_whole or name.startswith(old_whole + " - ")
                             or name.endswith(old_suffix)):
                    problems.append("bundle still has old-format snapshot %r" % name)
    tags_expected = {int(entry["tag"]) for entry in expected_sets if entry.get("tag") is not None}
    if len(tags_expected) > 1:
        problems.append("expected one per-song tag shared by all snapshots, got %r" % sorted(tags_expected))

    def player_param(data, inst, uri):
        entry = ((data.get(inst) or {}).get("parameters") or {}).get(uri)
        if isinstance(entry, list) and entry:
            return entry[0]
        return entry

    for entry in expected_sets:
        title = entry["snapshot_name"]
        if "rehearsal" not in title.lower() or "stem backing" in title.lower():
            problems.append("snapshot name %r does not use rehearsing wording" % title)
        if entry.get("song"):
            section_name = (entry.get("section") or {}).get("name") if entry.get("kind") == "section" else None
            expected_title = _rehearsal_snapshot_name(entry["song"], section_name)
            if title != expected_title:
                problems.append("snapshot name %r is not section-first %r" % (title, expected_title))
        matches = [s for s in snaps if s.get("name") == title]
        if len(matches) != 1:
            problems.append("snapshots.json has %d entries named %r (expected 1)" % (len(matches), title))
            continue
        data = matches[0].get("data") or {}
        for needed in ("nam", "drums", "bass", "vocals", "click", "cycler", "announcer"):
            if needed not in data:
                problems.append("snapshot %r lacks plugin data %s" % (title, needed))
        if "nam" in data:
            got_nam = player_param(data, "nam", NAM_MODEL_PARAM)
            if got_nam != nam_target:
                problems.append("snapshot %r NAM model is %r, expected %r" % (title, got_nam, nam_target))
            nam_ports = data["nam"].get("ports") or {}
            for sym in ("input_level", "output_level"):
                got = nam_ports.get(sym)
                want = base_nam_levels.get(sym, 0.0)
                if got is None or abs(float(got) - float(want)) > 0.0005:
                    problems.append("snapshot %r NAM %s is %r, expected %r" % (title, sym, got, want))
        loop_values = {}
        for name, _instance in REHEARSAL_PLAYERS:
            pdata = data.get(name)
            if not isinstance(pdata, dict):
                continue
            target = entry["targets"][name]
            got_path = player_param(data, name, AUDIOFILE_PATH_PARAM)
            if got_path != target:
                problems.append("snapshot %r %s path is %r, expected %r" % (title, name, got_path, target))
            ports = pdata.get("ports") or {}
            # Enabled is MOD-UI's designated bypass port: snapshot load skips
            # its stored value and derives it from bypassed, and in enabled CV
            # mode the run CV map drives it at runtime. Only bypassed is fixed
            # in the stored snapshot (False for enabled CV, True for fallback).
            loop_start, loop_end = _rehearsal_role_loop(entry, name)
            for sym, want in (("host_sync", 0.0), ("loop_mode", 1.0), ("keep_loop_on_track", 0.0),
                              ("loop_start", loop_start),
                              ("loop_end", loop_end),
                              ("seek", 100.0), ("volume", 100.0)):
                got = ports.get(sym)
                if got is None or abs(float(got) - float(want)) > 0.0005:
                    problems.append("snapshot %r %s %s is %r, expected %r" % (title, name, sym, got, want))
            loop_values[name] = (ports.get("loop_start"), ports.get("loop_end"))
            expected_bypass = cv_mode == "bypass"
            if pdata.get("bypassed") is not expected_bypass:
                problems.append("snapshot %r %s bypassed is %r, expected %r for %s CV mode" % (
                    title, name, pdata.get("bypassed"), expected_bypass, cv_mode))
        # The click file owns its own pre-roll loop point while the three
        # stems share one loop point in the full-length export.
        cdata = data.get("cycler") or {}
        cports = cdata.get("ports") or {}
        want_pre_roll = _rehearsal_entry_pre_roll(entry)
        got_pre_roll = cports.get("pre_roll")
        if got_pre_roll is None or abs(float(got_pre_roll) - want_pre_roll) > 0.0005:
            problems.append("snapshot %r cycler pre_roll is %r, expected %r" % (
                title, got_pre_roll, want_pre_roll))
        want_click_loop = _rehearsal_role_loop(entry, "click")[0]
        got_click_loop = cports.get("click_loop")
        if got_click_loop is None or abs(float(got_click_loop) - want_click_loop) > 0.0005:
            problems.append("snapshot %r cycler click_loop is %r, expected %r" % (
                title, got_click_loop, want_click_loop))
        want_snapshot = int(entry.get("snapshot_token") or 0)
        got_snapshot = cports.get("snapshot")
        if got_snapshot is None or int(round(float(got_snapshot))) != want_snapshot:
            problems.append("snapshot %r cycler snapshot is %r, expected %r" % (
                title, got_snapshot, want_snapshot))
        if "tag" not in cports or int(round(float(cports["tag"]))) != int(entry["tag"]):
            problems.append("snapshot %r cycler tag is %r, expected %r" % (title, cports.get("tag"), entry["tag"]))
        if "next" not in cports or abs(float(cports["next"]) - 0.5) > 0.0005:
            problems.append("snapshot %r cycler next is %r, expected 0.5" % (title, cports.get("next")))
        for flip in STEM_CYCLER_FLIPS:
            got = cports.get(flip)
            if got is None or abs(float(got) - STEM_CYCLER_FLIP_NEUTRAL) > 0.0005:
                problems.append("snapshot %r cycler %s is %r, expected %s" % (
                    title, flip, got, STEM_CYCLER_FLIP_NEUTRAL))
        adata = data.get("announcer")
        if isinstance(adata, dict):
            aports = adata.get("ports") or {}
            got_volume = aports.get("volume")
            if got_volume is None or abs(float(got_volume) - ANNOUNCER_VOLUME) > 0.0005:
                problems.append("snapshot %r announcer volume is %r, expected %s" % (
                    title, got_volume, ANNOUNCER_VOLUME))
            if adata.get("bypassed") is not False:
                problems.append("snapshot %r announcer bypassed is %r, expected False" % (
                    title, adata.get("bypassed")))

    expected_cv = {}
    for source_sym, label, instance, port, minimum, maximum, _value in _rehearsal_cv_maps(cv_mode):
        expected_cv.setdefault("/cv/graph/cycler/" + source_sym, []).append({
            "instance": instance.replace("/graph/", "", 1), "port": port,
            "minimum": minimum, "maximum": maximum, "operational_mode": "=",
        })
    for uri, rows in expected_cv.items():
        item = addr.get(uri)
        if not isinstance(item, dict) or not item.get("name"):
            problems.append("addressings.json lacks CV port %s" % uri)
            continue
        addrs = item.get("addrs") or []
        for want in rows:
            found = None
            for got in addrs:
                if (str(got.get("instance") or "").replace("/graph/", "", 1) == want["instance"]
                        and got.get("port") == want["port"]
                        and abs(float(got.get("minimum", 1e9)) - want["minimum"]) <= 0.0005
                        and abs(float(got.get("maximum", 1e9)) - want["maximum"]) <= 0.0005
                        and str(got.get("operational_mode") or "") == "="):
                    found = got
                    break
            if found is None:
                problems.append("addressings.json %s lacks mapping %r (got %r)" % (uri, want, addrs))

    compact = " ".join(ttl.split())
    arcs = [("capture_1", "nam/input"), ("nam/output", "playback_1"), ("nam/output", "playback_2")]
    for name, _instance in REHEARSAL_PLAYERS:
        arcs.append((name + "/lv2_audio_out_1", "playback_1"))
        arcs.append((name + "/lv2_audio_out_2", "playback_2"))
    arcs.append(("announcer/out_l", "playback_1"))
    arcs.append(("announcer/out_r", "playback_2"))
    for src, dst in arcs:
        if ("ingen:tail <%s> ; ingen:head <%s> ." % (src, dst)) not in compact:
            problems.append("missing connection %s -> %s" % (src, dst))
    if "<" + NAM_URI + ">" not in ttl:
        problems.append("missing NAM 2.0 plugin prototype")
    if "<" + STEM_CYCLER_URI + ">" not in ttl:
        problems.append("missing Stem Cycler plugin prototype")
    if "<" + ANNOUNCER_URI + ">" not in ttl:
        problems.append("missing Stem Announcer plugin prototype")
    if "<" + AUDIOFILE_URI + ">" in ttl:
        problems.append("Band Backing uses stock Audio File")
    blocks = {}
    for chunk in re.split(r"\n(?=<)", ttl):
        first = chunk.split(">", 1)
        if len(first) == 2:
            key = first[0].lstrip("<").strip()
            blocks[key] = chunk
    for name, _instance in REHEARSAL_PLAYERS:
        block = blocks.get(name)
        if block is None:
            problems.append("TTL lacks %s plugin block" % name)
        elif ("<" + AUDIOFILE_PLUS_URI + ">") not in block:
            problems.append("TTL block %s does not use Audio File Plus" % name)
    if len(re.findall(re.escape("<" + AUDIOFILE_PLUS_URI + ">"), ttl)) < 4:
        problems.append("TTL names fewer than four Audio File Plus instances")
    cycler_block = blocks.get("cycler")
    if cycler_block is None or ("<" + STEM_CYCLER_URI + ">") not in cycler_block:
        problems.append("TTL cycler block does not use Stem Cycler")
    announcer_block = blocks.get("announcer")
    if announcer_block is None or ("<" + ANNOUNCER_URI + ">") not in announcer_block:
        problems.append("TTL announcer block does not use Stem Announcer")
    for flip in STEM_CYCLER_FLIPS:
        flip_block = blocks.get("cycler/" + flip)
        if flip_block is None:
            problems.append("TTL lacks cycler/%s port value" % flip)
            continue
        match = re.search(r"ingen:value\s+([-+0-9.eE]+)", flip_block)
        if match is None or abs(float(match.group(1)) - STEM_CYCLER_FLIP_NEUTRAL) > 0.0005:
            problems.append("TTL cycler/%s is %r, expected %s" % (
                flip, match.group(1) if match else None, STEM_CYCLER_FLIP_NEUTRAL))
    bindings = re.findall(r"<([^>\s/]+/[^>\s]+)>\s*[^<]*?midi:binding \[([^\]]*)\]", ttl, flags=re.S)
    found = []
    for port_name, body in bindings:
        ch = re.search(r"midi:channel\s+(\d+)", body)
        cc = re.search(r"midi:controllerNumber\s+(\d+)", body)
        if ch and cc:
            found.append({"port": port_name, "channel": int(ch.group(1)), "controller": int(cc.group(1))})
    expected_binding = {"port": "cycler/next", "channel": 13, "controller": 61}
    if found != [expected_binding]:
        problems.append("expected exactly cycler/next MIDI channel 13 CC 61, got %r" % (found,))
    if problems:
        raise PipelineError("Band Backing bundle verification failed: " + "; ".join(problems))
    return {
        "ttl_name": ttl_name,
        "current_snapshot": None if current_index is None else int(current_index),
        "snapshot_names": [s.get("name") for s in snaps],
        "snapshots": {entry["snapshot_name"]: entry["snapshot_index"] for entry in expected_sets},
        "cycler_cv_maps": sorted(expected_cv),
        "midi_binding": expected_binding,
        "addressings_keys": sorted(addr.keys()),
        "connections": ["%s -> %s" % pair for pair in arcs],
        "cv_mode": cv_mode,
    }


def _settle_snapshot_zero_after_load(base, owner, cv_mode):
    # MOD-UI's pedalboard/save recaptures the current snapshot with snapshot_save,
    # and the final snapshot 0 load reloads that snapshot's files after the
    # snapshot loop's websockets have closed; restore its own player settings
    # and wait for them to stay put so the recaptured snapshot 0 keeps its values.
    host, port = _ui_host_port(base)
    sender = _WebSocket(host, port)
    time.sleep(0.4)
    observer = _WebSocket(host, port)
    time.sleep(0.5)
    try:
        expected_seconds = None
        if any(_rehearsal_role_frames(owner, role) > 0 for role, _inst in REHEARSAL_PLAYERS):
            _wait_rehearsal_files_loaded(base, owner)
        else:
            lengths = _wait_rehearsal_player_lengths(base, targets=owner.get("targets"))
            expected_seconds = lengths
        # The click loop CV map drives loop_start from this cycler input, so
        # write it before applying and settling the players.
        _modui_param_set(
            sender, observer, STEM_CYCLER_INSTANCE + "/click_loop",
            _rehearsal_role_loop(owner, "click")[0])
        for role, instance in REHEARSAL_PLAYERS:
            loop_start, loop_end = _rehearsal_role_loop(owner, role)
            _apply_rehearsal_player_settings(
                sender, observer, instance, loop_start, loop_end, cv_mode)
        _settle_rehearsal_player_settings(
            base, sender, observer, owner, cv_mode, expected_seconds=expected_seconds)
        pre_roll = owner.get("pre_roll_seconds")
        if pre_roll is not None:
            _modui_param_set(sender, observer, STEM_CYCLER_INSTANCE + "/pre_roll", float(pre_roll))
        _modui_param_set(
            sender, observer, STEM_CYCLER_INSTANCE + "/click_loop",
            _rehearsal_role_loop(owner, "click")[0])
        snapshot_token = owner.get("snapshot_token")
        if snapshot_token is not None:
            _modui_param_set(sender, observer, STEM_CYCLER_INSTANCE + "/snapshot", float(snapshot_token))
        _park_cycler_flips(sender, observer)
        _modui_param_set(sender, observer, ANNOUNCER_INSTANCE + "/:bypass", 0)
        _modui_param_set(sender, observer, ANNOUNCER_INSTANCE + "/volume", ANNOUNCER_VOLUME)
        tag = owner.get("tag")
        if tag is not None:
            _reset_cycler_state(sender, observer, tag)
            time.sleep(0.25)
        _modui_param_set(sender, observer, STEM_CYCLER_INSTANCE + "/next", 0.5)
        time.sleep(0.35)
    finally:
        try:
            observer.close()
        finally:
            sender.close()


def _rehearsal_song_snapshot(name, song_title):
    if not name:
        return False
    labels = set(_legacy_song_labels(song_title)) | {clean_name(song_label(song_title))}
    for label in labels:
        old_whole = REHEARSAL_SNAPSHOT_PREFIX + label
        new_suffix = " - " + REHEARSAL_SNAPSHOT_PREFIX + label
        if name == old_whole or name.startswith(old_whole + " - ") or name.endswith(new_suffix):
            return True
    return False


def _snapshot_list(base, opener):
    raw = _json_request(opener, "GET", base + "/snapshot/list", timeout=20)
    return {int(idx): name for idx, name in raw.items()}


def _snapshot_zero_owner(base, bundle, snapshots, entries, opener):
    name = snapshots.get(0)
    if not name:
        return None
    for entry in entries:
        if entry.get("snapshot_name") == name:
            loops = {role: _rehearsal_role_loop(entry, role) for role, _inst in REHEARSAL_PLAYERS}
            frames = {role: _rehearsal_role_frames(entry, role) for role, _inst in REHEARSAL_PLAYERS}
            return {
                "snapshot_name": name,
                "loops": loops,
                "frames": frames,
                "loop_start_percent": loops["drums"][0],
                "loop_end_percent": loops["drums"][1],
                "total_frames": frames["drums"],
                "pre_roll_seconds": _rehearsal_entry_pre_roll(entry),
                "snapshot_token": int(entry.get("snapshot_token") or 0),
                "sample_rate": float(entry.get("sample_rate") or 44100.0),
                "tag": entry.get("tag"),
                "targets": dict(entry.get("targets") or {}),
            }
    snaps = _read_bundle_snapshots(base, bundle, opener)
    if not snaps:
        raise PipelineError("snapshot 0 %r is not in this build and the saved bundle has no snapshots.json" % name)
    snap = next((item for item in snaps if item.get("name") == name), snaps[0])
    data = snap.get("data") or {}
    paths = {}
    loops = {}
    for role, _instance in REHEARSAL_PLAYERS:
        pdata = data.get(role) or {}
        raw = ((pdata.get("parameters") or {}).get(AUDIOFILE_PATH_PARAM))
        if isinstance(raw, (list, tuple)) and raw:
            paths[role] = raw[0]
        elif raw is not None:
            paths[role] = raw
        ports = pdata.get("ports") or {}
        if ports.get("loop_start") is not None and ports.get("loop_end") is not None:
            loops[role] = (float(ports["loop_start"]), float(ports["loop_end"]))
    if len(loops) != len(REHEARSAL_PLAYERS):
        raise PipelineError("snapshot 0 %r lacks stored player loop points" % name)
    cycler_ports = (data.get("cycler") or {}).get("ports") or {}
    tag_raw = cycler_ports.get("tag")
    tag = int(round(float(tag_raw))) if tag_raw is not None else None
    pre_roll_raw = cycler_ports.get("pre_roll")
    pre_roll = float(pre_roll_raw) if pre_roll_raw is not None else 0.0
    snapshot_raw = cycler_ports.get("snapshot")
    snapshot_token = int(round(float(snapshot_raw))) if snapshot_raw is not None else 0
    return {
        "snapshot_name": name,
        "loops": loops,
        "frames": {role: 0 for role, _inst in REHEARSAL_PLAYERS},
        "loop_start_percent": loops["drums"][0],
        "loop_end_percent": loops["drums"][1],
        "total_frames": 0,
        "pre_roll_seconds": pre_roll,
        "snapshot_token": snapshot_token,
        "sample_rate": 44100.0,
        "tag": tag,
        "targets": paths,
    }


def _choose_rehearsal_song_tag(rehearsal, song_title, snapshot_tag_by_name, existing_tags, state):
    song_tag = rehearsal.get("song_tag")
    if isinstance(song_tag, int) and 1 <= song_tag <= 127:
        return song_tag
    candidates = [(name, tag) for name, tag in snapshot_tag_by_name.items()
                  if _rehearsal_song_snapshot(name, song_title)]
    whole_names = {_rehearsal_snapshot_name(song_title)}
    for label in _legacy_song_labels(song_title):
        whole_names.add(REHEARSAL_SNAPSHOT_PREFIX + label)
    if candidates:
        return next((tag for name, tag in candidates if name in whole_names), candidates[0][1])
    return _allocate_cycler_tag(state, set(existing_tags))


def _deploy_rehearsal(song_dir, song_title, state, sets, args, nam_path, base, file_base, hostname, opener):
    rehearsal = state.setdefault("rehearsal", {})
    repo_dir = os.path.dirname(os.path.abspath(__file__))
    boards = _json_request(opener, "GET", base + "/pedalboard/list", timeout=30)
    board = next((b for b in boards if b.get("title") == BAND_BOARD_TITLE), None)
    existing_board = board is not None
    status, _, cur = _request(opener, "GET", base + "/pedalboard/current", timeout=20)
    current_before = cur.decode("utf-8", "replace").strip() if status == 200 else ""
    if existing_board and board.get("bundle") and current_before == board.get("bundle"):
        prior_before = ((state.get("rehearsal") or {}).get("deploy") or {}).get("current_before") or ""
        current_before = "" if prior_before == current_before else prior_before
        print("Band Backing was already current; preserving previous board %s" % (current_before or "(none)"))
    backups_dir = getattr(args, "backups_dir", None) or DEFAULT_BACKUPS_DIR
    reuse_backup = getattr(args, "reuse_backup", None)
    if reuse_backup:
        backup_dir = os.path.abspath(reuse_backup)
        manifest_path = os.path.join(backup_dir, "backup-manifest.json")
        archive_path = os.path.join(backup_dir, "pistomp_backup.zip")
        if not os.path.isfile(manifest_path) or not os.path.isfile(archive_path):
            raise PipelineError("--reuse-backup %s lacks backup-manifest.json or pistomp_backup.zip" % backup_dir)
        with open(manifest_path, "r", encoding="utf-8") as fh:
            manifest = json.load(fh)
        archive_sha = _sha256_file(archive_path)
        if manifest.get("restore_archive", {}).get("sha256") != archive_sha:
            raise PipelineError("--reuse-backup %s archive sha256 does not match its manifest" % backup_dir)
        backup = {
            "dir": backup_dir,
            "manifest": manifest_path,
            "archive": archive_path,
            "archive_sha256": archive_sha,
            "created_utc": manifest.get("created_utc"),
            "boards": len((manifest.get("boards") or {}).get("all") or []),
        }
        print("Reusing verified backup before deploy: %s (boards %d, archive sha256 %s)" % (
            backup["dir"], backup["boards"], backup["archive_sha256"]))
    else:
        backup = _run_fresh_backup(hostname, backups_dir)
        print("Fresh backup before deploy: %s (boards %d, archive sha256 %s)" % (
            backup["dir"], backup["boards"], backup["archive_sha256"]))
    created_new = False
    bundle = board.get("bundle") if board else None
    cycler = None
    announcer = None
    uploads = {}
    try:
        cycler = _ensure_stem_cycler_installed(base, opener, repo_dir, getattr(args, "cycler_bundle", None))
        print("Stem Cycler: %s version %s (%s)" % (
            "installed now" if cycler.get("installed") else "already current",
            cycler.get("version"), cycler.get("binary")))
        announcer = _ensure_announcer_installed(base, opener, repo_dir, getattr(args, "announcer_bundle", None))
        print("Stem Announcer: %s version %s (%s)" % (
            "installed now" if announcer.get("installed") else "already current",
            announcer.get("version"), announcer.get("binary")))
        nam_info, tone_warnings = check_nam_capture(nam_path, song_dir)
        print_nam_capture_check(nam_info, tone_warnings)
        nam_target = USER_FILES + "/" + NAM_FOLDER + "/" + os.path.basename(nam_path)
        uploads["nam"] = _upload_user_file(file_base, NAM_FOLDER, nam_path, opener)[0]
        set_targets = []
        uploaded_files = {}
        for token, entry in enumerate(sets, start=1):
            entry["snapshot_token"] = token
        for entry in sets:
            targets = {}
            for role, info in entry["files"].items():
                local = os.path.join(song_dir, info["path"])
                filename = info["file"]
                if filename not in uploaded_files:
                    action = _upload_user_file(
                        file_base, AUDIO_FOLDER, local, opener, target_name=filename)[0]
                    uploaded_files[filename] = (role, action)
                    uploads[filename] = action
                targets[role] = USER_FILES + "/" + AUDIO_FOLDER + "/" + filename
            set_targets.append((entry, targets))
        print("Uploads: NAM %s; audio %s" % (uploads.get("nam"), ", ".join(
            "%s(%s)=%s" % (filename, role, action)
            for filename, (role, action) in uploaded_files.items())))
        announcer_present = False
        if existing_board:
            if board.get("broken"):
                raise PipelineError("saved Band Backing board is marked broken")
            bundle = board.get("bundle") or bundle
            _load_board(base, bundle, opener)
            time.sleep(1.0)
            live_board = _read_rehearsal_live(base, settle=0.8)
            announcer_present = bool((live_board.get("announcer") or {}).get("uri"))
        else:
            _request(opener, "GET", base + "/reset", timeout=30)
            time.sleep(0.5)
            _add_effect(base, opener, NAM_INSTANCE, NAM_URI, 600, 380)
            for index, (name, instance) in enumerate(REHEARSAL_PLAYERS):
                _add_effect(base, opener, instance, AUDIOFILE_PLUS_URI, 340 + 190 * index, 620)
            _add_effect(base, opener, STEM_CYCLER_INSTANCE, STEM_CYCLER_URI, 600, 120)
            _add_effect(base, opener, ANNOUNCER_INSTANCE, ANNOUNCER_URI, 950, 380)
            time.sleep(0.5)
            _connect_effect(base, opener, "/graph/capture_1", "/graph/nam/input")
            _connect_effect(base, opener, "/graph/nam/output", "/graph/playback_1")
            _connect_effect(base, opener, "/graph/nam/output", "/graph/playback_2")
            for _name, instance in REHEARSAL_PLAYERS:
                _connect_effect(base, opener, instance + "/lv2_audio_out_1", "/graph/playback_1")
                _connect_effect(base, opener, instance + "/lv2_audio_out_2", "/graph/playback_2")
            _connect_effect(base, opener, ANNOUNCER_INSTANCE + "/out_l", "/graph/playback_1")
            _connect_effect(base, opener, ANNOUNCER_INSTANCE + "/out_r", "/graph/playback_2")
            announcer_present = True
            time.sleep(0.4)
        if not announcer_present:
            _add_effect(base, opener, ANNOUNCER_INSTANCE, ANNOUNCER_URI, 950, 380)
            _connect_effect(base, opener, ANNOUNCER_INSTANCE + "/out_l", "/graph/playback_1")
            _connect_effect(base, opener, ANNOUNCER_INSTANCE + "/out_r", "/graph/playback_2")
            time.sleep(0.4)
        cv_mode = _setup_rehearsal_cv(base, opener)
        if cv_mode == "bypass":
            print("CV mode: :bypass fallback (run CV drives bypass; seek and gate maps unchanged)")
        else:
            print("CV mode: Enabled (run CV drives enabled; seek and gate maps set)")
        host, port = _ui_host_port(base)
        sender = _WebSocket(host, port)
        time.sleep(0.4)
        observer = _WebSocket(host, port)
        time.sleep(0.5)
        try:
            _park_cycler_flips(sender, observer)
            _modui_param_set(sender, observer, ANNOUNCER_INSTANCE + "/:bypass", 0)
            _modui_param_set(sender, observer, ANNOUNCER_INSTANCE + "/volume", ANNOUNCER_VOLUME)
            midi_learn = _modui_learn_footswitch_d(
                base, observer, opener, instance=STEM_CYCLER_INSTANCE, port="next",
                label="Next", value=0.5, controller=61, channel=14)
            print("Bound footswitch B (MIDI channel 14, CC 61) to cycler next: %s" % midi_learn)
            snapshots = _snapshot_list(base, opener)
            name_to_id = {name: idx for idx, name in snapshots.items()}
            existing_tags = {}
            snapshot_tag_by_name = {}
            for idx in sorted(snapshots):
                name = snapshots[idx]
                if name == "Default":
                    continue
                try:
                    _json_request(opener, "GET", base + "/snapshot/load?id=%d" % idx, timeout=30)
                    time.sleep(0.35)
                    live_tag = _read_rehearsal_live(base, settle=0.35)
                    tag_val = live_tag["cycler"]["ports"].get("tag")
                    if tag_val is not None:
                        tag_int = int(round(tag_val))
                        existing_tags[tag_int] = name
                        snapshot_tag_by_name[name] = tag_int
                except PipelineError:
                    pass
            recorded_levels = rehearsal.get("nam_levels") or (rehearsal.get("deploy") or {}).get("nam_levels")
            if isinstance(recorded_levels, dict):
                base_levels = {
                    "input_level": float(recorded_levels.get("input_level", 0.0)),
                    "output_level": float(recorded_levels.get("output_level", 0.0)),
                }
            elif existing_board:
                base_levels = _read_snapshot_nam_levels(base, bundle, opener, 0)
            else:
                base_levels = {"input_level": 0.0, "output_level": 0.0}
            song_tag = _choose_rehearsal_song_tag(
                rehearsal, song_title, snapshot_tag_by_name, existing_tags, state)
            print("Song tag %d shared by every snapshot of %r" % (song_tag, song_title))
            snapshot_results = []
            tags_map = rehearsal.setdefault("snapshot_tags", {})
            for entry, targets in set_targets:
                title = entry["snapshot_name"]
                if title in name_to_id:
                    snap_id = name_to_id[title]
                    _json_request(opener, "GET", base + "/snapshot/load?id=%d" % snap_id, timeout=30)
                    time.sleep(0.6)
                    # Snapshots saved before Stem Cycler 1.2 hold flips at 0.0;
                    # loading one now toggles stems on the low edge. Bounce Tag
                    # to return the mix to 000 before writing player ports.
                    loaded_tag = _read_rehearsal_live(base, settle=0.3)["cycler"]["ports"].get("tag")
                    _park_cycler_for_snapshot(base, sender, observer, tag=loaded_tag)
                else:
                    # Never use the old empty Default snapshot as a template:
                    # every value below is written explicitly from the set record.
                    snap_id = None
                    _park_cycler_for_snapshot(base, sender, observer)
                    time.sleep(0.3)
                _modui_patch_set(sender, observer, NAM_INSTANCE, NAM_MODEL_PARAM, nam_target)
                _modui_param_set(sender, observer, NAM_INSTANCE + "/input_level", base_levels["input_level"])
                _modui_param_set(sender, observer, NAM_INSTANCE + "/output_level", base_levels["output_level"])
                _modui_param_set(
                    sender, observer, STEM_CYCLER_INSTANCE + "/click_loop",
                    _rehearsal_role_loop(entry, "click")[0])
                for role, instance in REHEARSAL_PLAYERS:
                    loop_start, loop_end = _rehearsal_role_loop(entry, role)
                    _configure_rehearsal_player(
                        sender, observer, role, instance, targets,
                        loop_start, loop_end, cv_mode)
                _wait_rehearsal_files_loaded(base, entry)
                for role, instance in REHEARSAL_PLAYERS:
                    loop_start, loop_end = _rehearsal_role_loop(entry, role)
                    _apply_rehearsal_player_settings(
                        sender, observer, instance, loop_start, loop_end, cv_mode)
                _settle_rehearsal_player_settings(base, sender, observer, entry, cv_mode)
                _modui_param_set(
                    sender, observer, STEM_CYCLER_INSTANCE + "/pre_roll",
                    _rehearsal_entry_pre_roll(entry))
                _modui_param_set(
                    sender, observer, STEM_CYCLER_INSTANCE + "/click_loop",
                    _rehearsal_role_loop(entry, "click")[0])
                _modui_param_set(
                    sender, observer, STEM_CYCLER_INSTANCE + "/snapshot",
                    float(entry["snapshot_token"]))
                _modui_param_set(sender, observer, STEM_CYCLER_INSTANCE + "/tag", float(song_tag))
                time.sleep(0.25)
                _modui_param_set(sender, observer, STEM_CYCLER_INSTANCE + "/next", 0.5)
                _park_cycler_flips(sender, observer)
                _modui_param_set(sender, observer, ANNOUNCER_INSTANCE + "/:bypass", 0)
                _modui_param_set(sender, observer, ANNOUNCER_INSTANCE + "/volume", ANNOUNCER_VOLUME)
                time.sleep(0.35)
                if snap_id is None:
                    saveas = _json_request(
                        opener, "GET", base + "/snapshot/saveas?title=" + urllib.parse.quote(title, safe=""), timeout=30)
                    if not saveas.get("ok") or saveas.get("title") != title:
                        raise PipelineError("snapshot/saveas for %r failed or renamed: %r" % (title, saveas))
                    snap_id = int(saveas.get("id"))
                else:
                    if not _json_request(opener, "POST", base + "/snapshot/save", payload=None, timeout=30):
                        raise PipelineError("snapshot/save for %r failed" % title)
                name_to_id[title] = snap_id
                tags_map[title] = song_tag
                entry["snapshot_index"] = snap_id
                entry["tag"] = song_tag
                entry["targets"] = {name: targets[name] for name, _inst in REHEARSAL_PLAYERS}
                snapshot_results.append({"name": title, "index": snap_id, "tag": song_tag})
                print("Saved snapshot %r index %d with cycler tag %d" % (title, snap_id, song_tag))
            rehearsal["song_tag"] = song_tag
            rehearsal["snapshot_tags"] = {entry["snapshot_name"]: song_tag for entry, _ in set_targets}
        finally:
            try:
                observer.close()
            finally:
                sender.close()
        expected_titles = [entry["snapshot_name"] for entry, _ in set_targets]
        removed_snapshots = []
        while True:
            snaps = _snapshot_list(base, opener)
            if len(snaps) <= 1:
                break
            target = None
            for idx in sorted(snaps):
                name = snaps[idx]
                if name in expected_titles:
                    continue
                if name == "Default" or _rehearsal_song_snapshot(name, song_title):
                    target = (idx, name)
                    break
            if target is None:
                break
            removed = _json_request(opener, "GET", base + "/snapshot/remove?id=%d" % target[0], timeout=30)
            if not removed:
                raise PipelineError("snapshot/remove refused %r" % target[1])
            removed_snapshots.append(target[1])
            time.sleep(0.3)
        if removed_snapshots:
            print("Removed snapshots: %s" % ", ".join(removed_snapshots))
        snaps = _snapshot_list(base, opener)
        name_to_id = {name: idx for idx, name in snaps.items()}
        missing_titles = [title for title in expected_titles if title not in name_to_id]
        if missing_titles:
            raise PipelineError("saved snapshots lack %s" % ", ".join(missing_titles))
        ordered = sorted((name_to_id[title], title) for title in expected_titles)
        if [title for _idx, title in ordered] != expected_titles:
            raise PipelineError("snapshot order is %r, expected %r" % (
                [title for _idx, title in ordered], expected_titles))
        if set(snaps.values()) == set(expected_titles) and snaps.get(0) != expected_titles[0]:
            raise PipelineError("snapshot 0 is %r, expected whole song %r" % (
                snaps.get(0), expected_titles[0]))
        owner = _snapshot_zero_owner(
            base, bundle, snaps, [entry for entry, _targets in set_targets], opener)
        loaded = _json_request(opener, "GET", base + "/snapshot/load?id=0", timeout=30)
        if loaded is False:
            raise PipelineError("snapshot/load?id=0 was refused")
        time.sleep(0.6)
        print("Loaded snapshot 0: %r" % snaps.get(0))
        if owner is not None:
            _settle_snapshot_zero_after_load(base, owner, cv_mode)
        for entry, _targets in set_targets:
            entry["snapshot_index"] = name_to_id[entry["snapshot_name"]]
        for item in snapshot_results:
            item["index"] = name_to_id[item["name"]]
        save_data = urllib.parse.urlencode({"title": BAND_BOARD_TITLE, "asNew": "0" if existing_board else "1"}).encode("utf-8")
        status, _, body = _request(
            opener, "POST", base + "/pedalboard/save", data=save_data,
            headers={"Content-Type": "application/x-www-form-urlencoded",
                     "X-Requested-With": "XMLHttpRequest"}, timeout=120)
        try:
            saved = json.loads(body.decode("utf-8", "replace"))
        except ValueError:
            saved = {}
        if status != 200 or not saved.get("ok") or not saved.get("bundlepath"):
            raise PipelineError("pedalboard/save failed: HTTP %s %s" % (status, body[:300]))
        if not existing_board:
            created_new = True
            bundle = saved["bundlepath"]
            if saved.get("title") != BAND_BOARD_TITLE:
                raise PipelineError("saved board was renamed to %r instead of %r" % (
                    saved.get("title"), BAND_BOARD_TITLE))
        else:
            bundle = saved.get("bundlepath") or bundle
        print("Saved board %r: %s" % (BAND_BOARD_TITLE, bundle))
        base_levels = _read_snapshot_nam_levels(base, bundle, opener, 0)
        verified = _verify_rehearsal_bundle(base, bundle, sets, nam_target, base_levels, opener, cv_mode=cv_mode)
        print("Verified Band Backing bundle: TTL %s; snapshots %s; CV mode %s; CV ports %s; MIDI %s" % (
            verified["ttl_name"], verified["snapshot_names"], verified["cv_mode"],
            ", ".join(verified["cycler_cv_maps"]), verified["midi_binding"]))
        previous_deploy = rehearsal.get("deploy") or {}
        keep_names = set(uploaded_files) | {os.path.basename(nam_path)}
        song_prefix = clean_name(song_title) + " - rehearsal"
        try:
            live_audio = _list_user_files(file_base, AUDIO_FOLDER, opener)
        except PipelineError as e:
            print("Could not list Audio Tracks for old rehearsal cleanup: %s" % e)
            live_audio = []
        candidates = set(live_audio)
        candidates.update((previous_deploy.get("uploads") or {}).keys())
        stale_uploads = sorted(
            filename for filename in candidates
            if filename not in keep_names and (
                filename.endswith(".flac") or filename.endswith(".wav"))
            and filename.startswith(song_prefix + " -")
        )
        removed_uploads = []
        pending_removals = []
        if getattr(args, "prune_old_uploads", False):
            for filename in stale_uploads:
                _delete_user_file(file_base, AUDIO_FOLDER, filename, opener)
                removed_uploads.append(filename)
        else:
            pending_removals = stale_uploads
        if removed_uploads:
            print("Removed %d superseded rehearsal uploads: %s" % (
                len(removed_uploads), ", ".join(removed_uploads)))
        elif pending_removals:
            print("Kept %d earlier rehearsal uploads until live verification; rerun with --prune-old-uploads to remove them" % (
                len(pending_removals)))
        restored = None
        if current_before and current_before != bundle:
            _load_board(base, current_before, opener)
            restored = current_before
            print("Restored current board: %s" % restored)
        return {
            "board": BAND_BOARD_TITLE,
            "bundle": bundle,
            "created_board": created_new,
            "cycler": cycler,
            "announcer": announcer,
            "uploads": uploads,
            "removed_uploads": removed_uploads,
            "pending_removals": pending_removals,
            "nam_target": nam_target,
            "snapshots": snapshot_results,
            "song_tag": song_tag,
            "removed_snapshots": removed_snapshots,
            "snapshot_zero": snaps.get(0),
            "verification": verified,
            "backup": backup,
            "current_before": current_before,
            "restored_board": restored,
            "nam_levels": base_levels,
            "nam_capture": nam_info,
            "tone_warnings": tone_warnings,
            "cv_mode": cv_mode,
            "updated_utc": _utc_now(),
        }
    except Exception as e:
        rollback = {"restored_board": None, "removed_board": False}
        try:
            if created_new and bundle:
                _request(opener, "GET", base + "/pedalboard/remove/?bundlepath=" + urllib.parse.quote(bundle, safe="/"), timeout=60)
                rollback["removed_board"] = True
            if current_before:
                _load_board(base, current_before, opener)
                rollback["restored_board"] = current_before
        except Exception as re:
            rollback["error"] = str(re)
        rehearsal["last_failure"] = {
            "error": str(e), "rollback": rollback, "backup": backup, "updated_utc": _utc_now(),
        }
        try:
            _save_state(song_dir, state)
        except OSError:
            pass
        raise PipelineError("%s (rollback: %r)" % (e, rollback))


def cmd_rehearsal(args):
    song_dir = _song_dir(args)
    state = _load_state(song_dir)
    song_title = getattr(args, "song")
    base, file_base, hostname = _pistomp_hosts(args)
    opener = _opener()
    dry = bool(getattr(args, "dry_run", False))
    if getattr(args, "prune_uploads_only", False):
        rehearsal = state.setdefault("rehearsal", {})
        deploy = rehearsal.get("deploy") or {}
        keep_names = set()
        for entry in (rehearsal.get("sets") or {}).values():
            for info in (entry.get("files") or {}).values():
                if info.get("file"):
                    keep_names.add(info["file"])
        nam_target = deploy.get("nam_target") or ""
        if nam_target:
            keep_names.add(os.path.basename(nam_target))
        song_prefix = clean_name(song_title) + " - rehearsal"
        live_audio = _list_user_files(file_base, AUDIO_FOLDER, opener)
        stale = sorted(
            filename for filename in live_audio
            if filename not in keep_names and (
                filename.endswith(".flac") or filename.endswith(".wav"))
            and filename.startswith(song_prefix + " -"))
        if dry:
            print("dry-run: would remove %d stale rehearsal uploads: %s" % (len(stale), ", ".join(stale)))
            return {"dry_run": True, "stale_uploads": stale}
        removed = []
        for filename in stale:
            _delete_user_file(file_base, AUDIO_FOLDER, filename, opener)
            removed.append(filename)
        removed_all = sorted(set((deploy.get("removed_uploads") or []) + removed))
        deploy["removed_uploads"] = removed_all
        deploy["pending_removals"] = []
        deploy["pruned_utc"] = _utc_now()
        rehearsal["deploy"] = deploy
        _save_state(song_dir, state)
        print("Removed %d stale rehearsal uploads: %s" % (len(removed), ", ".join(removed)))
        return {"removed_uploads": removed, "kept": sorted(keep_names)}
    if getattr(args, "rollback", False):
        deploy = (state.get("rehearsal") or {}).get("deploy") or {}
        target = getattr(args, "rollback_board", None) or deploy.get("current_before")
        if not target:
            raise PipelineError("no previous board recorded in practice.json; pass --rollback-board <bundle path>")
        if dry:
            print("dry-run: would load previous board %s" % target)
            return {"restored_board": target, "dry_run": True}
        _load_board(base, target, opener)
        status, _, cur = _request(opener, "GET", base + "/pedalboard/current", timeout=20)
        current = cur.decode("utf-8", "replace").strip() if status == 200 else ""
        if current != target:
            raise PipelineError("rollback load left current board at %r instead of %r" % (current, target))
        deploy["rolled_back_board"] = target
        deploy["rolled_back_utc"] = _utc_now()
        _save_state(song_dir, state)
        print("Rolled back current board to %s" % target)
        return {"restored_board": target}
    job_id = getattr(args, "job", None) or state.get("job_id")
    if not job_id:
        raise PipelineError("no job id in practice.json; run split first or pass --job <id>")
    stemdeck = _stemdeck_base(args)
    job = _get_job(stemdeck, job_id)
    if job.get("status") != "done":
        raise PipelineError("StemDeck job %s is %s; rehearsal needs a done job" % (job_id, job.get("status")))
    nam_path = _resolve_nam(args, song_dir, state)
    sections_path_arg = getattr(args, "sections", None) or "sections.json"
    sections_path = sections_path_arg if os.path.isabs(sections_path_arg) else os.path.join(song_dir, sections_path_arg)
    sections = _rehearsal_sections_ordered(_read_sections_doc(sections_path))
    beat_url = "%s/api/jobs/%s/beats" % (stemdeck, urllib.parse.quote(job_id, safe=""))
    grid_doc = _json_request(opener, "GET", beat_url, timeout=30)
    _bar_grid(grid_doc, job.get("duration"))
    if getattr(args, "section", None):
        wanted_sections = [_find_named_section(sections, name) for name in args.section]
    else:
        wanted_sections = list(sections)
    if dry:
        print_nam_capture_check(*check_nam_capture(nam_path, song_dir))
        print("dry-run: would use StemDeck job %s and NAM %s" % (job_id, nam_path))
        _ensure_export_stems(song_dir, song_title, state, job_id, job, stemdeck, opener,
                             dry=True, ffprobe=getattr(args, "ffprobe", None))
        print("dry-run: would assemble whole-song set%s and deploy board %r" % (
            " plus section sets" if wanted_sections else "", BAND_BOARD_TITLE))
        return {"dry_run": True, "job_id": job_id, "board": BAND_BOARD_TITLE}
    stem_info = _ensure_export_stems(song_dir, song_title, state, job_id, job, stemdeck, opener,
                                     dry=False, ffprobe=getattr(args, "ffprobe", None))
    plans = [{"section": None}]
    for section in wanted_sections:
        plans.append({"section": section})
    built = []
    for item in plans:
        section = item["section"]
        plan = _plan_rehearsal_set(
            song_title, _bar_grid(grid_doc, job.get("duration")), stem_info["sample_rate"],
            stem_info["channels"], stem_info["frames"], section=section)
        entry = _assemble_rehearsal_set(
            song_dir, song_title, state, job_id, stem_info, plan, section=section,
            ffmpeg=getattr(args, "ffmpeg", None), ffprobe=getattr(args, "ffprobe", None))
        built.append((entry, plan))
    entries = [entry for entry, _plan in built]
    rehearsal = state.setdefault("rehearsal", {})
    rehearsal["song"] = song_title
    rehearsal["job_id"] = job_id
    rehearsal["explicit_sections"] = [section["name"] for section in wanted_sections]
    rehearsal["last_set"] = entries[0]["key"] if entries else None
    rehearsal["updated_utc"] = _utc_now()
    _save_state(song_dir, state)
    print("Saved rehearsal assembly state to %s" % _state_path(song_dir))
    deploy = _deploy_rehearsal(song_dir, song_title, state, entries, args, nam_path, base, file_base, hostname, opener)
    sets = rehearsal.setdefault("sets", {})
    if not getattr(args, "section", None):
        built_keys = {entry["key"] for entry in entries}
        for key in list(sets.keys()):
            if key not in built_keys:
                old_entry = sets.get(key) or {}
                if old_entry.get("song") in (None, song_title):
                    del sets[key]
    for entry in entries:
        sets[entry["key"]] = entry
    rehearsal["deploy"] = deploy
    rehearsal["nam_levels"] = deploy.get("nam_levels")
    # A clean deploy supersedes the failure record of any earlier attempt.
    rehearsal.pop("last_failure", None)
    rehearsal["updated_utc"] = _utc_now()
    _save_state(song_dir, state)
    print("Rehearsal deploy complete; state saved to %s" % _state_path(song_dir))
    _mirror_rehearsal_to_desktop(args, song_dir, song_title, state)
    return {"board": deploy["board"], "bundle": deploy["bundle"], "snapshots": deploy["snapshots"]}


def _run_practice_stages(args, sections_optional_missing=False):
    common = argparse.Namespace(
        song=args.song,
        songs_dir=args.songs_dir,
        stemdeck=args.stemdeck,
        dry_run=args.dry_run,
        job=args.job,
        timeout=getattr(args, "timeout", 7200),
        poll=getattr(args, "poll", 2.0),
    )
    split_args = argparse.Namespace(**vars(common))
    split_args.audio = getattr(args, "audio", None)
    split_args.url = getattr(args, "url", None)
    split_args.cancel = False
    cmd_split(split_args)

    table_arg = getattr(args, "table", None) or "sections.txt"
    sections_args = argparse.Namespace(**vars(common))
    sections_args.table = table_arg
    sections_args.from_sheet = bool(getattr(args, "from_sheet", False))
    sections_args.from_stemdeck = False
    sections_args.sheet = getattr(args, "sheet", None)
    sections_args.sheet_key = getattr(args, "sheet_key", None)
    sections_args.sheet_config = getattr(args, "sheet_config", None)
    if getattr(args, "skip_sections", False):
        print("Skipping sections stage (--skip-sections).")
    elif sections_optional_missing and not getattr(args, "table_explicit", False) and not sections_args.from_sheet:
        song_dir = _song_dir(args)
        table_path = table_arg if os.path.isabs(table_arg) else os.path.join(song_dir, table_arg)
        if not os.path.isfile(table_path):
            print("Skipping sections stage: no sections table at %s (create sections.txt and run sections later)."
                  % table_path)
        else:
            cmd_sections(sections_args)
    else:
        cmd_sections(sections_args)

    backing_args = argparse.Namespace(**vars(common))
    backing_args.omit = getattr(args, "omit", None) or []
    backing_args.format = getattr(args, "format", None) or "flac"
    cmd_backing(backing_args)

    deploy_args = argparse.Namespace(**vars(common))
    deploy_args.nam = getattr(args, "nam", None)
    deploy_args.backing = getattr(args, "backing", None)
    deploy_args.pistomp = getattr(args, "pistomp", None)
    deploy_args.backups_dir = getattr(args, "backups_dir", None)
    cmd_deploy(deploy_args)


def cmd_practice(args):
    _run_practice_stages(args, sections_optional_missing=False)


def cmd_youtube(args):
    url = (getattr(args, "url", None) or "").strip()
    song = (getattr(args, "song", None) or "").strip()
    from_sheet = bool(getattr(args, "from_sheet", False))
    cover = None
    if from_sheet:
        if not song and url:
            song, url = url, ""
        if not song:
            raise PipelineError('youtube --from-sheet needs an "Artist - Title" argument')
        config = _load_sheet_config(
            getattr(args, "sheet_config", None), getattr(args, "sheet", None), getattr(args, "sheet_key", None))
        client = SheetsClient(config)
        cover = _resolve_cover_row(_cover_rows(client, config["cover_tab"]), song)
        url = (cover.get("source_link") or "").strip()
        if not url:
            raise PipelineError("Cover row for %r has no Source link" % song)
    else:
        if not re.match(r"^https?://", url, re.I):
            raise PipelineError(
                "youtube needs a URL as the first argument, for example https://www.youtube.com/watch?v=...")
        if not song:
            raise PipelineError('youtube needs an "Artist - Song" string as the second argument')
    dry = bool(getattr(args, "dry_run", False))
    songs_dir = getattr(args, "songs_dir", None) or DEFAULT_SONGS_DIR
    song_dir = song if os.path.isabs(song) else os.path.join(songs_dir, clean_name(song))
    stemdeck = _stemdeck_base(args)
    opener = _opener()
    settings = None
    configured = None
    try:
        settings = _get_stemdeck_settings(stemdeck, opener)
    except PipelineError:
        if not dry:
            raise
        print("dry-run: StemDeck is not answering at %s; the real run needs it for cookies_file and the job."
              % stemdeck)
    if isinstance(settings, dict):
        configured = settings.get("cookies_file")
        if settings.get("online_sources") is False:
            print("Warning: StemDeck online sources are off; enable Online search and link import under Experimental.")
    requested = getattr(args, "cookies", None)
    if requested:
        cookies_path = os.path.abspath(os.path.expanduser(requested))
    elif configured:
        cookies_path = os.path.abspath(configured)
    else:
        cookies_path = os.path.abspath(DEFAULT_COOKIES_FILE)
    profile = (getattr(args, "browser", None) or DEFAULT_FIREFOX_PROFILE).strip()
    if dry:
        try:
            resolved_spec, resolved_dir = _resolve_browser_cookie_spec(profile)
            if resolved_dir:
                print("dry-run: browser profile %s resolves to %s" % (profile, resolved_dir))
            print("dry-run: would refresh cookies via yt-dlp --cookies-from-browser %s --cookies %s"
                  % (resolved_spec if resolved_dir else profile, cookies_path))
        except PipelineError as e:
            print("dry-run: %s" % e)
        if not configured or not _same_path(configured, cookies_path):
            print("dry-run: would set StemDeck cookies_file from %s to %s"
                  % (configured or "(empty)", cookies_path))
        else:
            print("dry-run: StemDeck cookies_file already points to %s" % configured)
    else:
        _refresh_cookies(profile, cookies_path)
        _set_stemdeck_cookie_file(stemdeck, cookies_path, opener=opener, dry_run=False)
    if not os.path.isdir(song_dir):
        if dry:
            print("dry-run: would create song folder %s" % song_dir)
            print("dry-run: would submit URL %s to StemDeck and run split, sections (when a table exists), backing and deploy for %r"
                  % (url, song))
            return
        os.makedirs(os.path.join(song_dir, "tone", "alternates"), exist_ok=True)
        os.makedirs(os.path.join(song_dir, "stems"), exist_ok=True)
        print("Created song folder: %s" % song_dir)
    if not dry:
        state = _load_state(song_dir)
        state["source_url"] = url
        if cover is not None:
            state["cover"] = _cover_meta(cover)
            state["sheet"] = {
                "spreadsheet": config["spreadsheet_id"],
                "cover_tab": config["cover_tab"],
                "map_tab": cover.get("song_map_tab") or "",
                "documented_bpm": cover.get("documented_bpm", ""),
                "method_app_link": cover.get("method_app_link", ""),
                "source_link": cover.get("source_link", ""),
                "cover_row": cover.get("sheet_row"),
            }
        _save_state(song_dir, state)
    practice_args = argparse.Namespace(
        song=song,
        songs_dir=songs_dir,
        stemdeck=stemdeck,
        dry_run=dry,
        job=getattr(args, "job", None),
        timeout=getattr(args, "timeout", 7200),
        poll=getattr(args, "poll", 2.0),
        audio=None,
        url=url,
        table=getattr(args, "table", None) or "sections.txt",
        table_explicit=getattr(args, "table", None) is not None,
        skip_sections=bool(getattr(args, "skip_sections", False)),
        omit=getattr(args, "omit", None) or [],
        format=getattr(args, "format", None) or "flac",
        nam=getattr(args, "nam", None),
        backing=getattr(args, "backing", None),
        pistomp=getattr(args, "pistomp", None),
        backups_dir=getattr(args, "backups_dir", None),
        from_sheet=from_sheet,
        sheet=getattr(args, "sheet", None),
        sheet_key=getattr(args, "sheet_key", None),
        sheet_config=getattr(args, "sheet_config", None),
    )
    _run_practice_stages(practice_args, sections_optional_missing=True)


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    songs_default = os.path.join(os.path.expanduser("~"), "Music", "GuitarPipeline", "Songs")
    backups_default = os.path.join(os.path.expanduser("~"), "Music", "GuitarPipeline", "backups")

    q = sub.add_parser("lookup", help="Show the ToneAdapt rig for a community page")
    q.add_argument("url")

    q = sub.add_parser("search", help="Search Tone3000 captures")
    q.add_argument("query")
    q.add_argument("--limit", type=int, default=12)

    q = sub.add_parser("add", help="Create a song folder and download chosen captures")
    q.add_argument("artist_title")
    q.add_argument("--toneadapt", default="")
    q.add_argument("--pick", action="append", required=True)
    q.add_argument("--alt", action="append", default=[])
    q.add_argument("--songs-dir", default=songs_default)

    q = sub.add_parser("split", help="Submit audio or a URL to StemDeck and wait for done")
    q.add_argument("song")
    q.add_argument("--audio", help="Local audio file to upload to StemDeck")
    q.add_argument("--url", help="Audio URL for StemDeck to download")
    q.add_argument("--job", help="StemDeck job id (default: recorded in practice.json)")
    q.add_argument("--cancel", action="store_true", help="Cancel the recorded or named job on request")
    q.add_argument("--timeout", type=int, default=7200)
    q.add_argument("--poll", type=float, default=2.0)
    q.add_argument("--stemdeck", default=STEMDECK_URL)
    q.add_argument("--songs-dir", default=songs_default)
    q.add_argument("--dry-run", action="store_true")

    q = sub.add_parser("sections", help="Map sections.txt measures onto StemDeck bar boundaries")
    q.add_argument("song")
    q.add_argument("--table", default="sections.txt")
    q.add_argument("--from-sheet", action="store_true", help="Resolve the song's Cover row and read its map tab from Google Sheets")
    q.add_argument("--from-stemdeck", action="store_true", help="Read reviewed sections back from StemDeck and print Sheet rows")
    q.add_argument("--sheet", help="Spreadsheet id or URL (default: from sheet.json)")
    q.add_argument("--sheet-key", help="Service-account key file (default: from sheet.json)")
    q.add_argument("--sheet-config", help="Path to sheet.json (default: C:\\Users\\<you>\\Music\\GuitarPipeline\\sheet.json)")
    q.add_argument("--to-sheet", action="store_true", help="With --from-stemdeck, write blank map and Cover cells to the Sheet")
    q.add_argument("--exact", action="store_true", help="With --from-stemdeck, keep StemDeck seconds instead of snapping edges to bar starts")
    q.add_argument("--allow-auto", action="store_true", help="With --from-stemdeck, accept automatic sections without manual review")
    q.add_argument("--job")
    q.add_argument("--stemdeck", default=STEMDECK_URL)
    q.add_argument("--songs-dir", default=songs_default)
    q.add_argument("--dry-run", action="store_true")

    q = sub.add_parser("backing", help="Export and record a backing track without guitar")
    q.add_argument("song")
    q.add_argument("--job")
    q.add_argument("--omit", action="append", default=[], help="Extra stem to omit; repeatable (guitar is always omitted)")
    q.add_argument("--format", choices=("flac", "mp3"), default="flac")
    q.add_argument("--stemdeck", default=STEMDECK_URL)
    q.add_argument("--songs-dir", default=songs_default)
    q.add_argument("--dry-run", action="store_true")

    q = sub.add_parser("deploy", help="Upload song files, update its snapshot on the Pi-Stomp and mirror it to MOD Desktop")
    q.add_argument("song")
    q.add_argument("--nam", help="Amp capture .nam file (default: from pistomp.txt or practice.json)")
    q.add_argument("--backing", help="Backing file (default: the recorded backing in practice.json)")
    q.add_argument("--bundle-source", help="Local backup folder, .pedalboard folder, or bundle archive for the MOD Desktop mirror instead of the Pi-Stomp")
    q.add_argument("--pistomp", default=PISTOMP_URL)
    q.add_argument("--mod-url", default=DESKTOP_URL)
    q.add_argument("--mod-desktop-dir", default=DESKTOP_DEFAULT_DIR)
    q.add_argument("--mod-data-dir", help="Override MOD Desktop data folder")
    q.add_argument("--user-files", help="Override MOD Desktop user-files folder")
    q.add_argument("--pedalboards-dir", help="Override MOD Desktop user pedalboards folder")
    q.add_argument("--backups-dir", default=backups_default)
    q.add_argument("--songs-dir", default=songs_default)
    q.add_argument("--dry-run", action="store_true")

    q = sub.add_parser("desktop", help="Stage the song and Stage Backing board for MOD Desktop")
    q.add_argument("song")
    q.add_argument("--nam", help="Amp capture .nam file (default: from pistomp.txt or practice.json)")
    q.add_argument("--backing", help="Backing file (default: the recorded backing in practice.json)")
    q.add_argument("--bundle-source", help="Local backup folder, .pedalboard folder, or bundle archive instead of the Pi-Stomp")
    q.add_argument("--pistomp", default=PISTOMP_URL)
    q.add_argument("--mod-url", default=DESKTOP_URL)
    q.add_argument("--mod-desktop-dir", default=DESKTOP_DEFAULT_DIR)
    q.add_argument("--mod-data-dir", help="Override MOD Desktop data folder")
    q.add_argument("--user-files", help="Override MOD Desktop user-files folder")
    q.add_argument("--pedalboards-dir", help="Override MOD Desktop user pedalboards folder")
    q.add_argument("--songs-dir", default=songs_default)
    q.add_argument("--dry-run", action="store_true")

    q = sub.add_parser("desktop-rehearsal", help="Stage the song's Band Backing board for MOD Desktop when its plugins allow")
    q.add_argument("song")
    q.add_argument("--nam", help="Amp capture .nam file (default: from pistomp.txt or practice.json)")
    q.add_argument("--rehearsal-bundle-source", help="Local backup folder, .pedalboard folder, or bundle archive instead of the Pi-Stomp")
    q.add_argument("--rehearsal-bundle", help="Pi-Stomp bundle path to fetch (default: /home/pistomp/data/.pedalboards/Band_Backing.pedalboard)")
    q.add_argument("--pistomp", default=PISTOMP_URL)
    q.add_argument("--mod-url", default=DESKTOP_URL)
    q.add_argument("--mod-desktop-dir", default=DESKTOP_DEFAULT_DIR)
    q.add_argument("--mod-data-dir", help="Override MOD Desktop data folder")
    q.add_argument("--user-files", help="Override MOD Desktop user-files folder")
    q.add_argument("--pedalboards-dir", help="Override MOD Desktop user pedalboards folder")
    q.add_argument("--songs-dir", default=songs_default)

    q = sub.add_parser("section", help="Jump to a sections.json section or A/B loop with Audio File Plus")
    q.add_argument("song")
    q.add_argument("start_section", help="Section name from sections.json to jump to (or A/B loop start)")
    q.add_argument("end_section", nargs="?", help="Optional section name for the A/B loop end")
    q.add_argument("--sections", help="Path to sections.json (default: song folder's sections.json)")
    q.add_argument("--keep-loop-on-track", action="store_true", help="Set Audio File Plus keep_loop_on_track to 1")
    q.add_argument("--no-enable", action="store_true", help="Do not enable Audio File Plus playback (skip playhead motion check)")
    q.add_argument("--verify-seconds", type=float, default=1.5, help="Seconds to sample the playhead after setting the cue")
    q.add_argument("--pistomp", default=PISTOMP_URL)
    q.add_argument("--songs-dir", default=songs_default)
    q.add_argument("--dry-run", action="store_true")

    q = sub.add_parser("rehearsal", help="Build and deploy the Band Backing board on the Pi-Stomp and mirror it to MOD Desktop")
    q.add_argument("song")
    q.add_argument("--job", help="StemDeck job id (default: recorded in practice.json)")
    q.add_argument("--section", action="append", default=[], help="Section name from sections.json; omit to build every section in start order")
    q.add_argument("--sections", help="Path to sections.json (default: song folder's sections.json)")
    q.add_argument("--nam", help="Amp capture .nam file (default: from pistomp.txt or practice.json)")
    q.add_argument("--reuse-backup", help="Verified existing backup directory to record instead of creating a fresh backup before deploy")
    q.add_argument("--prune-old-uploads", action="store_true", help="Remove earlier rehearsal audio uploads for this song after the bundle verifies; run after live verification")
    q.add_argument("--prune-uploads-only", action="store_true", help="Remove earlier rehearsal audio uploads for this song without rebuilding or redeploying; run after live verification")
    q.add_argument("--cycler-bundle", help="Stem Cycler aarch64 bundle archive when not already installed")
    q.add_argument("--announcer-bundle", help="Stem Announcer aarch64 bundle archive when not already installed")
    q.add_argument("--rehearsal-bundle-source", help="Local backup folder, .pedalboard folder, or bundle archive for the MOD Desktop mirror instead of the Pi-Stomp")
    q.add_argument("--mod-url", default=DESKTOP_URL)
    q.add_argument("--mod-desktop-dir", default=DESKTOP_DEFAULT_DIR)
    q.add_argument("--mod-data-dir", help="Override MOD Desktop data folder")
    q.add_argument("--user-files", help="Override MOD Desktop user-files folder")
    q.add_argument("--pedalboards-dir", help="Override MOD Desktop user pedalboards folder")
    q.add_argument("--ffmpeg", help="ffmpeg executable for FLAC assembly")
    q.add_argument("--ffprobe", help="ffprobe executable for audio probes")
    q.add_argument("--rollback", action="store_true", help="Restore the previous current board recorded by the last deploy")
    q.add_argument("--rollback-board", help="Board bundle path to restore with --rollback")
    q.add_argument("--pistomp", default=PISTOMP_URL)
    q.add_argument("--backups-dir", default=backups_default)
    q.add_argument("--stemdeck", default=STEMDECK_URL)
    q.add_argument("--songs-dir", default=songs_default)
    q.add_argument("--dry-run", action="store_true")

    q = sub.add_parser("practice", help="Run split, sections, backing and deploy for one song")
    q.add_argument("song")
    q.add_argument("--audio")
    q.add_argument("--url")
    q.add_argument("--job")
    q.add_argument("--table", default="sections.txt")
    q.add_argument("--omit", action="append", default=[])
    q.add_argument("--format", choices=("flac", "mp3"), default="flac")
    q.add_argument("--nam")
    q.add_argument("--backing")
    q.add_argument("--pistomp", default=PISTOMP_URL)
    q.add_argument("--backups-dir", default=backups_default)
    q.add_argument("--skip-sections", action="store_true")
    q.add_argument("--stemdeck", default=STEMDECK_URL)
    q.add_argument("--songs-dir", default=songs_default)
    q.add_argument("--timeout", type=int, default=7200)
    q.add_argument("--poll", type=float, default=2.0)
    q.add_argument("--dry-run", action="store_true")

    q = sub.add_parser("youtube", help="Refresh cookies, import a YouTube URL and run the song workflow")
    q.add_argument("url", nargs="?", help="YouTube URL to import in StemDeck, or the song name with --from-sheet")
    q.add_argument("song", nargs="?", help='"Artist - Song" song name')
    q.add_argument("--from-sheet", action="store_true", help="Take the Source link and Cover values from Google Sheets")
    q.add_argument("--sheet", help="Spreadsheet id or URL (default: from sheet.json)")
    q.add_argument("--sheet-key", help="Service-account key file (default: from sheet.json)")
    q.add_argument("--sheet-config", help="Path to sheet.json")
    q.add_argument("--browser", default=DEFAULT_FIREFOX_PROFILE,
                   help='Browser profile for yt-dlp --cookies-from-browser (default: "firefox:Bret Mogilefsky")')
    q.add_argument("--cookies", help="Cookies file path (default: StemDeck cookies_file or C:\\StemDeck\\data\\cookies.txt)")
    q.add_argument("--table", help="Section table inside the song folder (default: sections.txt; skipped when absent)")
    q.add_argument("--job", help="StemDeck job id (default: recorded in practice.json)")
    q.add_argument("--omit", action="append", default=[], help="Extra stem to omit; repeatable (guitar is always omitted)")
    q.add_argument("--format", choices=("flac", "mp3"), default="flac")
    q.add_argument("--nam")
    q.add_argument("--backing")
    q.add_argument("--pistomp", default=PISTOMP_URL)
    q.add_argument("--backups-dir", default=backups_default)
    q.add_argument("--skip-sections", action="store_true")
    q.add_argument("--stemdeck", default=STEMDECK_URL)
    q.add_argument("--songs-dir", default=songs_default)
    q.add_argument("--timeout", type=int, default=7200)
    q.add_argument("--poll", type=float, default=2.0)
    q.add_argument("--dry-run", action="store_true")

    q = sub.add_parser("sync", help="Read the Cover tab, import new songs, refresh changed section maps and deploy missing Pi-Stomp stages")
    q.add_argument("--sheet", help="Spreadsheet id or URL (default: from sheet.json)")
    q.add_argument("--sheet-key", help="Service-account key file (default: from sheet.json)")
    q.add_argument("--sheet-config", help="Path to sheet.json")
    q.add_argument("--browser", default=DEFAULT_FIREFOX_PROFILE,
                   help='Browser profile for yt-dlp --cookies-from-browser (default: "firefox:Bret Mogilefsky")')
    q.add_argument("--cookies", help="Cookies file path for a new-song import")
    q.add_argument("--pistomp", default=PISTOMP_URL)
    q.add_argument("--backups-dir", default=backups_default)
    q.add_argument("--stemdeck", default=STEMDECK_URL)
    q.add_argument("--songs-dir", default=songs_default)
    q.add_argument("--timeout", type=int, default=7200)
    q.add_argument("--poll", type=float, default=2.0)
    q.add_argument("--dry-run", action="store_true")

    raw_argv = list(sys.argv[1:] if argv is None else argv)
    if raw_argv and re.match(r"^https?://", raw_argv[0], re.I):
        raw_argv = ["youtube"] + raw_argv
    args = p.parse_args(raw_argv)
    try:
        if args.cmd == "lookup":
            print_rig(toneadapt_lookup(args.url))
        elif args.cmd == "search":
            print_search(args.query, search_tones(args.query, args.limit))
        elif args.cmd == "add":
            add_song(args.artist_title, args.toneadapt, args.pick, args.alt, args.songs_dir)
        elif args.cmd == "split":
            cmd_split(args)
        elif args.cmd == "sections":
            cmd_sections(args)
        elif args.cmd == "backing":
            cmd_backing(args)
        elif args.cmd == "deploy":
            cmd_deploy(args)
        elif args.cmd == "section":
            cmd_section(args)
        elif args.cmd == "desktop":
            cmd_desktop(args)
        elif args.cmd == "desktop-rehearsal":
            cmd_desktop_rehearsal(args)
        elif args.cmd == "rehearsal":
            cmd_rehearsal(args)
        elif args.cmd == "practice":
            cmd_practice(args)
        elif args.cmd == "youtube":
            cmd_youtube(args)
        elif args.cmd == "sync":
            cmd_sync(args)
    except PipelineError as e:
        print("Error: %s" % e, file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
