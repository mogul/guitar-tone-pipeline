#!/usr/bin/env python3
"""Live Pi-Stomp checks for the Rehearsal Backing board.

Run after `guitar_pipeline.py rehearsal` has deployed the board. The script
reads the saved board, snapshots and practice.json record, injects footswitch B
MIDI CC 61 channel 14 values through the Pi-Stomp MIDI loopback, and samples
the live MOD-UI websocket ports. It restores the Pi-Stomp's MIDI device list and
current board when it finishes.
"""

import argparse
import json
import os
import sys
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import guitar_pipeline as gp

BITS = {
    "bass": 4,
    "drums": 2,
    "vocals": 1,
}
EXPECTED_STATES = [
    ("000", 0),
    ("111", 7),
    ("110", 6),
    ("101", 5),
    ("100", 4),
    ("011", 3),
    ("010", 2),
    ("001", 1),
    ("000", 0),
]
PLAYING_STATES = {
    0: "000", 7: "111", 6: "110", 5: "101", 4: "100", 3: "011", 2: "010", 1: "001",
}


def _expected_volumes(bits):
    # State 000 parks the cycler gates at 10 V, so every player reads Volume
    # 100 and is silenced by Enabled 0 (or bypass in the fallback CV mode).
    if bits == 0:
        return {"bass": 100.0, "drums": 100.0, "vocals": 100.0, "click": 100.0}
    return {
        "bass": 100.0 if bits & BITS["bass"] else 0.0,
        "drums": 100.0 if bits & BITS["drums"] else 0.0,
        "vocals": 100.0 if bits & BITS["vocals"] else 0.0,
        "click": 100.0,
    }


def _player_view(live):
    out = {}
    for name in ("drums", "bass", "vocals", "click"):
        p = live["players"][name]
        out[name] = {
            "enabled": p["ports"].get("enabled"),
            "bypass": p["ports"].get(":bypass"),
            "seek": p["ports"].get("seek"),
            "volume": p["ports"].get("volume"),
            "loop_start": p["ports"].get("loop_start"),
            "loop_end": p["ports"].get("loop_end"),
            "loop_mode": p["ports"].get("loop_mode"),
            "host_sync": p["ports"].get("host_sync"),
            "length": p["outputs"].get("length"),
            "position": p["outputs"].get("position"),
            "parameters": {k: v[1] if isinstance(v, (list, tuple)) else v for k, v in p["parameters"].items()},
        }
    return out


def _player_disabled(entry, cv_mode):
    if cv_mode == "bypass":
        val = entry.get("bypass")
        return val is not None and float(val) > 0.5
    val = entry.get("enabled")
    return val is not None and float(val) == 0.0


def _snapshot_id(base, opener, title):
    snaps = gp._json_request(opener, "GET", base + "/snapshot/list", timeout=20)
    matches = [(int(idx), name) for idx, name in snaps.items() if name == title]
    if len(matches) != 1:
        raise AssertionError("expected exactly one snapshot named %r, got %r" % (title, snaps))
    return matches[0][0]


def _load_snapshot(base, opener, title, settle=1.0):
    idx = _snapshot_id(base, opener, title)
    gp._json_request(opener, "GET", base + "/snapshot/load?id=%d" % idx, timeout=30)
    time.sleep(settle)


def _expected_snapshot_order(entries):
    whole = [e for e in entries if e.get("kind") == "whole"]
    sections = sorted(
        [e for e in entries if e.get("kind") == "section"],
        key=lambda e: (float(e["section"]["start"]), float(e["section"]["end"]),
                       e["snapshot_name"]))
    return [e["snapshot_name"] for e in whole + sections]


def _ordered_entries(entries):
    by_name = {e["snapshot_name"]: e for e in entries}
    return [by_name[name] for name in _expected_snapshot_order(entries)]


def _wait_condition(base, predicate, timeout=4.0, settle=0.35):
    deadline = time.time() + timeout
    live = None
    while time.time() < deadline:
        live = gp._read_rehearsal_live(base, settle=settle)
        if predicate(live):
            return live
        time.sleep(0.15)
    return live


_STATE_INDEX_BITS = [0, 7, 6, 5, 4, 3, 2, 1]


def _state_from_live(live, cv_mode="enabled"):
    view = _player_view(live)
    raw_state = ((live.get("cycler") or {}).get("outputs") or {}).get("state")
    if raw_state is not None:
        idx = int(round(float(raw_state)))
        if 0 <= idx < len(_STATE_INDEX_BITS):
            return _STATE_INDEX_BITS[idx], view
    if all(_player_disabled(view[name], cv_mode) for name in view):
        return 0, view
    bits = 0
    for name, bit in BITS.items():
        vol = view[name]["volume"]
        if vol is None:
            continue
        if abs(float(vol) - 100.0) <= 0.6:
            bits |= bit
    return bits, view


def _assert_player_state(live, bits, label, cv_mode="enabled"):
    view = _player_view(live)
    expected_vol = _expected_volumes(bits)
    problems = []
    for name in ("drums", "bass", "vocals", "click"):
        p = view[name]
        if cv_mode == "bypass":
            want_bypass = 1.0 if bits == 0 else 0.0
            if p["bypass"] is None or abs(float(p["bypass"]) - want_bypass) > 0.01:
                problems.append("%s bypass=%r expected %s (bypass CV fallback)" % (
                    name, p["bypass"], want_bypass))
        else:
            if p["enabled"] is None or float(p["enabled"]) != (0.0 if bits == 0 else 1.0):
                problems.append("%s enabled=%r expected %s" % (name, p["enabled"], 0 if bits == 0 else 1))
        if name == "click":
            want_seek = 100.0 if bits == 0 else 0.0
        else:
            # Stem Seek stays at 100% while parked and while playing; only the
            # pre-roll window drives it to 0%, so a released stem reads 100%.
            want_seek = 100.0
        if p["seek"] is None or abs(float(p["seek"]) - want_seek) > 0.5:
            problems.append("%s seek=%r expected %s" % (name, p["seek"], want_seek))
        if p["volume"] is None or abs(float(p["volume"]) - expected_vol[name]) > 0.6:
            problems.append("%s volume=%r expected %s" % (name, p["volume"], expected_vol[name]))
        if p["loop_mode"] is None or abs(float(p["loop_mode"]) - 1.0) > 0.01:
            problems.append("%s loop_mode=%r expected 1" % (name, p["loop_mode"]))
        if p["host_sync"] is None or abs(float(p["host_sync"])) > 0.01:
            problems.append("%s host_sync=%r expected 0" % (name, p["host_sync"]))
    if problems:
        raise AssertionError("%s state %s (%s CV): %s" % (
            label, PLAYING_STATES.get(bits, bits), cv_mode, "; ".join(problems)))
    return view


def _press(cc_value, host):
    gp._touchosc_midi_cc(host, cc_value, controller=61, channel=14)


def _read_section_live_settled(base, entry, cv_mode, timeout=3.0):
    """Read the section state until the fresh websocket reports its loop
    points, tag, snapshot token and pre-roll, since a new connection can
    initially show defaults before the loaded snapshot's param messages."""
    deadline = time.monotonic() + timeout
    last = None
    while True:
        live = gp._read_rehearsal_live(base, settle=0.25)
        last = live
        view = _player_view(live)
        bits, _view = _state_from_live(live, cv_mode)
        ok = bits == 6
        for name in ("drums", "bass", "vocals", "click"):
            want_start, want_end = _role_loop(entry, name)
            got_start = view[name]["loop_start"]
            got_end = view[name]["loop_end"]
            if (got_start is None or got_end is None
                    or abs(float(got_start) - want_start) > 0.005
                    or abs(float(got_end) - want_end) > 0.005):
                ok = False
        tag = live["cycler"]["ports"].get("tag")
        if entry.get("tag") is not None:
            if tag is None or abs(float(tag) - float(entry["tag"])) > 0.001:
                ok = False
        snapshot = live["cycler"]["ports"].get("snapshot")
        want_snapshot = float(entry.get("snapshot_token") or 0)
        if snapshot is None or abs(float(snapshot) - want_snapshot) > 0.01:
            ok = False
        pre_roll = live["cycler"]["ports"].get("pre_roll")
        if entry.get("pre_roll_seconds") is not None:
            if pre_roll is None or abs(float(pre_roll) - float(entry["pre_roll_seconds"])) > 0.0005:
                ok = False
        if ok or time.monotonic() >= deadline:
            return last
        time.sleep(0.2)


def _press_to_state(base, host, want_bits, cv_mode="enabled", timeout=6.0, attempts=3):
    """Press footswitch B to reach want_bits, alternating the CC level.

    The TouchOSC bridge sends UDP and MOD-UI snapshots store the Next port
    level, so choose the opposite level when retrying: either a high or low
    edge advances the cycler once, while repeating the held level does not.
    """
    last = None
    for _ in range(attempts):
        current = gp._read_rehearsal_live(base, settle=0.25)
        next_value = current["cycler"]["ports"].get("next")
        cc = 127 if next_value is None or float(next_value) < 0.5 else 0
        _press(cc, host)
        last = _wait_playing_state(base, want_bits, cv_mode, timeout=timeout)
        if _state_from_live(last, cv_mode)[0] == want_bits:
            return last
    return last


def _stems_released(live, cv_mode="enabled"):
    view = _player_view(live)
    for name in ("drums", "bass", "vocals"):
        if cv_mode == "bypass":
            val = view[name]["bypass"]
            if val is None or abs(float(val)) > 0.01:
                return False
        else:
            val = view[name]["enabled"]
            if val is None or float(val) != 1.0:
                return False
    return True


def _playing_state(live, bits, cv_mode="enabled"):
    got, _view = _state_from_live(live, cv_mode)
    if got != bits:
        return False
    if bits != 0 and not _stems_released(live, cv_mode):
        return False
    return True


def _wait_playing_state(base, bits, cv_mode="enabled", timeout=6.0):
    return _wait_condition(
        base, lambda l: _playing_state(l, bits, cv_mode), timeout=timeout)


def _set_cycler_param(base, sym, value):
    hostname, port = gp._ui_host_port(base)
    sender = gp._WebSocket(hostname, port)
    time.sleep(0.3)
    observer = gp._WebSocket(hostname, port)
    time.sleep(0.4)
    try:
        gp._modui_param_set(sender, observer, gp.STEM_CYCLER_INSTANCE + "/" + sym, value)
        time.sleep(0.35)
    finally:
        try:
            observer.close()
        finally:
            sender.close()


def _ensure_board(base, opener, deploy, load=True):
    status, _, cur = gp._request(opener, "GET", base + "/pedalboard/current", timeout=20)
    current_before = cur.decode("utf-8", "replace").strip() if status == 200 else ""
    boards = gp._json_request(opener, "GET", base + "/pedalboard/list", timeout=30)
    board = next((b for b in boards if b.get("title") == gp.REHEARSAL_BOARD_TITLE), None)
    if not board:
        raise AssertionError("Rehearsal Backing board is not listed on the Pi-Stomp")
    if board.get("broken"):
        raise AssertionError("Rehearsal Backing board is marked broken")
    bundle = board.get("bundle")
    if deploy.get("bundle") and os.path.basename(deploy["bundle"]) != os.path.basename(bundle or ""):
        raise AssertionError("listed board bundle %r does not match practice.json %r" % (bundle, deploy["bundle"]))
    if load and current_before != bundle:
        gp._load_board(base, bundle, opener)
        time.sleep(1.0)
    return bundle, current_before


def _entry_for(state, key):
    sets = (state.get("rehearsal") or {}).get("sets") or {}
    if key not in sets:
        raise AssertionError("practice.json lacks rehearsal set %r (have %s)" % (key, ", ".join(sets)))
    return sets[key]


def _wait_rehearsal_ready(base, timeout=30.0):
    # Right after a reboot mod-ui can still be filling its websocket state, so
    # wait for the cycler tag and player ports before judging the mix.
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = gp._read_rehearsal_live(base, settle=0.3)
        if last.get("cycler", {}).get("ports", {}).get("tag") is not None:
            view = _player_view(last)
            if all(view[n]["enabled"] is not None and view[n]["seek"] is not None
                   and view[n]["volume"] is not None for n in view):
                return last
        time.sleep(0.4)
    return last


def _go_to_whole_zero(base, opener, title, song_tag, cv_mode="enabled"):
    """Load a snapshot and, when the one-tag-per-song mix is preserved, reset
    the live mix to 000 with a tag round-trip so each mode starts predictably."""
    _load_snapshot(base, opener, title)
    live = _wait_rehearsal_ready(base)
    bits, _view = _state_from_live(live, cv_mode)
    if bits != 0:
        other = int(song_tag) % 127 + 1
        current_tag = live["cycler"]["ports"].get("tag")
        if current_tag is not None and int(round(float(current_tag))) == other:
            other = other % 127 + 1
        _set_cycler_param(base, "tag", float(other))
        live = _wait_condition(base, lambda l: _state_from_live(l, cv_mode)[0] == 0, timeout=3.0)
        if _state_from_live(live, cv_mode)[0] != 0:
            raise AssertionError("tag change did not reset state to 000: %r" % (
                _state_from_live(live, cv_mode)[0],))
        _load_snapshot(base, opener, title)
        live = _wait_condition(base, lambda l: _state_from_live(l, cv_mode)[0] == 0, timeout=3.0)
    bits, _view = _state_from_live(live, cv_mode)
    if bits != 0:
        raise AssertionError("could not reset whole song to state 000: got %s" % PLAYING_STATES.get(bits, bits))
    live_tag = live["cycler"]["ports"].get("tag")
    if live_tag is None or int(round(float(live_tag))) != int(song_tag):
        raise AssertionError("live cycler tag after whole snapshot load is %r, expected %r" % (
            live_tag, song_tag))
    return live


def _snapshot_title_for_section(state, section_name):
    for entry in ((state.get("rehearsal") or {}).get("sets") or {}).values():
        if entry.get("kind") == "section" and (entry.get("section") or {}).get("name") == section_name:
            return entry["snapshot_name"], entry
    raise AssertionError("no section set for %r in practice.json" % section_name)


def check_board(base, opener, state, expect_after_rollback=False):
    rehearsal = state.get("rehearsal") or {}
    deploy = rehearsal.get("deploy") or {}
    if not deploy:
        raise AssertionError("practice.json has no rehearsal deploy record")
    boards = gp._json_request(opener, "GET", base + "/pedalboard/list", timeout=30)
    board = next((b for b in boards if b.get("title") == gp.REHEARSAL_BOARD_TITLE), None)
    if not board or board.get("broken"):
        raise AssertionError("Rehearsal Backing board missing or broken: %r" % (board,))
    bundle = board["bundle"]
    if os.path.basename(deploy.get("bundle", "")) != os.path.basename(bundle):
        raise AssertionError("board bundle %r differs from practice.json %r" % (bundle, deploy.get("bundle")))
    entries = _ordered_entries(list((rehearsal.get("sets") or {}).values()))
    if "whole" not in set(e.get("key") for e in entries):
        raise AssertionError("practice.json lacks the whole-song rehearsal set")
    expected_names = _expected_snapshot_order(entries)
    if len(expected_names) != len(entries):
        raise AssertionError("practice.json has duplicate or unknown rehearsal snapshot names: %r" % (
            [e.get("snapshot_name") for e in entries],))
    for entry in entries:
        if not entry.get("song"):
            continue
        section_name = (entry.get("section") or {}).get("name") if entry.get("kind") == "section" else None
        want = gp._rehearsal_snapshot_name(entry["song"], section_name)
        if entry["snapshot_name"] != want:
            raise AssertionError("practice.json snapshot name %r is not section-first %r" % (
                entry["snapshot_name"], want))
    tags = {e.get("tag") for e in entries}
    if len(tags) != 1 or None in tags:
        raise AssertionError("practice.json snapshots do not share one per-song tag: %r" % (tags,))
    expected_set = set(expected_names)
    live_by_id = {}
    if not expect_after_rollback:
        # /snapshot/list describes the current board; after rollback the previous
        # board is current, so the practice.json names checked above stand for it.
        snapshots_live = gp._json_request(opener, "GET", base + "/snapshot/list", timeout=20)
        live_by_id = {int(idx): name for idx, name in snapshots_live.items()}
        live_names = [live_by_id[idx] for idx in sorted(live_by_id)]
        if "Default" in live_names:
            raise AssertionError("live snapshot list still has Default: %r" % (live_by_id,))
        for entry in entries:
            if entry.get("song"):
                for idx, name in live_by_id.items():
                    if gp._rehearsal_song_snapshot(name, entry["song"]) and name not in expected_names:
                        raise AssertionError("live snapshot list still has old-format snapshot %r" % name)
        present_live = [name for name in live_names if name in expected_set]
        if present_live != expected_names:
            raise AssertionError("live snapshot list is %r, expected current song snapshots %r" % (
                live_names, expected_names))
    backup = deploy.get("backup") or {}
    manifest_path = backup.get("manifest")
    if not manifest_path or not os.path.isfile(manifest_path):
        raise AssertionError("recorded backup manifest is missing: %r" % (manifest_path,))
    with open(manifest_path, "r", encoding="utf-8") as fh:
        manifest = json.load(fh)
    if manifest.get("restore_archive", {}).get("sha256") != backup.get("archive_sha256"):
        raise AssertionError("backup archive sha256 does not match its manifest")
    verified = None
    if not expect_after_rollback:
        # pack_bundle does not complete while another board is current; rollback
        # leaves the previous board current, so only the board mode verifies it.
        nam_target = deploy.get("nam_target")
        if not nam_target:
            raise AssertionError("practice.json deploy lacks nam_target")
        levels = rehearsal.get("nam_levels") or deploy.get("nam_levels") or {"input_level": 0.0, "output_level": 0.0}
        cv_mode = deploy.get("cv_mode") or "enabled"
        verified = gp._verify_rehearsal_bundle(base, bundle, entries, nam_target, levels, opener, cv_mode=cv_mode)
        if verified.get("current_snapshot") != 0:
            raise AssertionError("saved board current snapshot is %r, expected 0" % (
                verified.get("current_snapshot"),))
        packed_names = verified.get("snapshot_names") or []
        present_packed = [name for name in packed_names if name in expected_set]
        if present_packed != expected_names:
            raise AssertionError("packed snapshot names %r != ordered expected %r" % (
                packed_names, expected_names))
    out = {
        "board": {"title": board["title"], "bundle": bundle, "broken": board.get("broken")},
        "verification": verified,
        "snapshot_list": {str(idx): live_by_id[idx] for idx in sorted(live_by_id)} if live_by_id else {},
        "expected_snapshot_order": expected_names,
        "shared_tag": list(tags)[0],
        "backup": {"dir": backup.get("dir"), "archive_sha256": backup.get("archive_sha256"),
                   "boards": backup.get("boards")},
        "snapshots_in_practice": {e["key"]: {"name": e["snapshot_name"], "tag": e.get("tag"),
                                             "loops": {n: list(gp._rehearsal_role_loop(e, n))
                                                       for n in ("drums", "bass", "vocals", "click")},
                                             "frames": {n: gp._rehearsal_role_frames(e, n)
                                                        for n in ("drums", "bass", "vocals", "click")},
                                             "pre_roll_seconds": gp._rehearsal_entry_pre_roll(e)} for e in entries},
    }
    if expect_after_rollback:
        current = gp._request(opener, "GET", base + "/pedalboard/current", timeout=20)[2]
        current = current.decode("utf-8", "replace").strip()
        want = deploy.get("current_before")
        if not want or deploy.get("rolled_back_board") != want:
            raise AssertionError("practice.json does not record a rollback to %r: %r" % (
                want, deploy.get("rolled_back_board")))
        if current != want:
            raise AssertionError("current board after rollback is %r, expected %r" % (current, want))
        out["rollback"] = {"restored_board": current, "rolled_back_utc": deploy.get("rolled_back_utc")}
    return out


def eight_states(base, opener, state, host, cv_mode="enabled"):
    rehearsal = state.get("rehearsal") or {}
    deploy = rehearsal.get("deploy") or {}
    whole = _entry_for(state, "whole")
    original_devs, devices, changed = gp._enable_touchosc_midi(base, opener)
    try:
        live = _go_to_whole_zero(base, opener, whole["snapshot_name"], whole["tag"], cv_mode)
        bits, view = _state_from_live(live, cv_mode)
        _assert_player_state(live, 0, "initial", cv_mode)
        readings = [{
            "press": 0, "cc": None, "state": "000", "bits": 0,
            "tag": live["cycler"]["ports"].get("tag"),
            "cycler_ports": dict(live["cycler"]["ports"]),
            "cycler_outputs": dict(live["cycler"]["outputs"]),
            "players": {n: {"enabled": view[n]["enabled"], "bypass": view[n]["bypass"],
                             "seek": view[n]["seek"], "volume": view[n]["volume"]} for n in view},
        }]
        expected_sequence = [0, 7, 6, 5, 4, 3, 2, 1, 0]
        last_live = live
        for index, want_bits in enumerate(expected_sequence[1:], start=1):
            cc = 127 if index % 2 == 1 else 0
            _press(cc, host)
            last_live = _wait_condition(
                base, lambda l, want=want_bits: _playing_state(l, want, cv_mode), timeout=6.0)
            bits, view = _state_from_live(last_live, cv_mode)
            _assert_player_state(last_live, want_bits, "press %d" % index, cv_mode)
            if bits != want_bits:
                raise AssertionError("press %d (CC %d): expected %s, got %s" % (
                    index, cc, PLAYING_STATES[want_bits], PLAYING_STATES.get(bits, bits)))
            readings.append({
                "press": index, "cc": cc, "state": PLAYING_STATES[bits], "bits": bits,
                "tag": last_live["cycler"]["ports"].get("tag"),
                "cycler_ports": dict(last_live["cycler"]["ports"]),
                "cycler_outputs": dict(last_live["cycler"]["outputs"]),
                "players": {n: {"enabled": view[n]["enabled"], "bypass": view[n]["bypass"],
                                 "seek": view[n]["seek"], "volume": view[n]["volume"]} for n in view},
            })
        observed = [r["state"] for r in readings]
        self_expected = [label for label, _bits in EXPECTED_STATES]
        if observed != self_expected:
            raise AssertionError("state sequence %r != expected %r" % (observed, self_expected))
        if readings[0]["tag"] != whole.get("tag"):
            raise AssertionError("cycler tag after snapshot load is %r, expected %r" % (
                readings[0]["tag"], whole.get("tag")))
        return {
            "snapshot": whole["snapshot_name"],
            "snapshot_index": _snapshot_id(base, opener, whole["snapshot_name"]),
            "expected_tag": whole.get("tag"),
            "cv_mode": cv_mode,
            "sequence": observed,
            "presses": len(expected_sequence) - 1,
            "readings": readings,
            "initial_cycler": readings[0]["cycler_ports"],
        }
    finally:
        gp._restore_touchosc_midi(base, opener, original_devs, devices, changed)


_SAMPLE_WS = None


def _sample_players(base, settle=0.35):
    # Fresh websocket reads can return per-plugin cached outputs that are
    # several update steps apart; one persistent stream avoids those stale
    # initial values.
    global _SAMPLE_WS
    if _SAMPLE_WS is None:
        host, port = gp._ui_host_port(base)
        _SAMPLE_WS = gp._WebSocket(host, port)
        time.sleep(max(0.5, settle))
    else:
        time.sleep(settle)
    msgs = list(_SAMPLE_WS.messages)
    live = gp._parse_rehearsal_state(msgs)
    view = _player_view(live)
    lengths = {n: view[n]["length"] for n in view}
    positions = {n: view[n]["position"] for n in view}
    # Take positions from the last complete monitor batch: a sample cut in the
    # middle of a batch would compare one player's new position with another's
    # older cached value.
    inst_to_name = dict((inst, role) for role, inst in gp.REHEARSAL_PLAYERS)
    batch = {}
    last_batch = None
    for msg in msgs[-512:]:
        parsed = gp._parse_output_message(msg)
        if not parsed or parsed[1] != "position":
            continue
        name = inst_to_name.get(parsed[0])
        if name is None:
            continue
        if name in batch:
            batch = {}
        batch[name] = parsed[2]
        if len(batch) == len(inst_to_name):
            last_batch = dict(batch)
    if last_batch and len(last_batch) == len(positions):
        positions = {n: last_batch[n] for n in positions}
    loops = {n: (view[n]["loop_start"], view[n]["loop_end"]) for n in view}
    vols = {n: view[n]["volume"] for n in view}
    enabled = {n: view[n]["enabled"] for n in view}
    bypass = {n: view[n]["bypass"] for n in view}
    seek = {n: view[n]["seek"] for n in view}
    return {"monotonic": time.monotonic(), "lengths": lengths, "positions": positions,
            "loops": loops, "volumes": vols, "enabled": enabled, "bypass": bypass,
            "seek": seek,
            "parameters": {n: dict(view[n]["parameters"]) for n in view},
            "tag": live["cycler"]["ports"].get("tag"),
            "cycler_ports": dict(live["cycler"]["ports"])}


def _role_frames(entry, role):
    return gp._rehearsal_role_frames(entry, role)


def _role_loop(entry, role):
    return gp._rehearsal_role_loop(entry, role)


def _frame_spread(sample, entry):
    positions = sample["positions"]
    if any(positions[n] is None for n in positions):
        return None
    # Map each player position onto frames from the section music start so
    # the click file's pre-roll and the full stems' offsets compare directly.
    pre_roll = float(entry.get("pre_roll_frames") or 0)
    music_start = float(entry.get("music_start_frame") or 0)
    frames = {}
    for name in positions:
        if name == "click":
            total = float(_role_frames(entry, "click"))
            frames[name] = positions[name] / 100.0 * total - pre_roll
        else:
            total = float(_role_frames(entry, name))
            frames[name] = positions[name] / 100.0 * total - music_start
    return {"frames": {n: round(v, 2) for n, v in frames.items()},
            "spread_frames": round(max(frames.values()) - min(frames.values()), 2)}


def _spread_report(samples, limit):
    """Check player spread across samples, ignoring one self-correcting spike.

    MOD-UI reports each plugin's position on its own feedback cycle, so one
    sample can pair one player's new position with another's previous tick
    while playback stays in sync. A spike with a within-limit sample on both
    sides is a monitor-feedback artifact; drift or an edge spike fails.
    """
    values = []
    for sample in samples:
        spread = sample.get("spread") if isinstance(sample, dict) else None
        if isinstance(spread, dict):
            spread = spread.get("spread_frames")
        values.append(spread)
    isolated_indexes = set()
    isolated = []
    sustained = []
    for index, value in enumerate(values):
        if value is None or value <= limit:
            continue
        prev_ok = index > 0 and values[index - 1] is not None and values[index - 1] <= limit
        next_ok = index + 1 < len(values) and values[index + 1] is not None and values[index + 1] <= limit
        if prev_ok and next_ok:
            isolated_indexes.add(index)
            isolated.append(value)
        else:
            sustained.append(value)
    kept = [value for index, value in enumerate(values)
            if value is not None and index not in isolated_indexes]
    max_valid = max(kept) if kept else None
    max_sample = max([value for value in values if value is not None], default=None)
    return {
        "ok": max_valid is not None and max_valid <= limit and not sustained,
        "max_spread_frames": max_valid,
        "max_sample_spread_frames": max_sample,
        "isolated_spike_frames": isolated,
        "sustained_spread_frames": sustained,
    }


def _check_player_loops(sample, entry, label):
    loops = sample["loops"]
    for name in ("drums", "bass", "vocals", "click"):
        want = _role_loop(entry, name)
        got = loops.get(name)
        if got is None or got[0] is None or got[1] is None:
            raise AssertionError("%s %s loop points missing: %r" % (label, name, got))
        if abs(float(got[0]) - want[0]) > 0.01 or abs(float(got[1]) - want[1]) > 0.01:
            raise AssertionError("%s %s loop points %r differ from record %.9f-%.9f" % (
                label, name, got, want[0], want[1]))


def _check_player_lengths(lengths, entry, label):
    rate = float(entry.get("sample_rate") or 44100.0)
    for name in ("drums", "bass", "vocals", "click"):
        want = _role_frames(entry, name) / rate
        got = lengths.get(name)
        if got is None or abs(float(got) - want) > 0.05:
            raise AssertionError("%s %s length %r differs from record %.4f s" % (
                label, name, got, want))


def pre_roll_start(base, opener, state, host, cv_mode="enabled"):
    whole = _entry_for(state, "whole")
    pre_roll_seconds = float(whole.get("pre_roll_seconds") or 0.0)
    if pre_roll_seconds <= 0.3:
        raise AssertionError("whole set pre-roll %.4f s is too short to sample" % pre_roll_seconds)
    original_devs, devices, changed = gp._enable_touchosc_midi(base, opener)
    try:
        _go_to_whole_zero(base, opener, whole["snapshot_name"], whole["tag"], cv_mode)
        parked = _sample_players(base)
        if parked["enabled"]["drums"] != 0.0 or parked["enabled"]["click"] != 0.0:
            raise AssertionError("parked players still enabled: %r" % (parked["enabled"],))
        start = time.monotonic()
        _press(127, host)
        pre_roll_samples = []
        released = None
        deadline = time.monotonic() + pre_roll_seconds + 5.0
        while time.monotonic() < deadline:
            # Give the first post-press sample enough time for a fresh
            # monitor batch; the persistent websocket can still hold the
            # previous playback's last position for a few frames.
            sample = _sample_players(base, settle=0.6 if not pre_roll_samples else 0.12)
            sample["elapsed"] = round(time.monotonic() - start, 3)
            sample["spread"] = _frame_spread(sample, whole)
            click_on = sample["enabled"]["click"] == 1.0
            stems_off = all(sample["enabled"][n] == 0.0 for n in ("drums", "bass", "vocals"))
            stems_on = all(sample["enabled"][n] == 1.0 for n in ("drums", "bass", "vocals"))
            if click_on and stems_off:
                if sample["positions"]["click"] is None:
                    raise AssertionError("click position missing during pre-roll")
                # Stems stay disabled during the pre-roll; their reported
                # position can briefly hold the prior playback value until
                # Audio File Plus applies Seek 0, so verify only the gate here.
                pre_roll_samples.append(sample)
            elif stems_on and click_on:
                released = sample
                break
            if time.monotonic() > deadline:
                break
        if len(pre_roll_samples) < 2:
            raise AssertionError("observed fewer than two pre-roll samples: %r" % (
                [(s["elapsed"], s["enabled"], s["positions"]) for s in pre_roll_samples],))
        if pre_roll_samples[0]["elapsed"] > max(0.8, pre_roll_seconds * 0.5):
            raise AssertionError("pre-roll click did not start promptly: first click sample at %.2f s" % (
                pre_roll_samples[0]["elapsed"],))
        if released is None:
            raise AssertionError("stems did not release within %.1f s of the press" % (
                pre_roll_seconds + 5.0,))
        if cv_mode == "bypass":
            for name in ("drums", "bass", "vocals", "click"):
                if released["bypass"].get(name) is None or abs(float(released["bypass"][name])) > 0.01:
                    raise AssertionError("pre-roll release %s bypass=%r" % (
                        name, released["bypass"].get(name)))
        else:
            for name in ("drums", "bass", "vocals", "click"):
                if released["enabled"].get(name) is None or float(released["enabled"][name]) != 1.0:
                    raise AssertionError("pre-roll release %s enabled=%r" % (
                        name, released["enabled"].get(name)))
        for name in ("drums", "bass", "vocals"):
            if released["seek"].get(name) is None or abs(float(released["seek"][name]) - 100.0) > 0.5:
                raise AssertionError("pre-roll release %s seek=%r expected 100" % (
                    name, released["seek"].get(name)))
            vol = (released.get("volumes") or {}).get(name)
            if vol is None or abs(float(vol) - 100.0) > 0.6:
                raise AssertionError("pre-roll release %s volume=%r expected 100" % (name, vol))
        if released["seek"].get("click") is None or abs(float(released["seek"]["click"])) > 0.5:
            raise AssertionError("pre-roll release click seek=%r expected 0" % released["seek"].get("click"))
        if released["elapsed"] < pre_roll_seconds - 0.4:
            raise AssertionError("stems released at %.3f s, before pre-roll %.3f s" % (
                released["elapsed"], pre_roll_seconds))
        for name in ("drums", "bass", "vocals"):
            if cv_mode == "bypass":
                val = parked["bypass"].get(name)
                released_parked = val is None or abs(float(val)) <= 0.01
            else:
                val = parked["enabled"].get(name)
                released_parked = val is not None and float(val) == 1.0
            if released_parked:
                raise AssertionError("parked stem %s reads released: %r" % (name, val))
        time.sleep(0.5)
        after = _sample_players(base)
        after["spread"] = _frame_spread(after, whole)
        if after["positions"]["drums"] is None or released["positions"]["drums"] is None:
            raise AssertionError("stem positions missing after release")
        if after["positions"]["drums"] <= released["positions"]["drums"]:
            raise AssertionError("released stems did not advance after pre-roll: %r -> %r" % (
                released["positions"].get("drums"), after["positions"].get("drums")))
        return {
            "snapshot": whole["snapshot_name"],
            "pre_roll_seconds": pre_roll_seconds,
            "pre_roll_frames": int(whole.get("pre_roll_frames") or 0),
            "parked": {"enabled": parked["enabled"], "positions": parked["positions"]},
            "pre_roll_samples": [
                {"elapsed": s["elapsed"], "enabled": s["enabled"], "seek": s["seek"],
                 "positions": s["positions"], "spread": s["spread"]}
                for s in pre_roll_samples
            ],
            "released": {"elapsed": released["elapsed"], "enabled": released["enabled"],
                         "seek": released["seek"], "positions": released["positions"]},
            "after": {"positions": after["positions"], "spread": after["spread"]},
            "post_release_spread_frames": max(
                released["spread"]["spread_frames"], after["spread"]["spread_frames"]),
        }
    finally:
        gp._restore_touchosc_midi(base, opener, original_devs, devices, changed)


def sync_wraps(base, opener, state, host, timeout=230.0, cv_mode="enabled"):
    whole = _entry_for(state, "whole")
    loop_start = _role_loop(whole, "drums")[0]
    loop_end = _role_loop(whole, "drums")[1]
    original_devs, devices, changed = gp._enable_touchosc_midi(base, opener)
    try:
        _go_to_whole_zero(base, opener, whole["snapshot_name"], whole["tag"], cv_mode)
        # First press moves 000 -> 111; the click plays the pre-roll before
        # the three full stems release at the section loop start.
        _press(127, host)
        live = _wait_playing_state(base, 7, cv_mode, timeout=6.0)
        _assert_player_state(live, 7, "sync start", cv_mode)
        time.sleep(1.0)

        samples = []
        mute_samples = []
        all_samples = []
        start = time.monotonic()
        muted = False
        mute_done = False
        wrap_seen = None
        while time.monotonic() - start < timeout:
            sample = _sample_players(base)
            sample["elapsed"] = round(time.monotonic() - start, 3)
            sample["spread"] = _frame_spread(sample, whole)
            all_samples.append(sample)
            if muted:
                mute_samples.append(sample)
            else:
                samples.append(sample)
            pos = sample["positions"]
            if any(v is None for v in pos.values()):
                time.sleep(0.4)
                continue
            # Mute test in state 110 once shortly after starting, then keep playing.
            if not mute_done and sample["elapsed"] >= 3.0 and wrap_seen is None:
                _press(0, host)
                live_m = _wait_condition(
                    base, lambda l: _playing_state(l, 6, cv_mode)
                    and _player_view(l)["vocals"]["volume"] == 0.0, timeout=3.0)
                _assert_player_state(live_m, 6, "sync mute", cv_mode)
                muted = True
                mute_done = True
                time.sleep(0.3)
                continue
            if muted:
                # After two muted-state samples move on to 101 so the rest of the
                # run keeps playing with all players advancing.
                if len(mute_samples) >= 3:
                    _press(127, host)
                    live_r = _wait_condition(
                        base, lambda l: _playing_state(l, 5, cv_mode)
                        and _player_view(l)["vocals"]["volume"] == 100.0
                        and _player_view(l)["drums"]["volume"] == 0.0, timeout=3.0)
                    _assert_player_state(live_r, 5, "sync resume", cv_mode)
                    muted = False
            # Detect the loop wrap: position falls by more than half the track.
            prev = samples[-2] if len(samples) >= 2 else None
            if wrap_seen is None and prev is not None:
                drops = {}
                for name in pos:
                    before = prev["positions"].get(name)
                    if before is not None and pos[name] < before - 0.2:
                        drops[name] = {"before": before, "after": pos[name]}
                if drops:
                    wrap_seen = {"elapsed": sample["elapsed"], "drops": drops, "sample": sample}
                    post = []
                    for _ in range(4):
                        time.sleep(0.7)
                        post.append(_sample_players(base))
                    wrap_seen["after_samples"] = post
                    break
            time.sleep(0.8)

        if wrap_seen is None:
            raise AssertionError("no loop wrap observed in %.1f s; last positions %r" % (
                timeout, samples[-1]["positions"] if samples else None))
        _check_player_loops(samples[0], whole, "whole")
        lengths = samples[0]["lengths"]
        _check_player_lengths(lengths, whole, "whole")
        # Every player wraps in the same sample interval and lands near its
        # own loop start: click pre-roll for click, section start for stems.
        drop_names = sorted(wrap_seen["drops"])
        if drop_names != ["bass", "click", "drums", "vocals"]:
            raise AssertionError("only some players wrapped: %r" % drop_names)
        after = wrap_seen["sample"]["positions"]
        for name, value in after.items():
            want_start = _role_loop(whole, name)[0]
            if not (want_start - 2.0 <= value <= want_start + 30.0):
                raise AssertionError("post-wrap %s position %.4f%% is not near loop start %.9f%% (returned into count-in)" % (
                    name, value, want_start))
        # Muted vocals still advance in step with the other players.
        if len(mute_samples) < 2:
            raise AssertionError("not enough muted-state samples: %d" % len(mute_samples))
        for name in ("vocals", "drums", "bass", "click"):
            if abs(mute_samples[-1]["volumes"][name] - (0.0 if name == "vocals" else 100.0)) > 0.6:
                raise AssertionError("muted-state volumes wrong: %r" % (mute_samples[-1]["volumes"],))
        deltas = {}
        for name in ("vocals", "drums", "bass", "click"):
            a = mute_samples[0]["positions"].get(name)
            b = mute_samples[-1]["positions"].get(name)
            deltas[name] = None if a is None or b is None else round(b - a, 5)
        if any(v is None or v <= 0.0 for v in deltas.values()):
            raise AssertionError("all players should advance while vocals is muted: %r" % deltas)
        after_samples = wrap_seen["after_samples"]
        for s in after_samples:
            s["spread"] = _frame_spread(s, whole)
        spread_report = _spread_report(all_samples + after_samples, 4410.0)
        max_spread = spread_report["max_spread_frames"]
        if not spread_report["ok"]:
            raise AssertionError(
                "player positions drifted apart: sustained %r over 4410 frames (isolated spikes %r)" % (
                    spread_report["sustained_spread_frames"], spread_report["isolated_spike_frames"]))
        return {
            "snapshot": whole["snapshot_name"],
            "stem_frames": int(whole.get("stem_frames") or 0),
            "click_frames": int(whole.get("click_frames") or 0),
            "pre_roll_seconds": float(whole.get("pre_roll_seconds") or 0.0),
            "expected_lengths_seconds": {
                n: round(_role_frames(whole, n) / float(whole["sample_rate"]), 6)
                for n in ("drums", "bass", "vocals", "click")},
            "observed_lengths": lengths,
            "loop_start_percent": loop_start,
            "loop_end_percent": loop_end,
            "loops": {n: list(_role_loop(whole, n)) for n in ("drums", "bass", "vocals", "click")},
            "observed_loops": samples[0]["loops"],
            "sample_count": len(samples),
            "samples": [
                {"elapsed": s["elapsed"], "positions": s["positions"], "volumes": s["volumes"],
                 "enabled": s["enabled"], "spread": s["spread"]}
                for s in samples
            ],
            "mute_samples": [
                {"elapsed": s["elapsed"], "positions": s["positions"], "volumes": s["volumes"],
                 "spread": s["spread"]}
                for s in mute_samples
            ],
            "mute_deltas_percent": deltas,
            "wrap": {
                "elapsed": wrap_seen["elapsed"],
                "drops": wrap_seen["drops"],
                "after_positions": after,
                "after_samples": [
                    {"positions": s["positions"], "spread": s["spread"], "volumes": s["volumes"]}
                    for s in after_samples
                ],
            },
            "max_spread_frames": max_spread,
            "max_sample_spread_frames": spread_report["max_sample_spread_frames"],
            "isolated_spike_frames": spread_report["isolated_spike_frames"],
        }
    finally:
        gp._restore_touchosc_midi(base, opener, original_devs, devices, changed)


def section_pick(base, opener, state, host, section_name, timeout=22.0, cv_mode="enabled"):
    title, entry = _snapshot_title_for_section(state, section_name)
    whole = _entry_for(state, "whole")
    section = entry["section"]
    loop_start = _role_loop(entry, "drums")[0]
    loop_end = _role_loop(entry, "drums")[1]
    targets = entry.get("targets") or {}
    song_tag = entry.get("tag")
    if song_tag is None or whole.get("tag") != song_tag:
        raise AssertionError("section tag %r is not the song tag %r" % (song_tag, whole.get("tag")))
    original_devs, devices, changed = gp._enable_touchosc_midi(base, opener)
    try:
        _go_to_whole_zero(base, opener, whole["snapshot_name"], song_tag, cv_mode)
        # Pick a playing mix with vocals off (110) before changing sections.
        live_a = _press_to_state(base, host, 7, cv_mode, timeout=6.0)
        if _state_from_live(live_a, cv_mode)[0] != 7:
            raise AssertionError("first press from 000 did not reach 111: got %s" % (
                PLAYING_STATES.get(_state_from_live(live_a, cv_mode)[0]),))
        live_b = _press_to_state(base, host, 6, cv_mode, timeout=4.0)
        _assert_player_state(live_b, 6, "mix before section", cv_mode)
        before_tag = live_b["cycler"]["ports"].get("tag")
        if before_tag is None or abs(float(before_tag) - float(song_tag)) > 0.001:
            raise AssertionError("whole-song mix tag %r != song tag %r" % (before_tag, song_tag))

        # A changed tag resets the cycler to 000.
        other_tag = int(song_tag) % 127 + 1
        _set_cycler_param(base, "tag", float(other_tag))
        live_reset = _wait_condition(base, lambda l: _state_from_live(l, cv_mode)[0] == 0, timeout=3.0)
        if _state_from_live(live_reset, cv_mode)[0] != 0:
            raise AssertionError("tag change did not reset live state to 000: got %s" % (
                PLAYING_STATES.get(_state_from_live(live_reset, cv_mode)[0]),))
        _assert_player_state(live_reset, 0, "tag change reset", cv_mode)
        live_after_tag = _press_to_state(base, host, 7, cv_mode, timeout=6.0)
        if _state_from_live(live_after_tag, cv_mode)[0] != 7:
            raise AssertionError("press after tag reset did not advance to 111: got %s" % (
                PLAYING_STATES.get(_state_from_live(live_after_tag, cv_mode)[0]),))

        # Restore the whole snapshot, pick 110 again, then load the section
        # snapshot: the shared song tag keeps 110 and the section starts from
        # its guard and count-in.
        _go_to_whole_zero(base, opener, whole["snapshot_name"], song_tag, cv_mode)
        _press_to_state(base, host, 7, cv_mode, timeout=6.0)
        _press_to_state(base, host, 6, cv_mode, timeout=4.0)
        _load_snapshot(base, opener, title, settle=0.4)
        start = time.monotonic()
        samples = []
        pre_roll_samples = []
        live_sec = None
        crossing = None
        wrap = None
        prev = None
        while time.monotonic() - start < timeout:
            # Longer settle lets the persistent stream advance through fresh
            # output batches before the sample is taken.
            s = _sample_players(base)
            s["elapsed"] = round(time.monotonic() - start, 3)
            s["spread"] = _frame_spread(s, entry)
            samples.append(s)
            for name in ("drums", "bass", "vocals", "click"):
                want_vol = 0.0 if name == "vocals" else 100.0
                if s["volumes"].get(name) is None or abs(float(s["volumes"][name]) - want_vol) > 0.6:
                    raise AssertionError("section keep-mix volume for %s is %r, expected %r" % (
                        name, s["volumes"].get(name), want_vol))
            pos = s["positions"]
            if any(v is None for v in pos.values()):
                time.sleep(0.12)
                continue
            click_on = s["enabled"].get("click") == 1.0
            stems_off = all(s["enabled"].get(n) == 0.0 for n in ("drums", "bass", "vocals"))
            stems_on = all(s["enabled"].get(n) == 1.0 for n in ("drums", "bass", "vocals"))
            if click_on and stems_off:
                s["spread"] = None
                pre_roll_samples.append({
                    "elapsed": s["elapsed"], "positions": dict(pos),
                    "volumes": dict(s["volumes"]), "enabled": dict(s["enabled"]),
                })
                prev = s
                time.sleep(0.12)
                continue
            if live_sec is None and click_on and stems_on:
                live_sec = _read_section_live_settled(base, entry, cv_mode)
                bits_sec, view_sec = _state_from_live(live_sec, cv_mode)
                if bits_sec != 6:
                    raise AssertionError("loading section snapshot changed mix to %s, expected 110" % (
                        PLAYING_STATES.get(bits_sec, bits_sec),))
                _assert_player_state(live_sec, 6, "section keep mix", cv_mode)
                sec_tag = live_sec["cycler"]["ports"].get("tag")
                if sec_tag is None or abs(float(sec_tag) - float(song_tag)) > 0.001:
                    raise AssertionError("section snapshot tag %r != song tag %r" % (sec_tag, song_tag))
                want_snapshot = float(entry.get("snapshot_token") or 0)
                got_snapshot = live_sec["cycler"]["ports"].get("snapshot")
                if got_snapshot is None or abs(float(got_snapshot) - want_snapshot) > 0.01:
                    raise AssertionError("section snapshot token %r != record %r" % (
                        got_snapshot, want_snapshot))
                got_pre_roll = live_sec["cycler"]["ports"].get("pre_roll")
                if got_pre_roll is None or abs(float(got_pre_roll) - float(entry["pre_roll_seconds"])) > 0.0005:
                    raise AssertionError("section pre-roll %r != record %r" % (
                        got_pre_roll, entry["pre_roll_seconds"]))
                for name in ("drums", "bass", "vocals", "click"):
                    path = (view_sec[name]["parameters"].get(gp.AUDIOFILE_PATH_PARAM) or "")
                    if targets.get(name) and path != targets[name]:
                        raise AssertionError("%s path %r != section target %r" % (name, path, targets[name]))
                    want_start, want_end = _role_loop(entry, name)
                    if abs(float(view_sec[name]["loop_start"]) - want_start) > 0.005:
                        raise AssertionError("%s loop_start %r != %r" % (
                            name, view_sec[name]["loop_start"], want_start))
                    if abs(float(view_sec[name]["loop_end"]) - want_end) > 0.005:
                        raise AssertionError("%s loop_end %r != %r" % (
                            name, view_sec[name]["loop_end"], want_end))
            if crossing is None and all(v >= _role_loop(entry, n)[0] for n, v in pos.items()):
                crossing = {"elapsed": s["elapsed"], "positions": dict(pos)}
            if prev is not None and wrap is None:
                drops = {}
                for name in pos:
                    before = prev["positions"].get(name)
                    if before is not None and pos[name] < before - 0.2:
                        drops[name] = {"before": before, "after": pos[name]}
                if drops:
                    wrap = {"elapsed": s["elapsed"], "drops": drops, "positions": dict(pos), "spread": s["spread"]}
                    time.sleep(0.5)
                    post = _sample_players(base)
                    post["spread"] = _frame_spread(post, entry)
                    wrap["post"] = {"positions": post["positions"], "spread": post["spread"]}
                    break
            prev = s
            time.sleep(0.12)
        if live_sec is None:
            raise AssertionError("section snapshot load never released the stems for the kept mix")
        if not pre_roll_samples:
            raise AssertionError("section snapshot load did not show a click-only pre-roll before the stems released")
        if crossing is None:
            raise AssertionError("playhead never reached the section music start %.6f%%" % loop_start)
        if wrap is None:
            raise AssertionError("section loop did not wrap within %.1f s; last positions %r" % (
                timeout, samples[-1]["positions"] if samples else None))
        drop_names = sorted(wrap["drops"])
        if drop_names != ["bass", "click", "drums", "vocals"]:
            raise AssertionError("section wrap missed players: %r" % drop_names)
        for name, value in wrap["positions"].items():
            want_start = _role_loop(entry, name)[0]
            if not (want_start - 2.0 <= value <= want_start + 30.0):
                raise AssertionError("section wrap %s landed at %.4f%% (expected near %.9f%%, not count-in)" % (
                    name, value, want_start))
        post = wrap["post"]
        for name, value in post["positions"].items():
            want_start = _role_loop(entry, name)[0]
            if value is None or value < want_start - 0.5:
                raise AssertionError("after section wrap %s fell back into guard/count-in: %.4f%%" % (
                    name, value if value is not None else -1))
        spread_report = _spread_report(samples + [post], 2205.0)
        max_spread = spread_report["max_spread_frames"]
        if not spread_report["ok"]:
            raise AssertionError(
                "section players drifted apart: sustained %r over 2205 frames (isolated spikes %r)" % (
                    spread_report["sustained_spread_frames"], spread_report["isolated_spike_frames"]))
        return {
            "snapshot": title,
            "whole_snapshot": whole["snapshot_name"],
            "tag": song_tag,
            "cv_mode": cv_mode,
            "section": section,
            "targets": targets,
            "stem_frames": int(entry.get("stem_frames") or 0),
            "click_frames": int(entry.get("click_frames") or 0),
            "pre_roll_seconds": float(entry.get("pre_roll_seconds") or 0.0),
            "loops": {n: list(_role_loop(entry, n)) for n in ("drums", "bass", "vocals", "click")},
            "loop_start_percent": loop_start,
            "loop_end_percent": loop_end,
            "pre_roll_samples": pre_roll_samples,
            "guard_seconds": round(entry["guard_frames"] / float(entry["sample_rate"]), 6),
            "leadin_seconds": round(entry["leadin_frames"] / float(entry["sample_rate"]), 6),
            "music_seconds": round(entry["music_frames"] / float(entry["sample_rate"]), 6),
            "mix_before_section": "110",
            "kept_mix_after_section": "110",
            "tag_change_reset": {
                "other_tag": other_tag,
                "state_after_change": "000",
                "state_after_next_press": "111",
            },
            "crossing_music_start": crossing,
            "samples": [
                {"elapsed": s["elapsed"], "positions": s["positions"], "volumes": s["volumes"],
                 "spread": s["spread"]}
                for s in samples
            ],
            "wrap": wrap,
            "post_wrap": post,
            "max_spread_frames": max_spread,
            "max_sample_spread_frames": spread_report["max_sample_spread_frames"],
            "isolated_spike_frames": spread_report["isolated_spike_frames"],
        }
    finally:
        gp._restore_touchosc_midi(base, opener, original_devs, devices, changed)


def _effect_status(base, opener, uri):
    status, _, body = gp._request(
        opener, "GET", base + "/effect/get?uri=" + urllib.parse.quote(uri, safe=""), timeout=30)
    info = {}
    if status == 200:
        try:
            info = json.loads(body.decode("utf-8", "replace"))
        except ValueError:
            info = {}
    return {"uri": uri, "status": status, "valid": bool(info.get("valid")),
            "binary": info.get("binary"), "version": info.get("version")}


def reboot_persist(base, opener, state, host, cv_mode="enabled", timeout=240.0):
    whole = _entry_for(state, "whole")
    deploy = (state.get("rehearsal") or {}).get("deploy") or {}
    info0 = gp._json_request(opener, "GET", base + "/system/info", timeout=15)
    uptime_before = info0.get("uptime")
    _load_snapshot(base, opener, whole["snapshot_name"])
    time.sleep(0.6)
    form = urllib.parse.urlencode({"type": "command", "cmd": "reboot"}).encode("utf-8")

    def send_reboot():
        try:
            code, _, body = gp._request(
                opener, "POST", base + "/system/exechange", data=form,
                headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=20)
            return code, body.decode("utf-8", "replace").strip()[:200], None
        except gp.PipelineError as e:
            return None, "", str(e)

    status, reply, request_error = send_reboot()
    start = time.monotonic()
    deadline = start + timeout
    last_post = start
    post_attempts = 0
    saw_down = False
    down_seconds = None
    info_after = None
    seen_uptimes = []
    while time.monotonic() < deadline:
        time.sleep(1.5)
        try:
            info = gp._json_request(opener, "GET", base + "/system/info", timeout=5)
        except gp.PipelineError:
            if not saw_down:
                down_seconds = round(time.monotonic() - start, 2)
            saw_down = True
            continue
        now = info.get("uptime")
        seen_uptimes.append((round(time.monotonic() - start, 2), now))
        if len(seen_uptimes) > 20:
            del seen_uptimes[0]
        reset = False
        if uptime_before is not None and now is not None:
            reset = (saw_down and now <= uptime_before + 1) or (now < uptime_before)
        elif saw_down and now is not None:
            reset = True
        if reset:
            info_after = info
            break
        # If a request returned but uptime keeps climbing past the old value,
        # ask once more instead of waiting out the timeout.
        if (post_attempts < 2 and time.monotonic() - last_post >= 45.0
                and now is not None and uptime_before is not None
                and now >= uptime_before + 15):
            post_attempts += 1
            last_post = time.monotonic()
            send_reboot()
    if info_after is None:
        raise AssertionError("Pi-Stomp reboot was not observed: before uptime %r, POST status %r reply %r error %r, saw_down %s, attempts %d, recent %r" % (
            uptime_before, status, reply, request_error, saw_down, post_attempts + 1, seen_uptimes))
    board_check = None
    effects = {}
    boards = None
    ready_deadline = time.monotonic() + 90.0
    last_ready_error = None
    while time.monotonic() < ready_deadline:
        try:
            boards = gp._json_request(opener, "GET", base + "/pedalboard/list", timeout=15)
            effects = {
                "stem-cycler": _effect_status(base, opener, gp.STEM_CYCLER_URI),
                "stem-announcer": _effect_status(base, opener, gp.ANNOUNCER_URI),
                "audiofile-plus": _effect_status(base, opener, gp.AUDIOFILE_PLUS_URI),
            }
            if (effects["stem-cycler"]["valid"] and effects["stem-announcer"]["valid"]
                    and effects["audiofile-plus"]["valid"]):
                break
            last_ready_error = "effects not ready: %r" % (effects,)
        except gp.PipelineError as e:
            last_ready_error = str(e)
        time.sleep(1.5)
    else:
        raise AssertionError("Pi-Stomp did not become ready after reboot: %s" % last_ready_error)
    if not str(effects["stem-cycler"].get("version") or "").startswith("1.4"):
        raise AssertionError("Stem Cycler version after reboot is %r, expected 1.4" % (
            effects["stem-cycler"].get("version"),))
    if not str(effects["stem-announcer"].get("version") or "").startswith("1.0"):
        raise AssertionError("Stem Announcer version after reboot is %r, expected 1.0" % (
            effects["stem-announcer"].get("version"),))
    board = next((b for b in boards if b.get("title") == gp.REHEARSAL_BOARD_TITLE), None)
    if not board or board.get("broken"):
        raise AssertionError("Rehearsal Backing board missing or broken after reboot: %r" % (board,))
    bundle = board.get("bundle")
    if deploy.get("bundle") and os.path.basename(deploy["bundle"]) != os.path.basename(bundle or ""):
        raise AssertionError("board bundle after reboot %r differs from practice.json %r" % (bundle, deploy.get("bundle")))
    board_check = check_board(base, opener, state)
    gp._load_board(base, bundle, opener)
    time.sleep(1.0)
    last_midi_error = None
    for _attempt in range(10):
        try:
            original_devs, devices, changed = gp._enable_touchosc_midi(base, opener)
            break
        except gp.PipelineError as e:
            last_midi_error = e
            time.sleep(2.0)
    else:
        raise AssertionError("MIDI devices were not ready after reboot: %s" % last_midi_error)
    try:
        # Re-load the board once TouchOSC is enabled so the saved MIDI-learn
        # addressings bind to the newly enabled device; shortly after boot the
        # first presses can still be lost, so retry with a reload and snapshot.
        gp._load_board(base, bundle, opener)
        time.sleep(1.0)
        live0 = _go_to_whole_zero(base, opener, whole["snapshot_name"], whole["tag"], cv_mode)
        _assert_player_state(live0, 0, "reboot initial", cv_mode)
        tag_after = live0["cycler"]["ports"].get("tag")
        if tag_after != whole.get("tag"):
            raise AssertionError("cycler tag after reboot snapshot load is %r, expected %r" % (
                tag_after, whole.get("tag")))
        view0 = _player_view(live0)
        targets = whole.get("targets") or {}
        for name in ("drums", "bass", "vocals", "click"):
            path = view0[name]["parameters"].get(gp.AUDIOFILE_PATH_PARAM) or ""
            if targets.get(name) and path != targets[name]:
                raise AssertionError("after reboot %s path %r != snapshot target %r" % (name, path, targets[name]))
        press_attempts = 0
        live1 = None
        for press_attempts in range(1, 13):
            _press(127, host)
            live1 = _wait_playing_state(base, 7, cv_mode, timeout=6.0)
            if _playing_state(live1, 7, cv_mode):
                break
            gp._load_board(base, bundle, opener)
            time.sleep(1.0)
            _go_to_whole_zero(base, opener, whole["snapshot_name"], whole["tag"], cv_mode)
            time.sleep(2.0)
        _assert_player_state(live1, 7, "reboot press", cv_mode)
        view1 = _player_view(live1)
        return {
            "cv_mode": cv_mode,
            "uptime_before": uptime_before,
            "uptime_after": info_after.get("uptime"),
            "saw_device_down": saw_down,
            "down_after_seconds": down_seconds,
            "reboot_elapsed_seconds": round(time.monotonic() - start, 2),
            "request_status": status,
            "request_reply": reply,
            "request_error": request_error,
            "effects": effects,
            "board": {"title": board.get("title"), "bundle": bundle, "broken": board.get("broken")},
            "verification": board_check["verification"],
            "snapshot": whole["snapshot_name"],
            "tag_after": tag_after,
            "initial_state": "000",
            "first_press_state": "111",
            "reboot_press_attempts": press_attempts,
            "initial_players": {n: {"enabled": view0[n]["enabled"], "bypass": view0[n]["bypass"],
                                    "seek": view0[n]["seek"], "volume": view0[n]["volume"]} for n in view0},
            "first_press_players": {n: {"enabled": view1[n]["enabled"], "bypass": view1[n]["bypass"],
                                        "seek": view1[n]["seek"], "volume": view1[n]["volume"]} for n in view1},
        }
    finally:
        gp._restore_touchosc_midi(base, opener, original_devs, devices, changed)


def cpu_load_stream(base, opener, state, host, seconds=12.0, cv_mode="enabled"):
    whole = _entry_for(state, "whole")
    loop_start = _role_loop(whole, "drums")[0]
    loop_end = _role_loop(whole, "drums")[1]
    original_devs, devices, changed = gp._enable_touchosc_midi(base, opener)
    ws = None
    monitor_on_reply = None
    monitor_off_reply = None
    try:
        # Re-load the board after a reboot or previous test so mod-host picks up
        # the saved CV maps; otherwise the snapshot raw values look like state 111.
        bundle = ((state.get("rehearsal") or {}).get("deploy") or {}).get("bundle")
        if bundle:
            gp._load_board(base, bundle, opener)
            time.sleep(1.0)
        _go_to_whole_zero(base, opener, whole["snapshot_name"], whole["tag"], cv_mode)
        _press(127, host)
        live_start = _wait_playing_state(base, 7, cv_mode, timeout=6.0)
        _assert_player_state(live_start, 7, "cpu-load start", cv_mode)
        hostname, port = gp._ui_host_port(base)
        ws = gp._WebSocket(hostname, port)
        time.sleep(0.5)
        status_on, _, body_on = gp._request(
            opener, "POST", base + "/cpu_monitor/1", data=b"",
            headers={"Content-Type": "application/json"}, timeout=15)
        monitor_on_reply = {"status": status_on, "body": body_on.decode("utf-8", "replace").strip()[:100]}
        if status_on != 200 or monitor_on_reply["body"].lower() not in ("true", "1"):
            raise AssertionError("could not enable MOD-UI CPU monitor: %r" % (monitor_on_reply,))
        start = time.monotonic()
        samples = []
        cpu_readings = []
        plugin_peaks = {}
        seen = 0
        live = None
        while time.monotonic() - start < seconds:
            time.sleep(1.0)
            msgs = list(ws.messages)
            live = gp._parse_rehearsal_state(msgs)
            _assert_player_state(live, 7, "cpu-load sample", cv_mode)
            view = _player_view(live)
            sample = {
                "elapsed": round(time.monotonic() - start, 3),
                "positions": {n: view[n]["position"] for n in view},
                "lengths": {n: view[n]["length"] for n in view},
                "loops": {n: [view[n]["loop_start"], view[n]["loop_end"]] for n in view},
                "enabled": {n: view[n]["enabled"] for n in view},
                "bypass": {n: view[n]["bypass"] for n in view},
                "volumes": {n: view[n]["volume"] for n in view},
            }
            sample["spread"] = _frame_spread(sample, whole)
            samples.append(sample)
            for msg in msgs[seen:]:
                if not msg.startswith("plugin_cpu_load "):
                    continue
                parts = msg.split()
                if len(parts) < 3:
                    continue
                try:
                    percent = float(parts[-1])
                except ValueError:
                    continue
                inst = parts[1]
                plugin_peaks[inst] = max(plugin_peaks.get(inst, percent), percent)
                cpu_readings.append({"plugin": inst, "percent": round(percent, 4)})
            seen = len(msgs)
        status_off, _, body_off = gp._request(
            opener, "POST", base + "/cpu_monitor/0", data=b"",
            headers={"Content-Type": "application/json"}, timeout=15)
        monitor_off_reply = {"status": status_off, "body": body_off.decode("utf-8", "replace").strip()[:100]}
        if not samples:
            raise AssertionError("cpu-load collected no samples")
        if not cpu_readings:
            raise AssertionError("MOD-UI sent no plugin_cpu_load readings during %.1f s of playback" % seconds)
        # A new websocket can start with cached output_set values until the
        # playback stream flushes live positions; drop each player's leading
        # repeated values before requiring a strictly advancing tail.
        warmup = 0
        for name in ("drums", "bass", "vocals", "click"):
            pos = [s["positions"].get(name) for s in samples]
            if any(v is None for v in pos):
                raise AssertionError("missing %s position in cpu-load samples: %r" % (name, pos))
            start_index = 0
            while start_index < len(pos) - 1 and pos[start_index] == pos[0]:
                start_index += 1
            if len(pos) - start_index < 4:
                raise AssertionError("%s position did not advance in cpu-load samples: %r" % (name, pos))
            warmup = max(warmup, start_index)
        if len(samples) - warmup < 3:
            raise AssertionError("too few advancing cpu-load samples after warmup: %r" % (samples,))
        warm = samples[warmup:]
        for name in ("drums", "bass", "vocals", "click"):
            pos = [s["positions"][name] for s in warm]
            if any(b <= a for a, b in zip(pos, pos[1:])):
                raise AssertionError("%s position did not advance in cpu-load samples: %r (warmup %d)" % (
                    name, pos, warmup))
        sample0 = warm[0]
        _check_player_loops(sample0, whole, "cpu-load")
        lengths = sample0["lengths"]
        _check_player_lengths(lengths, whole, "cpu-load")
        spreads = [s["spread"]["spread_frames"] for s in warm if s.get("spread") is not None]
        max_spread = max(spreads) if spreads else None
        if max_spread is None or max_spread > 4410.0:
            raise AssertionError("player positions drifted apart by %.1f frames (limit 4410)" % (max_spread or -1))
        advances = {n: round(warm[-1]["positions"][n] - warm[0]["positions"][n], 4)
                    for n in ("drums", "bass", "vocals", "click")}
        if any(v <= 0.0 for v in advances.values()):
            raise AssertionError("players did not all advance across cpu-load run: %r" % (advances,))
        return {
            "cv_mode": cv_mode,
            "snapshot": whole["snapshot_name"],
            "seconds": seconds,
            "monitor_on": monitor_on_reply,
            "monitor_off": monitor_off_reply,
            "cpu_reading_count": len(cpu_readings),
            "plugin_peaks_percent": {k: round(v, 4) for k, v in plugin_peaks.items()},
            "cpu_readings": cpu_readings[-40:],
            "observed_lengths": lengths,
            "observed_loops": sample0["loops"],
            "advances_percent": advances,
            "warmup_samples": warmup,
            "max_spread_frames": max_spread,
            "samples": samples,
        }
    finally:
        try:
            gp._request(opener, "POST", base + "/cpu_monitor/0", data=b"",
                        headers={"Content-Type": "application/json"}, timeout=10)
        except gp.PipelineError:
            pass
        if ws is not None:
            ws.close()
        gp._restore_touchosc_midi(base, opener, original_devs, devices, changed)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Live Rehearsal Backing checks")
    parser.add_argument("--song", default="Lenny Kravitz - Are You Gonna Go My Way")
    parser.add_argument("--songs-dir", default=os.path.join(os.path.expanduser("~"), "Music", "GuitarPipeline", "Songs"))
    parser.add_argument("--pistomp", default=gp.PISTOMP_URL)
    parser.add_argument("--section", default="Chorus")
    parser.add_argument("--modes", default="all",
                        help="Comma list of board,states,pre-roll,sync,section,reboot,cpu-load or all; "
                             "board-rollback runs after the rollback command")
    parser.add_argument("--out", help="Write JSON evidence to this path")
    args = parser.parse_args(argv)
    modes = [m.strip() for m in args.modes.split(",") if m.strip()]
    if "all" in modes:
        modes = ["board", "states", "pre-roll", "sync", "section", "reboot", "cpu-load"]
    song_dir = gp._song_dir(args)
    state = gp._load_state(song_dir)
    raw = args.pistomp.strip().rstrip("/")
    if raw.startswith("http://"):
        raw = raw[7:]
    elif raw.startswith("https://"):
        raw = raw[8:]
    base = "http://" + raw
    host = raw.split("/", 1)[0].split(":", 1)[0]
    opener = gp._opener()
    deploy = (state.get("rehearsal") or {}).get("deploy") or {}
    cv_mode = deploy.get("cv_mode") or "enabled"
    needs_load = any(m in modes for m in ("board", "states", "pre-roll", "sync", "section", "reboot", "cpu-load"))
    if modes == ["board-rollback"]:
        needs_load = False
    bundle, current_before = _ensure_board(base, opener, deploy, load=needs_load)
    switched = needs_load and current_before != bundle
    whole_title = _entry_for(state, "whole")["snapshot_name"] if needs_load else None
    result = {"song": args.song, "base": base, "board_bundle": bundle, "current_before": current_before,
              "cv_mode": cv_mode, "modes": modes, "checks": {}}
    try:
        if "board" in modes:
            result["checks"]["board"] = check_board(base, opener, state)
            print("board: OK")
        if "board-rollback" in modes:
            result["checks"]["board-rollback"] = check_board(base, opener, state, expect_after_rollback=True)
            print("board-rollback: OK")
        if "states" in modes:
            result["checks"]["states"] = eight_states(base, opener, state, host, cv_mode=cv_mode)
            print("states: OK (%s)" % ", ".join(result["checks"]["states"]["sequence"]))
        if "pre-roll" in modes:
            result["checks"]["pre-roll"] = pre_roll_start(base, opener, state, host, cv_mode=cv_mode)
            print("pre-roll: OK (%d pre-roll samples, release after %.2f s)" % (
                len(result["checks"]["pre-roll"]["pre_roll_samples"]),
                result["checks"]["pre-roll"]["released"]["elapsed"]))
        if "sync" in modes:
            result["checks"]["sync"] = sync_wraps(base, opener, state, host, cv_mode=cv_mode)
            print("sync: OK (wrap at %.2f s, max spread %.1f frames)" % (
                result["checks"]["sync"]["wrap"]["elapsed"], result["checks"]["sync"]["max_spread_frames"]))
        if "section" in modes:
            result["checks"]["section"] = section_pick(base, opener, state, host, args.section, cv_mode=cv_mode)
            print("section: OK (wrap at %.2f s, max spread %.1f frames)" % (
                result["checks"]["section"]["wrap"]["elapsed"], result["checks"]["section"]["max_spread_frames"]))
        if "reboot" in modes:
            result["checks"]["reboot"] = reboot_persist(base, opener, state, host, cv_mode=cv_mode)
            print("reboot: OK (uptime %s -> %s)" % (
                result["checks"]["reboot"]["uptime_before"], result["checks"]["reboot"]["uptime_after"]))
        if "cpu-load" in modes:
            result["checks"]["cpu-load"] = cpu_load_stream(base, opener, state, host, cv_mode=cv_mode)
            print("cpu-load: OK (%d readings, max spread %.1f frames)" % (
                result["checks"]["cpu-load"]["cpu_reading_count"],
                result["checks"]["cpu-load"]["max_spread_frames"]))
    finally:
        try:
            if needs_load and whole_title:
                _load_snapshot(base, opener, whole_title)
                live = gp._read_rehearsal_live(base, settle=0.3)
                bits, _view = _state_from_live(live, cv_mode)
                if bits != 0:
                    song_tag = _entry_for(state, "whole").get("tag")
                    other = int(song_tag) % 127 + 1
                    live_tag = live["cycler"]["ports"].get("tag")
                    if live_tag is not None and int(round(float(live_tag))) == other:
                        other = other % 127 + 1
                    _set_cycler_param(base, "tag", float(other))
                    _load_snapshot(base, opener, whole_title)
        except Exception as e:
            result["cleanup_warning"] = str(e)
        try:
            if switched and current_before and current_before != bundle:
                gp._load_board(base, current_before, opener)
        except Exception as e:
            result["restore_warning"] = str(e)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(result, fh, indent=2)
        print("Wrote evidence %s" % args.out)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (AssertionError, gp.PipelineError) as exc:
        print("FAIL: %s" % exc, file=sys.stderr)
        sys.exit(1)
