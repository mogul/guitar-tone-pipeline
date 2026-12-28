# Guitar tone pipeline

A repeatable, no-subscription workflow from an assigned song to a six-stem StemDeck practice session, a Tone3000 NAM guitar capture, a footswitch-toggled backing track on a Pi-Stomp v3, a rehearsal backing board for missing band members, and a parallel practice station in MOD Desktop on a Windows PC.

The full, step-by-step instructions are in [`RUNBOOK.md`](RUNBOOK.md) at the repository root.

## What is here

| Path | What it is |
| --- | --- |
| `guitar_pipeline.py` | Python 3 standard-library helper (version 0.35.0). Commands: `lookup`, `search`, `add`, `split`, `sections` (local table, shared Google Sheet map, or StemDeck read-back), `backing`, `rehearsal`, `deploy`, `desktop`, `desktop-rehearsal`, `youtube`, `practice`, `section` and `sync`. `deploy` and `rehearsal` also mirror their Pi-Stomp boards to the local MOD Desktop whenever its installed plugins and folders allow, cleaning stray source blocks and adding each board's Notes documentation; `sync` runs any missing or stale backing, `Practice Backing` and `Rehearsal Backing` deployment stages for synced songs. `add`, `deploy`, `rehearsal`, `desktop` and `desktop-rehearsal` read each `.nam` capture's metadata and print a `NAM capture check` line (drive gain heuristic, loudness, cabinet) and a warning when a distorted rig uses a near-linear capture or an amp-only capture runs without an IR loader. |
| `pistomp_backup.py` | Backs up the Pi-Stomp's custom boards, user files and banks over HTTP, with no SSH needed. |
| `RUNBOOK.md` | The complete runbook: what to install, per-song steps, the one-command YouTube import, Pi-Stomp setup and update, the Rehearsal Backing board, mod-host patching, the MOD Desktop practice stage, backup and restore, and limits. |
| `stem-cycler.lv2/` | Source for the Stem Cycler LV2 plugin (1.4.0, with per-snapshot pre-roll, separate click/stem run and seek outputs and a click loop-point CV output) used by the Rehearsal Backing board. |
| `stem-announcer.lv2/` | Source, build recipe, host test and eight pre-rendered voice clips for the Stem Announcer LV2 plugin that speaks Rehearsal Backing mix changes. |
| `mod-host-cv-fix/` | Patches, build scripts and installer for the Pi-Stomp mod-host CPU monitor and CV mapping fixes. |
| `hmi-longpress-repeat/` | Patch, build script and installer for the Pi-Stomp HMI `footswitch_chords.py` hold-repeat change. |
| `test_*.py` | Host tests for the helper stages (`test_sections.py`, `test_youtube.py`, `test_rehearsal.py`, `test_desktop_mirror.py`, `test_hmi_longpress_repeat.py`, `test_practice_board.py`, `test_nam_capture.py`) and live Pi-Stomp checks. |
| `songs/<Artist - Title>/` | Per-song configuration and tone notes. |

## Song configuration and notes

Each included song folder holds the text files that describe its tone and stage setup:

- `pistomp.txt`: the Pi-Stomp board bundle and the chosen A1/A2 capture file names.
- `tone/tone-notes.md`: the free ToneAdapt rig, the chosen and alternate Tone3000 captures, and loading notes.
- `practice.json` (where present): the recorded workflow state, including the Pi-Stomp deploy and MOD Desktop stage results.

Included songs:

- **Green Day - When I Come Around**: `pistomp.txt`, `tone/tone-notes.md`.
- **Lenny Kravitz - Are You Gonna Go My Way**: `pistomp.txt`, `tone/tone-notes.md`, `practice.json`.

Audio stems, exported backing tracks, Tone3000 `.nam` captures, Pi-Stomp backups, MOD Desktop pedalboard bundles and browser cookies are intentionally not in this repository. Tone3000 captures are licensed for personal use and must not be redistributed, and audio, cookies and backups are machine-specific. Run `guitar_pipeline.py add` to download captures into your own song folder.

## Requirements

- Python 3 (standard library only; no third-party packages).
- Optional services and tools used by the workflow stages:
  - StemDeck 0.23.0 at `http://127.0.0.1:8000`
  - Pi-Stomp v3 running MOD-UI on port 80 and the MOD file manager on port 8081
  - MOD Desktop 0.14.4 on Windows, web GUI at `http://127.0.0.1:18181`
  - ToneAdapt community pages and Tone3000 public capture pages (no account needed)
  - Optional shared Google Sheet section corpus read with a service-account key (standard library only; no Google packages needed)
  - `yt-dlp` with a signed-in Firefox profile for the `youtube` command
  - Podman or Docker only for building the Stem Cycler or mod-host packages

## Quick start

```
git clone https://github.com/mogul/guitar-tone-pipeline.git
cd guitar-tone-pipeline
python guitar_pipeline.py --help
python pistomp_backup.py --help
```

Then follow [`RUNBOOK.md`](RUNBOOK.md) from the top. Every workflow stage accepts `--dry-run` and prints its plan without changing StemDeck, the Pi-Stomp, MOD Desktop or `practice.json`.

To import a YouTube URL and run the song workflow with a freshly exported cookie file:

```
python guitar_pipeline.py youtube "https://www.youtube.com/watch?v=..." "Artist - Title"
```

## Repository layout

```
README.md
RUNBOOK.md
guitar_pipeline.py
pistomp_backup.py
mod-host-cv-fix/
hmi-longpress-repeat/
stem-cycler.lv2/
stem-announcer.lv2/
test_audiofile_plus.py
test_desktop_mirror.py
test_hmi_longpress_repeat.py
test_modhost_cv.py
test_nam_capture.py
test_pistomp_endpoints.py
test_practice_board.py
test_rehearsal.py
test_rehearsal_live.py
test_sections.py
test_youtube.py
songs/
  Green Day - When I Come Around/
    pistomp.txt
    tone/tone-notes.md
  Lenny Kravitz - Are You Gonna Go My Way/
    pistomp.txt
    practice.json
    tone/tone-notes.md
```

## Pi-Stomp song labels

Pi-Stomp and MOD Desktop scenes omit the artist and use the song title's uppercase initials to fit the small screen: `AYGGMW` for `Are You Gonna Go My Way` and `WICA` for `When I Come Around`. The `Practice Backing` snapshot uses the abbreviation directly; `Rehearsal Backing` snapshots use `Whole - Rehearsal - AYGGMW` and `<section> - Rehearsal - AYGGMW`. On MOD Desktop the mirrored `Rehearsal Backing` board keeps those snapshot names; when its install has only stock Audio File it drops the Pi-Stomp-only Stem Cycler and Stem Announcer plugins, converts the four Audio File Plus players to stock Audio File, and all four stem players start bypassed, so section snapshots only swap the short click file while the shared stems still play from the start.

## Notes on paths and captures

`RUNBOOK.md` was written for the Windows PC where this pipeline was set up, so it contains Windows paths (including the original `Music\GuitarPipeline` folder). On another machine, create the same song folders with `guitar_pipeline.py add` and pass your own paths where a command shows a local path.

Only separate audio you have the right to use, and do not share stems, backing tracks, `.nam` captures or cookie files. The helper downloads captures directly from Tone3000 into your own song folder.
