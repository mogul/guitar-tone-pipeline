# Stem Announcer LV2 plugin

The Stem Announcer is a small aarch64 LV2 audio plugin that speaks the Stem
Cycler mix state. It bundles eight pre-rendered voice clips for states 000
through 111 and plays the matching clip once whenever the decoded state
changes. No speech engine runs on the Pi-Stomp.

## States and clips

The four control inputs read the Stem Cycler CV outputs as 0 to 1 control
values. `run` at or below 0.5 means state 000. With `run` above 0.5 the three
gates bass (MSB), drums and vocals (LSB) decode into states 1 to 7 in Stem
Cycler order: 111, 110, 101, 100, 011, 010, 001.

| State | bass drums vocals | Wording | Clip |
| --- | --- | --- | --- |
| 0 | 000 | All off | `clips/state0.wav` |
| 1 | 111 | Drums on, bass on, vocals on | `clips/state1.wav` |
| 2 | 110 | Drums on, bass on, vocals off | `clips/state2.wav` |
| 3 | 101 | Drums off, bass on, vocals on | `clips/state3.wav` |
| 4 | 100 | Drums off, bass on, vocals off | `clips/state4.wav` |
| 5 | 011 | Drums on, bass off, vocals on | `clips/state5.wav` |
| 6 | 010 | Drums on, bass off, vocals off | `clips/state6.wav` |
| 7 | 001 | Drums off, bass off, vocals on | `clips/state7.wav` |

The clips are 44.1 kHz 16-bit mono PCM WAV, rendered on a Windows PC with
Windows SpeechSynthesizer at rate 8 (voice Microsoft Zira when installed),
trimmed of leading and trailing silence, resampled to 44.1 kHz and given 5 ms
fades and a 0.90 peak normalization. States 1 to 7 run about 1.21 s and fit
inside a one-bar count-in; state 0 is about 0.24 s. The plugin resamples
linearly when the host sample rate is not 44.1 kHz. The rendered WAVs are
committed, so rebuilding the plugin needs no speech engine or network.

`generate_clips.py` recreates the eight WAVs on Windows:

```
python generate_clips.py
```

## Playback behavior

- The first `run()` block after activation records the current decoded state
  without playing a clip, so loading a parked board stays silent.
- A candidate state must hold for about 1 ms (44 samples at 44.1 kHz, 48 at
  48 kHz) before it is announced. This skips a one-sample transient when two
  gate ramps cross 0.5 together; a normal state change starts its clip within
  about 8.5 ms of the ramp midpoint.
- A newly announced state stops any clip that is playing and starts the
  matching clip from its first sample. Each clip plays once and then outputs
  silence.
- Both audio outputs carry the same mono clip scaled by `volume` (0 to 100,
  default 100). Values below 0 are silent and values above 100 clamp to full
  scale.
- If any of the eight clips is missing or unreadable, `instantiate` returns
  NULL instead of mounting a silent plugin.

## Ports

| Index | Symbol | Class | Type | Range | Default |
| --- | --- | --- | --- | --- | --- |
| 0 | `run` | control input | continuous | 0 to 1 | 0 |
| 1 | `gate_bass` | control input | continuous | 0 to 1 | 0 |
| 2 | `gate_drums` | control input | continuous | 0 to 1 | 0 |
| 3 | `gate_vocals` | control input | continuous | 0 to 1 | 0 |
| 4 | `volume` | control input | continuous | 0 to 100 | 100 |
| 5 | `out_l` | audio output | mono | - | - |
| 6 | `out_r` | audio output | mono | - | - |

The plugin version in the TTL is LV2 minor 1 / micro 0 (release 1.0.0;
MOD-UI displays 1.0). The plugin has no modgui panel; MOD-UI shows its
generic controls. `out_l` wires to `playback_1` and `out_r` to `playback_2` on
the Rehearsal Backing board.

## Host test and bundle check

The host test links the plugin source directly, reads the real bundled WAV
clips, drives the LV2 descriptor entry points and checks the first-block
silence, all eight state clips, decoding within 10 ms, the one-sample
transient debounce, retriggering, play-once-then-silence, volume scaling and
clamping, stereo equality and 48 kHz resampling.

```
make test
make check-bundle
```

The bundle check verifies the seven ports, their names, types, ranges and
defaults, the plugin class, version, clip wording in the TTL comment and the
eight 44.1 kHz 16-bit WAV clips.

## aarch64 build recipe

`build-aarch64.sh` uses a Debian bookworm container with the aarch64 cross
compiler and LV2 headers (or a local `aarch64-linux-gnu-gcc` when no engine is
found), builds `stem-announcer.so`, copies the TTL files and `clips/` into
`stem-announcer.lv2/`, checks the ELF machine is AArch64 and packs
`build/stem-announcer.lv2.tar.gz` with `stem-announcer.lv2/` as the top-level
directory.

```
./build-aarch64.sh
IMAGE=localhost/carla-cross:bookworm ./build-aarch64.sh
```

The helper's rehearsal stage installs this bundle on the Pi-Stomp through
`_ensure_announcer_installed`, wires it into the Rehearsal Backing board and
maps the cycler run and gate CVs to its four inputs.
