# Stem Cycler LV2 plugin

The Stem Cycler is a small aarch64 LV2 control plugin with no audio ports. It
advances the four backing players through the eight stem mix states from one
footswitch control, offers direct per-stem flip controls and a browser panel,
and outputs the control voltages that drive them.

## States and outputs

Bits read bass, drums, vocals. One new low or high edge on `next` advances one
state; the press after `001` returns to `000`. Values at or below 0.25 count
as low, values at or above 0.75 count as high, and values between are neutral:
neutral changes nothing and clears the edge. On `flip_bass`, `flip_drums` and
`flip_vocals` any change between low and high toggles that stem's bit in the
current state, whether the value rose or fell, so all eight mixes are reachable
directly and an On (1.0) or an Off (0.0) value both flip the stem. Neutral
(0.5, the port default) never toggles. A host that holds a flip steady does not
repeat it; it must change level again to toggle again. A change of `tag`
resets the state to `000` and ignores `next` or flip edges in the same process
block. The `state` control output reports the current state index, 0 to 7.

| State | bass drums vocals | run | seek | gate_bass | gate_drums | gate_vocals |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | 000 | 0 V | 10 V | 10 V | 10 V | 10 V |
| 1 | 111 | 10 V | 0 V | 10 V | 10 V | 10 V |
| 2 | 110 | 10 V | 0 V | 10 V | 10 V | 0 V |
| 3 | 101 | 10 V | 0 V | 10 V | 0 V | 10 V |
| 4 | 100 | 10 V | 0 V | 10 V | 0 V | 0 V |
| 5 | 011 | 10 V | 0 V | 0 V | 10 V | 10 V |
| 6 | 010 | 10 V | 0 V | 0 V | 10 V | 0 V |
| 7 | 001 | 10 V | 0 V | 0 V | 0 V | 10 V |

Gate changes in states 1 to 7 ramp linearly for about 15 ms (720 samples at
48 kHz, 662 at 44.1 kHz). `run`, `seek` and the state 0 gate reset change at
once so state 0 parks every player at seek 10 V and state 1 starts every stem
at full level from the first sample. CV outputs are declared as `mod:CVPort`
with explicit 0 to 10 V ranges; `next` and `tag` are ordinary control inputs.

## Ports

| Index | Symbol | Class | Type | Range | Default |
| --- | --- | --- | --- | --- | --- |
| 0 | `next` | control input | continuous | 0 to 1 | 0.5 |
| 1 | `tag` | control input | integer | 0 to 127 | 0 |
| 2 | `run` | CV output | `mod:CVPort` | 0 to 10 V | 0 |
| 3 | `seek` | CV output | `mod:CVPort` | 0 to 10 V | 10 |
| 4 | `gate_bass` | CV output | `mod:CVPort` | 0 to 10 V | 10 |
| 5 | `gate_drums` | CV output | `mod:CVPort` | 0 to 10 V | 10 |
| 6 | `gate_vocals` | CV output | `mod:CVPort` | 0 to 10 V | 10 |
| 7 | `flip_bass` | control input | trigger/toggled | 0 to 1 | 0.5 |
| 8 | `flip_drums` | control input | trigger/toggled | 0 to 1 | 0.5 |
| 9 | `flip_vocals` | control input | trigger/toggled | 0 to 1 | 0.5 |
| 10 | `state` | control output | integer | 0 to 7 | 0 |

The flip inputs carry `pprops:trigger` (the LV2 port-props trigger property)
and `lv2:toggled`. Their default, and the value stored in every saved
snapshot and board TTL, is 0.5 (neutral): mod-host resets a trigger port to
its default after one block, so a pulse of 1.0 (On) or 0.0 (Off) toggles the
stem once and the reset to 0.5 clears the edge for the next pulse, while a
snapshot load or switch that writes 0.5 leaves the mix alone. The Pi-Stomp
LCD Parameters menu lists each flip input as On and Off and commits 1.0 or
0.0 to its port, so either choice flips the stem. The helper's deploy writes
0.5 to all three flips before it saves the board or a snapshot and verifies
0.5 in the saved board and snapshots. The `state` output is also listed in
the modgui's `monitoredOutputs`, so the browser panel highlights the live mix.

## Browser panel

The `modgui/` directory provides the MOD-UI browser panel: `icon.html`,
`settings.html`, `stylesheet.css` and `javascript.js`. It draws the eight mixes
in cycle order, highlights the live one from the `state` output, and shows
Bass, Drums and Vocals on or off. Clicking a mix sends only the differing flip
inputs as `funcs.set_port_value` pulses through the plugin JavaScript; pulses
are spaced 130 ms apart so MOD-UI's 100 ms trigger reset returns the port to
its 0.5 default before the next pulse. Sections are chosen from MOD-UI's
Snapshots menu; the panel makes no snapshot calls. The panel is 236 px wide,
inside MOD-UI's default 251 px pedal width. The `state` declaration uses the
blank-node form `modgui:monitoredOutputs [ lv2:symbol "state" ]` that MOD-UI's
lilv reader parses. The plugin version in the TTL is LV2 minor 1 / micro 2
(release 1.2.0; MOD-UI displays 1.2).

## Host test and bundle check

The host test links the plugin source directly, drives the LV2 descriptor
entry points with mod-host's trigger reset (the port returns to its 0.5
default after each block) and checks the cycle order, neutral edges, tag reset
with next and flip edges, all three flips on On (1.0) and Off (0.0) pulses and
on repeated pulses, neutral blocks leaving the mix alone, state readback,
held-high flips at a host without trigger reset, run and seek levels, steady
gate levels and ramp length. The bundle check verifies the eleven ports, their
names, ranges, neutral flip defaults and properties, the version and the
modgui declarations and files.

```
make test
make check-bundle
```

## aarch64 build recipe

`build-aarch64.sh` uses a Debian bookworm container with the aarch64 cross
compiler and LV2 headers (or a local `aarch64-linux-gnu-gcc` when no engine is
found), builds `stem-cycler.so`, copies the TTL files and the `modgui/`
directory into `stem-cycler.lv2`, checks the ELF machine is AArch64 and packs
`build/stem-cycler.lv2.tar.gz` with `stem-cycler.lv2/` as the top-level
directory.

```
./build-aarch64.sh
IMAGE=localhost/carla-cross:bookworm ./build-aarch64.sh
```

The helper's rehearsal stage installs this bundle on the Pi-Stomp (through
`_ensure_stem_cycler_installed`) and wires the Rehearsal Backing board; the
board installation is updated in its own later change.
