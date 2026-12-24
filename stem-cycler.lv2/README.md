# Stem Cycler LV2 plugin

The Stem Cycler is a small aarch64 LV2 control plugin with no audio ports. It
advances the four backing players through the eight stem mix states from one
footswitch control and outputs the control voltages that drive them.

## States and outputs

Bits read bass, drums, vocals. One new low or high edge on `next` advances one
state; the press after `001` returns to `000`. Values at or below 0.25 count
as low, values at or above 0.75 count as high, and values between are neutral:
neutral changes nothing and clears the edge. A change of `tag` resets the
state to `000` and ignores a `next` edge in the same process block.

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

## Host test and bundle check

The host test links the plugin source directly, drives the LV2 descriptor
entry points and checks the cycle order, neutral edges, tag reset, run and seek
levels, steady gate levels and ramp length.

```
make test
make check-bundle
```

## aarch64 build recipe

`build-aarch64.sh` uses a Debian bookworm container with the aarch64 cross
compiler and LV2 headers (or a local `aarch64-linux-gnu-gcc` when no engine is
found), builds `stem-cycler.so`, copies the TTL files into `stem-cycler.lv2`,
checks the ELF machine is AArch64 and packs `build/stem-cycler.lv2.tar.gz` with
`stem-cycler.lv2/` as the top-level directory.

```
./build-aarch64.sh
IMAGE=localhost/carla-cross:bookworm ./build-aarch64.sh
```

The helper's rehearsal stage installs this bundle on the Pi-Stomp (through
`_ensure_stem_cycler_installed`) and wires the Rehearsal Backing board.
