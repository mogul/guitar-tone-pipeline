# Guitar tone pipeline

A repeatable, no-subscription workflow from an assigned song to a six-stem StemDeck practice session, a Tone3000 NAM guitar capture, a footswitch-toggled backing track on a Pi-Stomp v3, and a parallel practice station in MOD Desktop on a Windows PC.

The full, step-by-step instructions are in [`RUNBOOK.md`](RUNBOOK.md) at the repository root.

## What is here

| Path | What it is |
| --- | --- |
| `guitar_pipeline.py` | Python 3 standard-library helper (version 0.25.0). Commands: `lookup`, `search`, `add`, `split`, `sections`, `backing`, `deploy`, `desktop`, `practice` and `section`. |
| `pistomp_backup.py` | Backs up the Pi-Stomp's custom boards, user files and banks over HTTP, with no SSH needed. |
| `RUNBOOK.md` | The complete runbook: what to install, per-song steps, Pi-Stomp setup and update, the MOD Desktop practice stage, backup and restore, and limits. |
| `songs/<Artist - Title>/` | Per-song configuration and tone notes. |

## Song configuration and notes

Each included song folder holds the text files that describe its tone and stage setup:

- `pistomp.txt`: the Pi-Stomp board bundle and the chosen A1/A2 capture file names.
- `tone/tone-notes.md`: the free ToneAdapt rig, the chosen and alternate Tone3000 captures, and loading notes.
- `practice.json` (where present): the recorded workflow state, including the Pi-Stomp deploy and MOD Desktop stage results.

Included songs:

- **Green Day - When I Come Around**: `pistomp.txt`, `tone/tone-notes.md`.
- **Lenny Kravitz - Are You Gonna Go My Way**: `pistomp.txt`, `tone/tone-notes.md`, `practice.json`.

Audio stems, exported backing tracks, Tone3000 `.nam` captures, Pi-Stomp backups and MOD Desktop pedalboard bundles are intentionally not in this repository. Tone3000 captures are licensed for personal use and must not be redistributed, and audio and backups are machine-specific. Run `guitar_pipeline.py add` to download captures into your own song folder.

## Requirements

- Python 3 (standard library only; no third-party packages).
- Optional services used by the workflow stages:
  - StemDeck 0.23.0 at `http://127.0.0.1:8000`
  - Pi-Stomp v3 running MOD-UI on port 80 and the MOD file manager on port 8081
  - MOD Desktop 0.14.4 on Windows, web GUI at `http://127.0.0.1:18181`
  - ToneAdapt community pages and Tone3000 public capture pages (no account needed)

## Quick start

```
git clone https://github.com/mogul/guitar-tone-pipeline.git
cd guitar-tone-pipeline
python guitar_pipeline.py --help
python pistomp_backup.py --help
```

Then follow [`RUNBOOK.md`](RUNBOOK.md) from the top. Every workflow stage accepts `--dry-run` and prints its plan without changing StemDeck, the Pi-Stomp, MOD Desktop or `practice.json`.

## Repository layout

```
README.md
RUNBOOK.md
guitar_pipeline.py
pistomp_backup.py
songs/
  Green Day - When I Come Around/
    pistomp.txt
    tone/tone-notes.md
  Lenny Kravitz - Are You Gonna Go My Way/
    pistomp.txt
    practice.json
    tone/tone-notes.md
```

## Notes on paths and captures

`RUNBOOK.md` was written for the Windows PC where this pipeline was set up, so it contains Windows paths (including the original `Music\GuitarPipeline` folder). On another machine, create the same song folders with `guitar_pipeline.py add` and pass your own paths where a command shows a local path.

Only separate audio you have the right to use, and do not share stems, backing tracks or `.nam` captures. The helper downloads captures directly from Tone3000 into your own song folder.
