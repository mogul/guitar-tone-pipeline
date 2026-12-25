#!/usr/bin/env python3
"""Host tests for the Pi-Stomp HMI footswitch long-press hold-repeat patch.

The installed Pi-Stomp runs pi-stomp v3.4.2: AdcSwitch matures a hold at 0.5 s
and calls Footswitch._on_switch once with LONGPRESSED; the handler resolves
solo and chord actions through FootswitchChords on its 100 Hz poll loop. The
patch repeats the solo next_snapshot callback every second while the switch
stays LONGPRESSED and stops on release. The fixture uses the real enum values
and the timeline of that source; physical switch timing is the field check.
"""

import enum
import importlib.util
import os
import sys
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PATCHED = os.path.join(HERE, "hmi-longpress-repeat", "footswitch_chords.py")


class _Value(enum.Enum):
    DEFAULT = 0
    PRESSED = 1
    RELEASED = 2
    LONGPRESSED = 3
    CLICKED = 4
    DOUBLECLICKED = 5


def _load_patched_module():
    pistomp = types.ModuleType("pistomp")
    switchstate = types.ModuleType("pistomp.switchstate")
    switchstate.Value = _Value
    pistomp.switchstate = switchstate
    old_pistomp = sys.modules.get("pistomp")
    old_state = sys.modules.get("pistomp.switchstate")
    sys.modules["pistomp"] = pistomp
    sys.modules["pistomp.switchstate"] = switchstate
    try:
        spec = importlib.util.spec_from_file_location("patched_footswitch_chords", PATCHED)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        if old_pistomp is None:
            sys.modules.pop("pistomp", None)
        else:
            sys.modules["pistomp"] = old_pistomp
        if old_state is None:
            sys.modules.pop("pistomp.switchstate", None)
        else:
            sys.modules["pistomp.switchstate"] = old_state


fc = _load_patched_module()


class _Switch:
    def __init__(self, id, groups):
        self.id = id
        self.longpress_groups = list(groups)
        self.press_state = _Value.RELEASED


class _Clock:
    def __init__(self, now=0.0):
        self.now = now

    def monotonic(self):
        return self.now


class HoldRepeatTests(unittest.TestCase):
    def setUp(self):
        self.clock = _Clock(0.0)
        self._real_monotonic = fc.time.monotonic
        fc.time.monotonic = self.clock.monotonic
        self.fired = []
        self.chords = fc.FootswitchChords()
        self.chords.rebuild({
            "next_snapshot": lambda: self.fired.append(("next_snapshot", self.clock.now)),
            "previous_snapshot": lambda: self.fired.append(("previous_snapshot", self.clock.now)),
            "previous_pedalboard": lambda: self.fired.append(("previous_pedalboard", self.clock.now)),
            "toggle_tuner_enable": lambda: self.fired.append(("toggle_tuner_enable", self.clock.now)),
        })
        self.a = _Switch(0, ["previous_snapshot", "previous_pedalboard"])
        self.b = _Switch(1, ["next_snapshot", "previous_pedalboard"])
        self.c = _Switch(2, ["toggle_tuner_enable", "next_pedalboard"])
        for fs in (self.a, self.b, self.c):
            self.chords.register(fs)

    def tearDown(self):
        fc.time.monotonic = self._real_monotonic

    def _hold_b_timeline(self, release_at):
        # Physical press at t=0; the 0.5 s AdcSwitch threshold delivers the
        # first LONGPRESSED event at t=0.5.
        self.b.press_state = _Value.PRESSED
        t = 0.0
        first = None
        while t < 0.5:
            t = round(t + 0.01, 6)
            self.clock.now = t
            if t >= 0.5:
                self.b.press_state = _Value.LONGPRESSED
                names = self.chords.observe(self.b)
                for name in names:
                    self.chords.callbacks[name]()
                first = names
                break
        self.assertEqual(first, ["next_snapshot"])
        while t < release_at:
            t = round(t + 0.01, 6)
            self.clock.now = t
            self.chords.poll(now=t)
        self.b.press_state = _Value.RELEASED
        while t < release_at + 1.5:
            t = round(t + 0.01, 6)
            self.clock.now = t
            self.chords.poll(now=t)

    def test_hold_b_fires_at_0_5_then_repeats_each_second_until_release(self):
        self._hold_b_timeline(release_at=3.2)
        times = [t for name, t in self.fired if name == "next_snapshot"]
        self.assertEqual(len(times), 3, self.fired)
        self.assertAlmostEqual(times[0], 0.5, places=2)
        self.assertAlmostEqual(times[1], 1.5, places=2)
        self.assertAlmostEqual(times[2], 2.5, places=2)
        self.assertFalse(any(t > 3.2 for _name, t in self.fired), self.fired)

    def test_short_hold_release_before_one_second_does_not_repeat(self):
        self._hold_b_timeline(release_at=1.1)
        times = [t for name, t in self.fired if name == "next_snapshot"]
        self.assertEqual(times, [0.5])

    def test_toggle_longpress_does_not_repeat(self):
        self.c.press_state = _Value.LONGPRESSED
        names = self.chords.observe(self.c)
        self.assertEqual(names, ["toggle_tuner_enable"])
        for name in names:
            self.chords.callbacks[name]()
        for step in range(1, 301):
            self.chords.poll(now=0.5 + step * 0.01)
        self.assertEqual(self.fired, [("toggle_tuner_enable", 0.0)])

    def test_chord_longpress_does_not_repeat(self):
        self.a.press_state = _Value.PRESSED
        self.b.press_state = _Value.PRESSED
        self.b.press_state = _Value.LONGPRESSED
        names = self.chords.observe(self.b)
        self.assertEqual(names, ["previous_pedalboard"])
        for name in names:
            self.chords.callbacks[name]()
        for step in range(1, 301):
            self.chords.poll(now=0.5 + step * 0.01)
        self.assertEqual([name for name, _t in self.fired], ["previous_pedalboard"])

    def test_rebuild_clears_pending_repeat(self):
        self.b.press_state = _Value.LONGPRESSED
        for name in self.chords.observe(self.b):
            self.chords.callbacks[name]()
        self.chords.rebuild(dict(self.chords.callbacks))
        for step in range(1, 301):
            self.chords.poll(now=0.5 + step * 0.01)
        self.assertEqual([name for name, _t in self.fired], ["next_snapshot"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
