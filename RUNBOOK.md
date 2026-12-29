# Guitar practice and Pi-Stomp tone pipeline

A repeatable, $0, no-subscription route from an assigned song to a six-stem StemDeck practice session, a Tone3000 NAM capture and a footswitch-toggled backing track on the Pi-Stomp v3, with a parallel practice station in MOD Desktop 0.14.4 on the PC. Helper version 0.35.0.

Looking for a plain-language tour of the Google Sheet control plane from a player's point of view? Start with [README.md](README.md). This runbook is the complete technical reference: setup, commands and flags, board details, backups and limits.

## Requirements

- Python 3 (standard library only; no third-party packages).
- A shared Google Sheet with a service-account key stored outside the repository, configured in `sheet.json` (see "Shared Google Sheet section corpus" under Per-song steps).
- Optional services and tools used by the workflow stages:
  - StemDeck 0.23.0 at `http://127.0.0.1:8000`
  - Pi-Stomp v3 running MOD-UI on port 80 and the MOD file manager on port 8081
  - MOD Desktop 0.14.4 on Windows, web GUI at `http://127.0.0.1:18181`
  - ToneAdapt community pages and Tone3000 public capture pages (no account needed)
  - `yt-dlp` with a signed-in Firefox profile for the `youtube` command and Sheet imports
  - Podman or Docker only for building the Stem Cycler, Stem Announcer or mod-host packages

## Quick start

```
git clone https://github.com/mogul/guitar-tone-pipeline.git
cd guitar-tone-pipeline
python guitar_pipeline.py --help
python pistomp_backup.py --help
```

Then follow this runbook from the top. Every workflow stage accepts `--dry-run` and prints its plan without changing StemDeck, the Pi-Stomp, MOD Desktop or `practice.json`.

To import a YouTube URL and run the song workflow with a freshly exported cookie file:

```
python guitar_pipeline.py youtube "https://www.youtube.com/watch?v=..." "Artist - Title"
```

## What is here

| Path | What it is |
| --- | --- |
| `README.md` | Plain-language guide to the Google Sheet control plane and the user-facing workflow. |
| `guitar_pipeline.py` | Python 3 standard-library helper (version 0.35.0). Commands: `lookup`, `search`, `add`, `split`, `sections` (local table, shared Google Sheet map, or StemDeck read-back), `backing`, `rehearsal`, `deploy`, `desktop`, `desktop-rehearsal`, `youtube`, `practice`, `section` and `sync`. `deploy` and `rehearsal` also mirror their Pi-Stomp boards to the local MOD Desktop whenever its installed plugins and folders allow, cleaning stray source blocks and adding each board's Notes documentation; `sync` runs any missing or stale backing, `Practice Backing` and `Rehearsal Backing` deployment stages for synced songs. `add`, `deploy`, `rehearsal`, `desktop` and `desktop-rehearsal` read each `.nam` capture's metadata and print a `NAM capture check` line (drive gain heuristic, loudness, cabinet) and a warning when a distorted rig uses a near-linear capture or an amp-only capture runs without an IR loader. |
| `pistomp_backup.py` | Backs up the Pi-Stomp's custom boards, user files and banks over HTTP, with no SSH needed. |
| `RUNBOOK.md` | This complete technical reference: what to install, per-song steps, the one-command YouTube import, Pi-Stomp setup and update, the Rehearsal Backing board, mod-host patching, the MOD Desktop practice stage, backup and restore, and limits. |
| `stem-cycler.lv2/` | Source for the Stem Cycler LV2 plugin (1.4.0, with per-snapshot pre-roll, separate click/stem run and seek outputs and a click loop-point CV output) used by the Rehearsal Backing board. |
| `stem-announcer.lv2/` | Source, build recipe, host test and eight pre-rendered voice clips for the Stem Announcer LV2 plugin that speaks Rehearsal Backing mix changes. |
| `mod-host-cv-fix/` | Patches, build scripts and installer for the Pi-Stomp mod-host CPU monitor and CV mapping fixes. |
| `hmi-longpress-repeat/` | Patch, build script and installer for the Pi-Stomp HMI `footswitch_chords.py` hold-repeat change. |
| `test_*.py` | Host tests for the helper stages and live Pi-Stomp checks (see each file's header and this runbook for the service it needs). |
| `songs/<Artist - Title>/` | Per-song configuration and tone notes. |

## Song folders and included songs

Each included song folder holds the text files that describe its tone and stage setup:

- `pistomp.txt`: the Pi-Stomp board bundle and the chosen A1/A2 capture file names.
- `tone/tone-notes.md`: the free ToneAdapt rig, the chosen and alternate Tone3000 captures, and loading notes.
- `practice.json` (where present): the recorded workflow state, including the Pi-Stomp deploy, MOD Desktop stage results, Sheet sync hashes and rehearsal deploy results.
- `sections.txt` and `sections.json` (created as needed): the local section table fallback and the reconciled section timings.
- `backing/`, `stems/`, `tone/` `.nam` files and `rehearsal/` (not committed): local audio, captures and rehearsal exports.

Included songs:

- **Green Day - When I Come Around**: `pistomp.txt`, `tone/tone-notes.md`.
- **Lenny Kravitz - Are You Gonna Go My Way**: `pistomp.txt`, `tone/tone-notes.md`, `practice.json`.

Audio stems, exported backing tracks, Tone3000 `.nam` captures, Pi-Stomp backups, MOD Desktop pedalboard bundles and browser cookies are intentionally not in this repository. Tone3000 captures are licensed for personal use and must not be redistributed, and audio, cookies and backups are machine-specific. Run `guitar_pipeline.py add` to download captures into your own song folder.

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

## Notes on paths and captures

This runbook was written for the Windows PC where this pipeline was set up, so it contains Windows paths (including the original `Music\GuitarPipeline` folder). On another machine, create the same song folders with `guitar_pipeline.py add` and pass your own paths where a command shows a local path.

Only separate audio you have the right to use, and do not share stems, backing tracks, `.nam` captures or cookie files. The helper downloads captures directly from Tone3000 into your own song folder.

## What is installed

| Piece | Where | Notes |
| --- | --- | --- |
| StemDeck v0.23.0 | `C:\StemDeck\StemDeck.exe` | Portable app; no installer exists. Keeps its library, models and settings inside `C:\StemDeck\data`. Local API at `http://127.0.0.1:8000`. |
| Pipeline helper v0.35.0 | `C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py` | Python 3 standard library only. `lookup`, `search`, `add`, the backing workflow stages `split`, `sections` (local table, shared Google Sheet map, or StemDeck read-back), `backing`, `rehearsal`, `deploy`, `desktop`, `desktop-rehearsal` and `practice`, `youtube` for one-command URL import with fresh cookies, `section` for Audio File Plus jumps and A/B loops, and `sync` for no-argument Sheet sync that also completes missing Pi-Stomp deployment stages. `deploy` and `rehearsal` mirror their Pi-Stomp boards to the local MOD Desktop after saving when its supported plugins and folders allow. |
| StemDeck YouTube cookies | `C:\StemDeck\data\cookies.txt` | Netscape cookies file refreshed from Firefox profile `firefox:Bret Mogilefsky`; StemDeck's Experimental `YouTube cookies` setting (`cookies_file`) points to it. Previous file is backed up as `cookies.txt.bak`. Keep both out of git, logs and evidence. |
| Song folders | `C:\Users\bmogi\Music\GuitarPipeline\Songs\<Artist - Title>\` | `stems\`, `tone\`, `tone\alternates\`, `tone-notes.md`, `pistomp.txt`; workflow state in `practice.json`, tables in `sections.txt`, manual sections in `sections.json`, exported audio in `backing\`. |
| Pi-Stomp boards | `http://pistomp.local/` | Generic `Practice Backing` board (NAM 2.0 + Audio File Plus 4.2) with one snapshot per song; the older per-song boards remain on stock Audio File v150.22 as fallback, and both Audio File bundles stay installed side by side. |
| MOD Desktop 0.14.4 | `C:\Program Files\MOD Desktop\` | Windows PC practice station with NAM 2.3 and Audio File 160 (Carla). Data, user files and user pedalboards live under the Windows Documents folder's `MOD Desktop` folder; on this PC Documents is OneDrive-redirected, so the live folder is `C:\Users\bmogi\OneDrive\Documents\MOD Desktop`. Web GUI at `http://127.0.0.1:18181`; its user files are `...\user-files\NAM Models` and `...\user-files\Audio Tracks`. |

No account is needed for ToneAdapt community pages or Tone3000 capture downloads. Captures are for personal use only; do not share or redistribute them.

## Per-song steps

### 1. Get the audio

Use a School of Rock copy, a CD rip, or another copy you have the right to use. On this PC, `yt-dlp` is installed:

```
yt-dlp -f "bestaudio[ext=m4a]/bestaudio" -o "source.%(ext)s" "PASTE_SONG_URL"
```

Put `source.m4a` in the song folder and import it in StemDeck. StemDeck reads MP3, WAV, FLAC, OGG, Opus, M4A and MP4. StemDeck's own online search (Settings, Experimental) can also import a link.

#### One-command YouTube import with fresh cookies

StemDeck's Experimental `Online search and link import` setting lets StemDeck import a YouTube URL directly, and its `YouTube cookies` setting accepts a Netscape cookies.txt path. On this PC that path is `C:\StemDeck\data\cookies.txt` (the file must stay inside StemDeck's `data` folder); the previous file is backed up as `C:\StemDeck\data\cookies.txt.bak` before every refresh. Neither file belongs in the workspace, git or the public repo, and cookie contents are never printed to logs or evidence.

Run the whole workflow with just the URL and the song name:

```
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" "PASTE_SONG_URL" "Artist - Title"
```

The explicit subcommand form is equivalent and also accepts options:

```
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" youtube "PASTE_SONG_URL" "Artist - Title"
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" youtube "PASTE_SONG_URL" "Artist - Title" --dry-run
```

What `youtube` does, in order:

1. Reads StemDeck's `GET /api/settings`. The cookies path is `--cookies` if given, else StemDeck's saved `cookies_file`, else `C:\StemDeck\data\cookies.txt`.
2. Refreshes that file from the Firefox profile (default `firefox:Bret Mogilefsky`, override with `--browser`). The helper resolves a Firefox Profile Group display name through Firefox's `Profile Groups\*.sqlite` database to the profile folder (`...\Profiles\6qxq1l9n.default-release`) and runs `yt-dlp --cookies-from-browser "firefox:<profile folder>" --cookies "<cookies.txt>" --simulate --skip-download` with a local `data:` URL so only the cookie jar is written. Firefox must be logged into YouTube; the helper checks the refreshed file has youtube.com cookies and replaces it atomically after backing up the old one.
3. Points StemDeck's Experimental `YouTube cookies` setting at the refreshed file with `POST /api/settings` (`cookies_file`) when it differs, then verifies the setting was saved.
4. Creates the song folder (`Artist - Title`) with `tone\`, `tone\alternates\` and `stems\` if it does not exist yet.
5. Submits the URL to StemDeck (`POST /api/jobs`) and waits for separation, recording the job in `practice.json` and reusing a recorded active or done job on reruns.
6. Continues the existing pipeline stages: `sections` (skipped when `sections.txt` is absent or with `--skip-sections`), `backing` (no-guitar FLAC), and `deploy` to the Pi-Stomp. Tone captures from `add` must exist before `deploy`.

Verified on 2026-12-24: the refreshed `C:\StemDeck\data\cookies.txt` from `firefox:Bret Mogilefsky` let `yt-dlp` resolve and download the 179.8 s Opus audio for `https://www.youtube.com/watch?v=i8dh9gDzmz8` (2,851,325 bytes), the URL whose earlier StemDeck imports failed with `HTTP Error 403: Forbidden`; StemDeck's `cookies_file` now reads `C:\StemDeck\data\cookies.txt`.

### 2. Separate and practice in StemDeck

1. Start `C:\StemDeck\StemDeck.exe`. The first launch downloads FFmpeg, the separation model and (on NVIDIA) CUDA support, once.
2. Add the song and split it into six stems: vocals, drums, bass, guitar, piano, other.
3. In Practice mode, solo Guitar to learn the part, then mute it and play along with the rest.
4. Drag across the waveform to loop a phrase. Slow to 0.75x or 0.50x without changing pitch. Add a click and count-in when useful.
5. Export stems (`Export` > every part as a zip) into the song's `stems\` folder if you want them next to the tone.

StemDeck keeps its library in `C:\StemDeck\data\jobs`. To keep it with your songs, choose `C:\Users\bmogi\Music\GuitarPipeline` in Settings > StemData location instead.

### 3. Look up the rig for free on ToneAdapt

Open the song's ToneAdapt community page, for example:
`https://www.toneadapt.com/community/are-you-gonna-go-my-way--lenny-kravitz--riff--distorted--guitar`

The community page loads without an account or subscription and lists guitar, pickups, amp, pedals and knob settings. Ignore the paid "Adapt to my gear" button.

From a terminal:

```
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" lookup "PASTE_TONEADAPT_URL"
```

### 4. Find and add the Tone3000 captures

Search Tone3000 with words from the song and the amp:

```
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" search "amp or song words"
```

Pick by the rig, not by ear: prefer a capture named for the song or album, built on the same amp and cabinet, with gear `amp-cab` (it already includes a cabinet, which suits the flat-response Headrush FRFR speaker). Tone3000 lists each model as **A2** (newer architecture) or **A1** (older architecture). This Pi-Stomp runs NAM plugin 2.0, which loads both A2 and A1 captures; its stock plugin 1.0.1 loaded A1 only. Pick the A2 capture for the best match, and also pick A1 captures when the search shows them (often the same tone has an A1 twin of the same model). Note the `tone_id:model_id` pairs, then build the song folder:

```
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" add "Artist - Title" ^
  --toneadapt "TONEADAPT_URL" ^
  --pick TONE_ID:MODEL_ID --alt TONE_ID:MODEL_ID --alt TONE_ID:MODEL_ID
```

This creates the song folders, downloads the `.nam` files, and writes `tone-notes.md` and `pistomp.txt`.

Tone3000 `.nam` files record a gain heuristic (0..1, higher means more drive and compression), a loudness in dB with a standard input, and a gear type: `amp_cab` already includes a speaker cabinet, while `amp` needs an IR loader after NAM. `add`, `deploy`, `rehearsal`, `desktop` and `desktop-rehearsal` print a `NAM capture check:` line with the capture name, architecture, gear and cabinet, gain heuristic and loudness. They warn when ToneAdapt rates the tone Distorted, Crunch or Overdrive and the chosen capture's gain heuristic is below 0.2 (near-linear, so it stays nearly clean with little sustain), or when an amp-only capture runs in this chain without an IR loader. `add` writes the check and any warning into `tone-notes.md`; `deploy` records them as `verification.nam_capture` and `verification.tone_warnings` in `practice.json`. Pick a driven capture for a distorted rig even if its name mentions the right amp: for example, capture 72212/598076 (`GIBS GA5 SKYLARK CRUNCH`) has a gain heuristic of 0.056 and loudness -19.87 dB, while capture 64049/515504 (`Skylark Coles Center`) has 0.753 and -14.69 dB.

### 5. Backing track, sections and per-song snapshot (helper v0.35.0)

Put the song's split audio in StemDeck first, or keep an existing done StemDeck job. The helper records the job and all later state in the song folder's `practice.json`. Every stage accepts `--dry-run` and prints its plan without changing StemDeck, the Pi-Stomp or `practice.json`.

Pi-Stomp screen labels omit the artist and abbreviate the song title to the uppercase initials of its words: `Lenny Kravitz - Are You Gonna Go My Way` becomes `AYGGMW`, and `Green Day - When I Come Around` becomes `WICA`. The `Practice Backing` snapshot uses that label, the `Rehearsal Backing` snapshots use `Whole - Rehearsal - AYGGMW` and `<section> - Rehearsal - AYGGMW`, and the MOD Desktop snapshot matches the `Practice Backing` label. Deploying a song that still has a snapshot under its old full `Artist - Title` or bare-title name creates the abbreviated scene and removes the stale full-name snapshot.

Paste your section table from Google Docs into `sections.txt` in the song folder. Tab, comma or pipe columns work; the header row and blank rows are skipped. Use `Name` and integer `Measures` columns, for example:

```
Name     Measures
Intro    16
Verse    16
Chorus   6
...
```

The `sections` stage reads StemDeck's beat grid from `GET /api/jobs/{id}/beats` and applies its bar-mark regions, pickup and meter changes. Bar boundaries come from the grid; the first section always starts at 0.0 s (so it includes any pickup) and the last ends at track duration. The last short grid bar is treated as partial and must be reconciled explicitly: a table of 124 full bars folds the final partial bar into its last section, and a table of 125 counts it as a bar. When the table's total does not match, the helper prints both counts and the first boundaries and stops without sending a PATCH.

```
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" split "Artist - Title" --job JOB_ID
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" split "Artist - Title" --audio "C:\path\to\source.m4a"
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" split "Artist - Title" --url "PASTE_AUDIO_URL"
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" split "Artist - Title" --cancel
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" sections "Artist - Title" --table sections.txt
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" backing "Artist - Title" --format flac
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" deploy "Artist - Title"
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" rehearsal "Artist - Title" --section "Chorus"
```

- `split` uploads local audio or submits a URL to StemDeck, polls `GET /api/jobs/{id}` and records the job id. A recorded job that is active is resumed; a recorded done job is reused. Cancel only with `--cancel`. A recorded failed job is replaced only when you pass a new `--audio` or `--url`.
- `sections` writes only on a complete reconciliation. It PATCHes `GET/PATCH /api/jobs/{id}/sections` with `id`, `name`, `start`, `end`, `color`, inferred `kind` and `locked: true`, checks that the response says `sections_source: manual`, and saves `sections.json`. Re-running an unchanged table sends no PATCH.
- `backing` exports every job stem except `guitar` at gain 1 through `GET /api/jobs/{id}/mixdown.flac` (or `.mp3` with `--format mp3`). Add `--omit drums` (repeatable) for a band mix without drums. It refuses if the job has no guitar stem, saves the file under `backing\` with the song name and omitted stems in its name, and records its path and SHA-256 in `practice.json`. Re-running an unchanged backing reuses the file; different omit sets each keep their own file.
- `deploy` uploads the chosen `.nam` to Pi-Stomp `NAM Models` and the backing file to `Audio Tracks` through the MOD file manager on port 8081 (multipart `file[]`), skipping a file whose name and byte size already match. It loads `Practice Backing`, sets both paths through MOD-UI `patch_set`, sets Audio File Volume 100, Host Sync 0, Loop Mode 1, Quad Channels 0, Seek 0, Loop Start 0, Loop End 100 and Keep Loop On Track 0 through `param_set`, and disables Audio File with `param_set :bypass 1` (MOD-UI records its designated `Enabled` port at 0 and the plugin as bypassed). While the backing loads, Audio File Plus is kept enabled and the helper polls its live `length`, `position` and other outputs before the final bypass and snapshot save, so the song snapshot stores the plus port defaults; `:bypass` is sent again after the output poll so the saved snapshot ends bypassed. The NAM plugin's input and output levels stay as the board base: the `Default` snapshot's levels while the board still has one, otherwise the board's first snapshot's levels. Because MOD-UI drops MIDI addressings on designated ports such as `Enabled` when it loads a saved bundle, `deploy` repeats the footswitch D MIDI learn (temporarily adding the TouchOSC loopback MIDI device, sending CC 63 on channel 14, then restoring the original device list) before saving. It creates a snapshot named with the song's uppercase title abbreviation (for example `AYGGMW`) with `snapshot/saveas`, or updates the same-name snapshot with `snapshot/save` on a rerun (never a duplicate). It then removes an empty `Default` snapshot and any older snapshot carrying the full `Artist - Title` or bare-title label for the same song through `/snapshot/remove`: it loads the song snapshot first, removes the stale entries from highest index down, and reloads the song snapshot at its shifted index afterwards, because MOD-UI leaves the current snapshot id unchanged when an earlier snapshot is removed. The board therefore opens on the abbreviated song snapshot without either the empty `Default` snapshot, whose empty NAM model and Audio File paths left the board unprocessed with no backing, or a stale full-name scene. It saves the `Practice Backing` bundle, reads back `snapshots.json` (and the main TTL) from `pack_bundle` and verifies the snapshot list holds no `Default`, `current` points at the song snapshot and the song snapshot keeps the base NAM levels, saves a fresh Pi-Stomp backup under `backups\pistomp-<UTC time>` (short dated folder so deep NAM model paths stay under Windows' 260-character limit), and restores the previously current board. Snapshot index, file paths, upload results, the NAM capture check and any tone warnings, and verification output are recorded in `practice.json`.
- `practice` runs `split`, `sections`, `backing` and `deploy` in order in one command. Finished stages skip. Use `--skip-sections` to leave the saved sections unchanged when no reconciled table is available yet. `--nam` overrides the capture chosen from `pistomp.txt` or the song's `tone\` folder, and `--backing` overrides the recorded backing.

#### Shared Google Sheet section corpus

The preferred section source is one shared Google Sheet with a `Cover` tab and one map tab per charted song. The helper reads it directly through the Google Sheets API using a service-account key; the local `sections.txt` table remains an offline fallback.

Cover headers (first row): `Artist`, `Song`, `Documented bpm`, `Method app link`, `Source link`, `Song map tab`, plus optional `StemDeck job` and `Notes`. Put the YouTube URL (or a `HYPERLINK` formula) in `Source link` and the exact map-tab title in `Song map tab`.

Each map tab starts with a header row containing `Section` and `Bars`, then one row per section in song order. Extra columns to the right (Lead, Rhythm, Bass, Vocals, Notes) are for the band and are ignored by the helper. The helper selects the Section and Bars columns by header, skips a row when either cell is blank, skips `Total`, `Totals` or `Sum` rows by label, requires a positive integer in `Bars`, and rejects duplicate section names. Sheet reads require the header row; the headerless two-column fallback is only for local files.

One-time setup: create a Google Cloud project, enable the Google Sheets API, create a service account and download its JSON key outside the repository, then share the Sheet with the service-account email as Viewer (Editor only if you use `--to-sheet`). Save the Sheet ID or URL and key path in `C:\Users\bmogi\Music\GuitarPipeline\sheet.json`:

```json
{"spreadsheet": "SHEET_ID_OR_URL", "cover_tab": "Cover", "key_file": "C:\\path\\outside\\repo\\service-account.json"}
```

Keys and tokens never print. Never commit the key file or `sheet.json`.

```
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" youtube --from-sheet "Artist - Title" --skip-sections
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" sections "Artist - Title" --from-sheet --dry-run
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" sections "Artist - Title" --from-sheet
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" sync
```

- `youtube --from-sheet "Artist - Title"` takes the Source link and Cover values from the Cover tab, records them in `practice.json`, and imports the song. Pass `--skip-sections` when the map tab is not ready or the bar grid still needs fixing.
- `sections --from-sheet "Artist - Title"` resolves the Cover row and map tab, reconciles the Section/Bars rows against StemDeck's grid, PATCHes the sections and writes `sections.json` with `source: "sheet"`, the spreadsheet id, tab name, Cover values (including documented bpm) and a hash of the rows. Documented bpm is stored only; boundary times still come from StemDeck's bar grid.
- `sync` takes no arguments. It reads Cover, imports songs whose folder or StemDeck job is new, re-reads map tabs whose Section/Bars rows or Cover values changed, and then checks each song's recorded Pi-Stomp stages. A song whose recorded backing is missing or from another StemDeck job, whose recorded `Practice Backing` deploy is missing, stale or uses another backing or capture, or whose recorded `Rehearsal Backing` deploy is missing, uses another capture or job, or no longer matches `sections.json` runs the missing stages in order `backing`, `deploy`, `rehearsal`; those `deploy` and `rehearsal` runs mirror their saved boards to the local MOD Desktop in turn. Only a song whose Sheet sections and both Pi-Stomp deployments are recorded as current reports `up to date`. `sync --dry-run` prints `would deploy` for those songs without calling the stages or writing `practice.json`. Each song's last synced Cover and map hashes live in its `practice.json` under `sheet_sync`.
- StemDeck duplicate bar marks at the same beat collapse to the last mark in listed order, matching StemDeck's bar-grid behaviour; the helper prints how many were collapsed. Green Day's duplicate beat-3 mark collapses instead of stopping (the 328-beat test fixture yields 120 bar starts).
- A detected bar grid can split 4/4 bars into 2/4 regions or double the beat density, so its bar count disagrees with the map tab. Correct the bar marks in StemDeck's grid editor (or back up and edit `stems\beats.user.json`) until the grid has the map tab's measure count, then rerun `sync`; the helper never edits a beat grid itself. Lenny Kravitz (job `b00ad1446e4c`, one 4/4 mark at beat 5) has 114 bar starts and Green Day (job `202218bbdeda`, 4/4 until beat 245 then 8-beat bars for the doubled tail) has 71; both reconcile with their map tabs.

For a song with no Method-app chart, turn on StemDeck's **Detect structure** before import, review the Sections ribbon and save it as manual, then read the sections back:

```
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" sections "Artist - Title" --from-stemdeck
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" sections "Artist - Title" --from-stemdeck --to-sheet
```

Read-back requires a done job with unique non-empty section names. By default the first start is 0.0 s, the last end is the track duration, and each internal edge snaps to the nearest bar start; add `--exact` to keep StemDeck's seconds, or `--allow-auto` to accept automatic sections. It writes local `sections.json` (`source: "stemdeck"`), prints each boundary's shift, and prints a tab-separated `Section`/`Bars` block plus Cover row values for pasting. With `--to-sheet` and Editor access the helper creates or fills only blank map and Cover cells; it refuses to overwrite existing Section/Bars content or nonblank Cover cells and never touches player columns.


One-command run for a song whose table reconciles:

```
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" practice "Artist - Title"
```

On the Pi-Stomp select `Practice Backing` on the board menu, then long-press A or B to pick the song snapshot. Each song snapshot starts with the backing off. A click of footswitch D toggles Audio File Plus `Enabled`, pausing or resuming the backing; A/B long-press navigates snapshots, C stays free (and long-press C opens the tuner). Each song snapshot stores both file paths, its NAM levels, Audio File Volume, `Enabled 0`, Host Sync 0, Loop Mode 1, Seek 0, Loop Start 0, Loop End 100 and Keep Loop On Track 0. Loop Mode stays on, so Audio File Plus repeats the whole file until `section` sets a cue.

### 6. Put the captures on the Pi-Stomp v3

1. Connect the Pi-Stomp to the same Wi-Fi and open `http://pistomp.local:8081/` (MOD File Manager).
2. Open `NAM Models`, upload the chosen `.nam` (and any alternates) from the song's `tone\` folder. Spaces and brackets in the file name are fine; subfolders are walked too.
3. Open `http://pistomp.local/`, add **Neural Amp Modeler**, connect `capture_1` to its input and its output to `playback_1` and `playback_2`, then pick the capture in the plugin's **Neural Model** list.
4. An `amp-cab` capture needs no cabinet IR. Add an IR loader only when a capture is `amp` only.
5. Set the NAM plugin's Input Lvl and Output Lvl so the meter stays out of the red, then save the pedalboard under the song's uppercase title abbreviation (for example `AYGGMW`) or use the `Practice Backing` board with `deploy`, and add it to a bank (`Banks`).
6. To switch song boards on stage, load the bank in the Pi-Stomp menu or with the hardware buttons.
7. Back up the Pi-Stomp now and then; use the HTTP backup script below (no SSH needed) or System Menu > Backup > Backup to a USB drive (on OS 3.4.2; older images name the tile or menu Pedalboard Management). Both cover saved boards, NAM models and other user files.

#### A1 and A2 captures on the Pi-Stomp

Tone3000 `.nam` files are trained in two architectures: A2 (newer, file header version 0.7.0) and A1 (older, version 0.5.4). This Pi-Stomp runs pi-Stomp OS 3.4.2 with Neural Amp Modeler plugin 2.0, which loads both; the original v3.0.3 image's stock plugin 1.0.1 rejected A2 files (the model dropped out right after selection and the MOD-UI read-back came back empty). The plugin 2.0 bundle is from Tree Fall Sound's factory plugin archive (`https://www.treefallsound.com/downloads/lv2plugins.tar.gz`, the `neural_amp_modeler.lv2` bundle with `lv2:minorVersion 2`, `lv2:microVersion 0`), and pi-Stomp OS 3.2+ images ship NAM 2.0.

- To check what the device takes, select a capture in MOD-UI and look at the model name shown on the NAM plugin; if it clears itself, the file was rejected. Or export the saved board bundle (see Scripted setup and checks below) and read `effect-0/effect.ttl`.
- The device originally ran pi-Stomp v3.0.3 (System Info, build v3.0.3-251212), built from the OS 3.1-and-older legacy image (Debian 12 bookworm); it was reflashed and updated to pi-Stomp OS 3.4.2 on 2026-12-22 (see Update from the v3.0.3 legacy image below). That legacy image has no update entry in its System menu and no default SSH password; the `pistomp` password in the newer manual belongs to OS 3.2+ images. The package repository behind `pistomp-recovery` (suite `trixie`) targets OS 3.2+ and does not suit the bookworm install, so do not run that apt upgrade on it. Pi-Stomp OS 3.2+ is a separate image flashed to the SD card, with user data restored from a backup (`https://treefallsound.github.io/pistomp-manual/building/software-install/`).
- The NAM plugin alone updates over MOD-UI's plugin installer without SSH:
  1. Remove NAM from the live graph so the bundle is not in use: `GET http://pistomp.local/effect/remove//graph/nam`.
  2. Extract `neural_amp_modeler.lv2/` from the factory archive and pack it as a `.tar.gz` whose top-level entry is `neural_amp_modeler.lv2/` (not `.lv2/neural_amp_modeler.lv2/`).
  3. `curl -X POST -H "Content-Type: application/gzip" --data-binary @nam2-bundle.tar.gz http://pistomp.local/effect/install/`. A successful reply lists the NAM URI under `installed`; without removing the live NAM first it answers `Plugin is currently in use, cannot remove`. `GET /effect/get?uri=http%3A%2F%2Fgithub.com%2Fmikeoliphant%2Fneural-amp-modeler-lv2` then shows `"version": "2.0"` and the extra `Quality` control port.
  4. Rebuild the live board (see Scripted setup below) and select the A2 capture; the board files in `/home/pistomp/data/.pedalboards/` are untouched until saved.
- A2 captures in the "Full" size use more CPU; lower the NAM plugin's `Quality` control (port index 6, `quality_scale`) or pick an A1 capture if XRUNs appear.

### 7. Practice on the PC with MOD Desktop 0.14.4

MOD Desktop 0.14.4 is the second practice station on the Windows PC beside the Pi-Stomp. It loads the same generic `Practice Backing` board with NAM 2.3 (NAM from the mod-audio fork, A2 captures supported) and Audio File 160 (Carla). The older 0.0.12 build shipped NAM 1.0, which cannot load the A2 `.nam` captures; install 0.14.4 before staging a song.

#### Device choice and start

1. Start `C:\Program Files\MOD Desktop\mod-desktop.exe`.
2. In the MOD Desktop window choose `ASIO::Focusrite USB ASIO`, buffer 128 and Duplex, then press Start. Do not choose `MOD Desktop` ASIO or JackRouter; `WDM-KS::Analogue 1 + 2` is the fallback input device if ASIO is unavailable.
3. Open `http://127.0.0.1:18181`. MOD Desktop fixes the sample rate at 48000 Hz and the buffer choices are 64, 128 and 256 frames.

#### Paths

MOD Desktop keeps its data in the Windows `Documents\MOD Desktop` folder. On this PC Documents is redirected to OneDrive, so the live folders are:

- Data: `C:\Users\bmogi\OneDrive\Documents\MOD Desktop`
- User files: `C:\Users\bmogi\OneDrive\Documents\MOD Desktop\user-files` (`NAM Models` and `Audio Tracks`)
- User pedalboards: `C:\Users\bmogi\OneDrive\Documents\MOD Desktop\pedalboards` (`Practice_Backing.pedalboard`, `Rehearsal_Backing.pedalboard`)

The helper asks Windows for the real Documents folder and also honors `MOD_DESKTOP_DIR`, `MOD_DATA_DIR`, `MOD_USER_FILES_DIR` and `MOD_USER_PEDALBOARDS_DIR` when set, matching the env vars the MOD Desktop launcher gives its own processes, and CLI overrides `--mod-desktop-dir`, `--mod-data-dir`, `--user-files` and `--pedalboards-dir`.

#### Stage the song for the PC

`deploy` and `rehearsal` mirror their saved Pi-Stomp boards to the local MOD Desktop automatically after the Pi-Stomp save succeeds. The standalone commands can stage either board without touching the Pi-Stomp:

```
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" deploy "Artist - Title"
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" rehearsal "Artist - Title"
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" desktop "Artist - Title" [--dry-run]
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" desktop "Artist - Title" --bundle-source "C:\Users\bmogi\Music\GuitarPipeline\backups\pistomp-20261223-085737"
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" desktop-rehearsal "Artist - Title"
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" desktop-rehearsal "Artist - Title" --rehearsal-bundle-source "C:\Users\bmogi\Music\GuitarPipeline\backups\pistomp-20261227-011550"
```

- Capability check: before writing, a mirror reads the installed MOD Desktop (`--mod-desktop-dir`, `MOD_DESKTOP_DIR`, or `C:\Program Files\MOD Desktop`), requires `plugins\neural_amp_modeler.lv2\neural_amp_modeler.ttl` to report `lv2:minorVersion` 2 or higher, scans `plugins\*.lv2\manifest.ttl` for plugin URIs, and resolves the Documents/OneDrive `MOD Desktop` data, `user-files` and `pedalboards` folders (or `MOD_DATA_DIR`, `--user-files` and `--pedalboards-dir`). It needs Neural Amp Modeler and either stock Audio File or Audio File Plus. If the install, a required plugin or a folder is missing, the mirror records `skipped` with its reason under `desktop_mirror.practice` (or `rehearsal.desktop`) and leaves MOD Desktop untouched; the Pi-Stomp deployment still completes. A real write or verification failure records `failed` with its error.
- Practice Backing mirror: resolves the song's chosen `.nam` and backing from `practice.json` (`nam`, falling back to `pistomp.txt`, and `backing_last`; `--nam` and `--backing` override them), copies them into `...\user-files\NAM Models\` and `...\user-files\Audio Tracks\` (skipping identical files), rewrites every snapshot path from `/home/pistomp/data/user-files/...` to the Windows user-files paths, drops an empty `Default` snapshot, and updates or creates the snapshot named with the song's uppercase title abbreviation. It converts Audio File Plus TTls and snapshot ports to stock Audio File when needed, keeps only the `nam` and `audiofile` plugin blocks and their five canonical connections (dropping any other source block, port, arc or addressings entry), keeps NAM Input/Output levels and `quality_scale` 1, sets the song snapshot's Audio File to bypassed `true`, `enabled` 0, `volume` 100, `host_sync` 0 and `loop_mode` 1, and writes `...\MOD Desktop\pedalboards\Practice_Backing.pedalboard` (replacing it when its content changes and leaving it untouched otherwise; when MOD Desktop holds its loaded pedalboard folder open on Windows the files update in place). Every snapshot is pruned to `nam`, `audiofile` and `notes` and given the board-specific Practice Backing Notes text and font height 20. The source bundle comes from `GET .../pedalboard/pack_bundle/?bundlepath=/home/pistomp/data/.pedalboards/Practice_Backing.pedalboard` on the Pi-Stomp (read-only), or `--bundle-source` with a local backup folder, `.pedalboard` folder or `.tar.gz`/`.zip` when offline. It prints the `NAM capture check:` line and any tone warning, verifies saved `snapshots.json`, both staged files, the three plugin blocks (NAM, Audio File, Notes), exactly five connections, no stray snapshot data and the board note in every snapshot, TTL title `Practice Backing`, then records the `desktop` block in `practice.json` (and `desktop_mirror.practice` when run by `deploy`) with the capture check in `nam_capture`, `removed_instances`, `blocks`, `note` and `tone_warnings`.
- Rehearsal Backing mirror: fetches `Rehearsal_Backin.pedalboard` from the Pi-Stomp (`--rehearsal-bundle-source` or `--rehearsal-bundle` overrides), copies the NAM file and every audio file referenced by the song's recorded rehearsal sets into the Windows user-files folders, and writes `...\MOD Desktop\pedalboards\Rehearsal_Backing.pedalboard`. It adapts the board to the plugins the install has: Audio File Plus players stay when Audio File Plus is installed, otherwise they convert to stock Audio File (dropping Seek, Loop Start, Loop End, Keep Loop On Track, View, Quad Channels and CV-out ports); Stem Cycler and Stem Announcer instances, their connection arcs and addressings are dropped when those plugins are absent and kept when installed; any other source plugin block, arc or addressings entry is dropped and recorded under `removed_instances`, so stray sample-board components cannot survive. Other songs' snapshots are retained with their NAM and audio paths rewritten, stale old-name snapshots for this song are removed, and this song's snapshots are rebuilt in whole-then-section order from `practice.json` (`Whole - Rehearsal - WICA`, `Intro - Rehearsal - WICA`, and so on) with NAM levels, Windows NAM/audio paths, all four players bypassed `true` with `enabled` 0 and `volume` 100 (plus recorded loop/seek defaults when Audio File Plus is kept), and the board current snapshot set to the song's whole snapshot. Every snapshot is pruned to the kept plugin instances plus `notes` and given the board-specific Rehearsal Backing Notes text and font height 20. The stage names the TTL `Rehearsal_Backing.ttl`, updates `manifest.ttl`, filters `addressings.json` to the kept instances, verifies saved TTL title, the exact plugin block set, canonical connections (all 11 plus any installed announcer outputs), snapshot order/current/player paths, no stray snapshot data and the board note in every snapshot, and records `rehearsal.desktop` and `desktop_mirror.rehearsal` in `practice.json` along with the capture check, `removed_instances`, `blocks`, `note` and any tone warning.
- Board documentation notes: both mirrored boards include the MOD Notes plugin (`http://open-music-kontrollers.ch/lv2/notes#notes`, instance `notes`) as an unconnected documentation panel; Notes has no audio ports, so it is deliberately not wired and the verification forbids any arc to it. The Practice note sits right of the chain at canvas `(1240, 400)` and the Rehearsal note above the players and wires at `(1420, 70)`; both use font height 20 and stay under the plugin's roughly 450-character limit. The Practice text names its signal chain, snapshots, NAM controls and Audio File controls; the Rehearsal text names its signal chain, song/section snapshots, NAM controls and the four players' On/Off and Volume controls, including that section snapshots swap only the click file and stems start at 0. Every snapshot stores the same `#text` string and `#fontHeight` value so switching snapshots never restores the old copied NAM sample instructions, which the mirror overwrites with the board's own text.
- Live check: when MOD Desktop answers at `127.0.0.1:18181`, the Practice Backing mirror checks `/pedalboard/list` shows `Practice Backing` unbroken, loads the song snapshot and confirms a non-empty NAM `patch_set` echo and Audio File `length` and `num_channels` above 0. The Rehearsal Backing mirror loads `Rehearsal Backing`, loads another snapshot then the whole snapshot to force path echoes, loads the first section snapshot to check its changed click path echo, and confirms all four Audio File players report `length` and `num_channels` above 0. It records the live result or records that the app was not answering. A running MOD Desktop caches its pedalboard list; the helper nudges that cache when a newly written board is not listed yet. The mirrors never write to the Pi-Stomp or its backups.

#### Daily use on the PC

1. Run `deploy`/`rehearsal` or the standalone `desktop`/`desktop-rehearsal` command for the song (rerun after changing the capture, backing or sections; matching files skip and the snapshots update in place).
2. Open `http://127.0.0.1:18181`, choose `Practice Backing`, then pick the snapshot named with the song's uppercase title abbreviation. The yellow Notes panel right of the chain lists the signal chain and the NAM and Audio File controls; it is documentation only and has no audio connections.
3. Click the Audio File plugin's power/bypass toggle to start the backing, and click it again to pause. The snapshot starts bypassed, so nothing plays until the click.
4. Plug the guitar into the Scarlett input 1 and listen on the 2i2 outputs. The NAM capture provides the guitar tone; the same song snapshot still works on the Pi-Stomp unchanged.
5. For rehearsal on the PC choose `Rehearsal Backing` and the whole or section snapshot for the song. The yellow Notes panel above the chain lists the signal chain and each player's On/Off and Volume controls, including that section snapshots swap only the click file and stems start at 0. With stock MOD Desktop the Stem Cycler and Stem Announcer are absent, so enable the drums, bass, vocals and click Audio File players you want with their power/bypass toggles; all four start bypassed. Stock Audio File has no seek or loop, so section snapshots only change the short click file while the shared stems still start at 0; use the Pi-Stomp for full section loops and mix recall.

## Practice Backing board layout

The generic `Practice Backing` board is saved at `/home/pistomp/data/.pedalboards/Practice_Backing.pedalboard` alongside the per-song boards. Existing boards, banks, prior backups and boot-last are untouched; choose `Practice Backing` on the board menu yourself.

- Plugins: Neural Amp Modeler 2.0 (`nam`) and Audio File Plus 4.2 (`urn:danmigdev:audiofile-plus`) on the Pi-Stomp; stock Audio File v150.22 remains installed for the older per-song boards. The board has no empty `Default` snapshot: each song gets its own snapshot named with its uppercase title abbreviation (for example `AYGGMW`), starting at snapshot 0, and the board opens on it.
- Wiring: `capture_1` -> `nam/input`; `nam/output` -> `playback_1` and `playback_2`; `audiofile/lv2_audio_out_1` -> `playback_1`; `audiofile/lv2_audio_out_2` -> `playback_2`.
- Audio File Plus: Loop Mode on, Host Sync 0, Volume 100, Quad Channels 0, Seek 0, Loop Start 0, Loop End 100, Keep Loop On Track 0. Each song snapshot sets Enabled 0 (Audio File Plus bypassed).
- Footswitch D click: MIDI learn bound Audio File `Enabled` to MIDI channel 14 (stored 0-based as channel 13), CC 63. A click pauses or resumes the backing. A/B long-press keeps snapshot navigation, and footswitch C click stays free (long-press C is the tuner). This board adds no Loop Mode binding.
- The saved binding lives in `Practice_Backing.ttl` as `midi:binding` inside `<audiofile/enabled>`; `addressings.json` on this MOD-UI version holds only `{ "/bpm": [] }`. Verify both after saving a board.
- A physical click of footswitch D on the Pi-Stomp is the final field check; the helper verifies the saved snapshot, paths, Enabled 0 and MIDI binding.

## Audio File Plus for section jumps and A/B loops

Two Audio File bundles now live on the Pi-Stomp side by side without touching the stock one:

- Stock `audiofile.lv2` (`http://kxstudio.sf.net/carla/plugins/audiofile`, Audio File 150.22) remains installed for the older per-song boards.
- Audio File Plus 4.2 (`urn:danmigdev:audiofile-plus`) is built from `github.com/danmigdev/Carla`, branch `audio-file-loop-seek`, commit `6d86dee9` (mod-plugin-builder recipe pin `3b676a64`) and installed at `/home/pistomp/.lv2/audiofile-plus.lv2/audiofile-plus.so`. The effect list grew from 683 to 684 entries; `/effect/get?uri=urn%3Adanmigdev%3Aaudiofile-plus` reports version 4.2, binary path and ports.

`Practice Backing` was rebuilt in place: the stock `/graph/audiofile` plugin was removed and Audio File Plus added at the same instance path, then the two audio outputs were reconnected and the song snapshot, `Default` snapshot and footswitch D MIDI learn were rebuilt. The bundle now names `<urn:danmigdev:audiofile-plus>` in `Practice_Backing.ttl` and `effect-1/effect.ttl`; all 26 saved boards still load, and the stock Audio File plugin is still selectable for other boards.

Audio File Plus ports used by the helper:

| Port | Index | Meaning |
| --- | --- | --- |
| `seek` | 18 | One-shot playhead jump, 0-100% of file length (default 0). |
| `loop_start` | 19 | A/B loop start, 0-100% (default 0). |
| `loop_end` | 20 | A/B loop end, 0-100% (default 100). |
| `keep_loop_on_track` | 21 | 1 starts a newly loaded track at loop start; 0 starts at 0 (default 0). |

Seek and loop settings apply only while Host Sync is 0. Setting `loop_start` or `loop_end` while Loop Mode is on restarts playback from loop start. Hidden ports 22 `view_start` and 23 `view_end` are display-only. The plugin streams files over 30 s through a 6 s ring buffer, so a far jump flushes the buffer and can play silence until it refills.

### Build and install Audio File Plus

The Pi-Stomp's own web endpoint has no SSH access, so the aarch64 plugin was cross-built in a Debian bookworm container with the aarch64 cross compilers and `libsndfile1-dev:arm64` / `liblilv-dev:arm64`; the Pi-Stomp OS was not modified. From the fork checkout:

```
make msys2fix
make -j4 HAVE_DGL=false HAVE_FFMPEG=false HAVE_FLUIDSYNTH=false HAVE_HYLIA=false \
  HAVE_LIBLO=false HAVE_PYQT=false HAVE_YSFX=false HAVE_X11=false USING_JUCE=false \
  NOOPT=true audiofile-plus
```

The build writes `bin/audiofile-plus.lv2/` with an aarch64 `audiofile-plus.so`, TTLs, manifest and modgui. Pack the bundle directory into a gzip tar whose top directory is `audiofile-plus.lv2`, then install it through MOD-UI:

```
curl -X POST -H "Content-Type: application/gzip" --data-binary @audiofile-plus-bundle.tar.gz http://pistomp.local/effect/install/
```

The install endpoint answers `installed: ["urn:danmigdev:audiofile-plus"]`, `bundles: ["audiofile-plus.lv2"]`. The saved installation archive from this build is `C:\Users\bmogi\Music\GuitarPipeline\backups\audiofile-plus-bundle-6d86dee9.tar.gz` (SHA-256 `b79ba881fa9193359f7db86a8808fab53a209e56b627bc2024ace915ee14bdef`).

### Jump and A/B loop with `section`

Use the `sections.json` written by the `sections` stage (`Name`, `start` and `end` in seconds); each value maps to `round(100 * seconds / length, 6)` using the live Audio File Plus `length` output. One section name jumps to its start with Loop Mode reset to full track; a second name sets an A/B loop from the first section's start to the second section's end.

```
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" section "Artist - Title" "Verse"
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" section "Artist - Title" "Verse" "Chorus" --keep-loop-on-track
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" section "Artist - Title" "Verse" --sections "C:\path\to\sections.json" --verify-seconds 2.0
```

- `section` loads `Practice Backing` and the song snapshot when needed, enables Audio File Plus, sets Host Sync 0, Loop Mode 1, Keep Loop On Track 0 (or 1 with `--keep-loop-on-track`), Loop Start/Loop End (0/100 for a single-section jump, start/end percent for A/B), then sends Seek and reads back the port values and playhead samples. `--no-enable` skips enabling and the motion check; `--dry-run` prints the plan only.
- MOD-UI/mod-host ignores a port write equal to that port's previous value, so `section` nudges Seek to another value before writing the target; otherwise a repeated jump to the same section after loop edits reset the transport would not move the playhead.
- For the 215.353 s Are You Gonna Go My Way backing, 32.000 s maps to 14.859323%, 34.500 s to 16.020208%, 37.000 s to 17.181092% and 45.333 s to 21.050553%; the live tests observed the playhead jumping to about 15.0% after Seek 14.859323% and wrapping inside the 14.859323%-17.181092% A/B loop. The playhead position output is a percentage sampled through MOD-UI WebSockets; allow about 0.5 s per read and tolerance of a few percent for polling.
- A section cue is a runtime action, not a saved snapshot: recall starts the backing from the beginning or loop start. A MIDI controller mapped to Seek uses 7-bit CC values (128 steps, about 1.70 s per step on the 215.353 s track); 14-bit pitchbend would give about 13 ms per step, but no footswitch binding is assigned to Seek or Loop Start/End on `Practice Backing`.

### Rollback

The pre-install backup is `C:\Users\bmogi\Music\GuitarPipeline\backups\pistomp-pre-audiofile-plus-20261223-180520` (26 boards: 10 custom, 16 factory; 4 banks; 355 user files; `pistomp_backup.zip` SHA-256 `5bdf5699023d51ed694e9a79bc952f00eae186426434114c706d8e0dc1a6b056`). To return to stock Audio File:

1. Restore that backup with the existing Pi-Stomp restore route (or restore `Practice_Backing.pedalboard` from the archive); its `Practice Backing` bundle names stock `<http://kxstudio.sf.net/carla/plugins/audiofile>`.
2. Optionally remove `/home/pistomp/.lv2/audiofile-plus.lv2` through MOD File Manager at `http://pistomp.local:8081/`; leaving it installed is harmless because the stock bundle and all older boards remain untouched and only boards explicitly using `urn:danmigdev:audiofile-plus` reference it.
3. Recheck `http://pistomp.local/effect/list` and load a stock board; do not use the `section` command until the board is back on Audio File Plus.

## Patch mod-host for CV mappings, CPU monitoring and reboot

Stock `mod-host-pistomp` 0.10.6-10 segfaults when MOD-UI maps a plugin CV output onto a control parameter. In `effects_cv_map` (`src/effects.c`) only the `mod-spi2jack:` and `mod-jack2spi:` source ports skip the `jack_get_property` metadata call; mod-host's own `effect_<id>:<symbol>` CV ports fall through to it, and the JACK2 call segfaults for an internal effect port with no range metadata. The POST to `/effect/parameter/address/...` closes the connection, mod-host exits on SIGSEGV, MOD-UI restarts into `pistomp-recovery` for about 10 s and the current board changes to `AmpBud`. Upstream issue `mod-audio/mod-host#88` was reported fixed by rebuilding against newer jack2 libraries, an older Blokas patch that reordered this lookup still crashed inside `libjack.so.0` for a 2026 reporter on aarch64, and TreeFallSound's master still sends `effect_` ports to `jack_get_property`.

`mod-host-cv-fix/mod-host-cv-fix.patch` adds an `effect_` branch ahead of the metadata lookup in `effects_cv_map`: it parses `effect_<id>:<symbol>`, finds the source effect's matching output CV port, copies its min/max values and keeps the `HINT_CV_MOD`/`HINT_CV_RANGES` flags. It also adds `SyncCvSourcePrevValue`: when an external `param_set` in `effects_set_parameter` (including its cached fast path) or `bypass` in `effects_bypass` writes a CV-mapped port, the port's `cv_source->prev_value` is set to the written value under `cv_source_mutex` and that CV source is marked pending, and `effects_bypass` syncs the designated enabled port's CV value too; `effects_set_property` and the synced writes record the external write time. The CV loop reasserts a pending CV source's enabled, volume, seek and bypass outputs once 250 ms have passed since the last external write, so the snapshot loader's sequential port and file-path writes settle before all four players' outputs are reasserted together in one audio block and the players restart in sync from the new section's guard. `mod-host-cpu-monitor.patch` ports TreeFallSound's `monitor-cpu-load` branch (`monitor_cpu_load` command and `cpu_monitor <instance> <load>` feedback) to the same source: each monitored plugin's `run` is timed and a new peak is posted to the feedback socket, reset on every output data ready; MOD-UI's `/cpu_monitor/1` and `/cpu_monitor/0` endpoints relay those readings to websocket clients as `plugin_cpu_load <instance> <percent>`. `mod-host-cv-fix/` builds the device's own source commit (`TreeFallSound/mod-host` `45abf7a0`, upstream commit of `mod-host-pistomp` 0.10.6-10) with both patches and packages it as `0.10.6-10+cvfix3` using a Debian trixie arm64 cross container matching pi-Stomp OS 3.4.2's libraries.

Pi-Stomp's `mod-ui` 3.1-1 also lacks the `hmi-reset` binary its stock `/system/exechange` reboot handler runs before scheduling `reboot`; the missing executable raises `FileNotFoundError` and the POST returns HTTP 500 without rebooting. The installer writes `/usr/bin/hmi-reset` as a shim that queues `sudo -n systemctl reboot --no-block`; the `pistomp` user has passwordless sudo and mod-ui otherwise runs unprivileged, so this also supplies the privilege the bare `reboot` call lacks.

### Build the package and installer bundle

Requirements: podman or docker, curl and sha256sum. `build.sh` downloads the pinned sources into `mod-host-cv-fix/build/cache` (each is checksum-verified), builds `mod-host`, `mod-host.so`, `fake-input.so` and `mod-monitor.so` in a Debian trixie arm64 container, repacks the stock .deb, and packs the one-shot installer bundle:

```
bash guitar-pipeline/mod-host-cv-fix/build.sh
```

Outputs in `mod-host-cv-fix/build/out/`:

- `mod-host-pistomp_0.10.6-10+cvfix3_arm64.deb` — stock packaging with the rebuilt binaries and an added changelog entry.
- `modhost-installer.lv2.tar.gz` — one-shot LV2 plugin `urn:mogul:modhost-cvfix-installer` carrying the .deb and `installer/install.sh`. MOD-UI's plugin upload (`/effect/install/`) is the only file route to the Pi-Stomp without an SSH password, and mod-host loads installed LV2 binaries as user `pistomp`, which has passwordless sudo.

Pinned inputs in `build.sh`:

| Item | Value |
| --- | --- |
| `TreeFallSound/mod-host` commit | `45abf7a031019b8fb164fc46530e2b871df40cea` (tarball SHA-256 `1615dd2e1761f7fd5c1f9c5d0e3d23944bee2f416faa1dc013574168fbf0823d`) |
| `hylia_1.0-2_arm64.deb` | SHA-256 `8953bbba444184d78a325ed090f297869b1a145fa88c138b2a909e526987b24e` |
| stock `mod-host-pistomp_0.10.6-10_arm64.deb` | SHA-256 `97a72f36208939399cedd20085837a9001bd3b83e480baad3310ddd13088182c` |

### Install without SSH

```
python guitar-pipeline/mod-host-cv-fix/deploy.py --host pistomp.local
```

`deploy.py` records the current board, uploads the installer bundle to MOD-UI, triggers `urn:mogul:modhost-cvfix-installer` through `/effect/add//graph/installer`, polls the MOD file manager (`http://pistomp.local:8081/download/file/modhost-cvfix-install.log`) until the installer reports `done`, restores the board if it changed, checks the installer bundle is gone from `/effect/list`, and removes its two log files.

`installer/install.sh` runs as root through `sudo systemd-run --unit=modhost-cvfix`, so the mod-host restart does not kill it. It runs `dpkg -i`, installs the `/usr/bin/hmi-reset` shim if it does not exist, removes `/home/pistomp/.lv2/modhost-installer.lv2` before the next mod-ui scan, stops `mod-ui.service`, restarts `mod-host.service`, waits for mod-host to be active and then starts `mod-ui.service`. It records package-before/after, `/usr/bin/mod-host` and `/usr/bin/hmi-reset` SHA-256 values and service states in the log. Do not `systemctl restart mod-ui` while its `ExecStartPost` is still waiting for port 80: killing that start job marks mod-ui failed and triggers `OnFailure=pistomp-recovery`, which stops mod-host and mod-ui and puts the recovery menu on screen.

### Verify live

```
cd guitar-pipeline
python -m unittest -v test_modhost_cv.py
python -m unittest -v test_pistomp_endpoints.py
```

`test_modhost_cv.py` resets the current board, adds Stem Cycler and two Audio File Plus instances, registers plugin CV ports, maps three CV sources onto Audio File Plus control ports, checks each POST returns `true`, that MOD-UI stays reachable and reports each `cv_map ... = 0` line on a fresh websocket, that an unregistered CV source returns `false` without a crash, that clearing each mapping returns `true`, and restores the original board, board count and effect count.

`test_pistomp_endpoints.py` adds Stem Cycler, enables `/cpu_monitor/1`, checks MOD-UI returns `true` and sends `plugin_cpu_load <instance> <percent>` messages, turns the monitor off, then POSTs `/system/exechange` with `type=command&cmd=reboot`, checks HTTP 200 `true`, waits for the Pi-Stomp to go offline and return with a reset uptime, and confirms the board list and effect count survive the reboot.

Live result on 2026-12-24 with `mod-host-pistomp` `0.10.6-10+cvfix2` (`/usr/bin/mod-host` SHA-256 `d6343d2336548ea0236e1e49e2def5a8772c1b8ee88a6cb43fa1e02eeb7a92e6`, `/usr/bin/hmi-reset` SHA-256 `8771ab6b9da81fe4cb18c8346ac4d06b617e12b2414242041064971951e7d558`):

- `test_pistomp_endpoints.py` passed: `/cpu_monitor/1` returned `true`, `plugin_cpu_load` messages arrived over the websocket, `/cpu_monitor/0` returned `true`, and `/system/exechange` reboot returned HTTP 200 `true`, the Pi-Stomp went offline and returned with a reset uptime (reboot test 23.0 s).
- `test_modhost_cv.py` passed again with the combined package: all three CV mappings, the unregistered source refusal and clearing behaved as before and the board, board count and effect count were restored.
- Earlier `test_modhost_cv.py` result with `0.10.6-10+cvfix1` (`/usr/bin/mod-host` SHA-256 `1cfc4f5d6d76cbd1370718024e91acc972ca93820cc2e8152e52ac99b537a67c`):

- Stem Cycler Seek to Audio File Plus Volume: POST returned HTTP 200 `true`; a fresh MOD-UI websocket reported `cv_map /graph/drums volume /cv/graph/cycler/seek 0.000000 100.000000 Seek = 0`.
- Stem Cycler Gate Bass to Audio File Plus Seek: POST returned HTTP 200 `true`; the websocket reported `cv_map /graph/drums seek /cv/graph/cycler/gate_bass 0.000000 100.000000 Gate_Bass = 0`.
- Audio File Plus Play status to Audio File Plus Volume: POST returned HTTP 200 `true`; the websocket reported `cv_map /graph/bass volume /cv/graph/drums/lv2_cv_out_1 0.000000 100.000000 Play_status = 0`.
- The unregistered source `/cv/graph/ghost/nope` returned HTTP 200 `false` and produced no `cv_map`; clearing all three mappings returned HTTP 200 `true` and left the websocket `cv_map` list empty. `/system/info` answered every check (12 of 12 over 5 s and after each POST), the board was restored to `When_I_Come_Arou.pedalboard`, and the 26 boards and 685 effects were unchanged. `python -m unittest -v test_modhost_cv.py` passed (1 test, 12.958 s).

Before-state captured the same day with stock `0.10.6-10`: POST `/effect/parameter/address//graph/drums/volume` for `/cv/graph/cycler/seek` closed the connection after 3.9 s, `/system/info` was unreachable for 10.4 s while `pistomp-recovery` took over, the current board became `AmpBud.pedalboard`, and loading `When_I_Come_Arou.pedalboard` restored it afterwards.

### Rollback

The stock package is `mod-host-pistomp_0.10.6-10_arm64.deb` (SHA-256 `97a72f36208939399cedd20085837a9001bd3b83e480baad3310ddd13088182c`). On a shell on the Pi-Stomp, run `sudo dpkg -i` with that .deb, remove `/usr/bin/hmi-reset`, restart `mod-host.service`, wait for it to be active, then start `mod-ui.service`; without SSH, put the stock .deb into the `modhost-installer.lv2` bundle instead of `0.10.6-10+cvfix3` and upload it through the same MOD-UI route. The mod-host package is not part of the HTTP board/user-files backup; rollback is the stock .deb, while the saved boards and user files stay untouched.

## Rehearsal Backing board

The `Rehearsal Backing` board fills in for a missing band member with the drums, bass and vocals stems from the song's StemDeck job. Footswitch B taps through the eight stem mixes in binary count-down order. A hold of B for 0.5 s loads the next snapshot, and holding B longer repeats that step 1.0 s after the first call and every 1.0 s while held, wrapping through the snapshots in order. The board is `Rehearsal Backing`, snapshots are section first (`Whole - Rehearsal - <song>` and `<section> - Rehearsal - <song>`), and the helper stage is `rehearsal`.

### Build and deploy the rehearsal sets

```
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" rehearsal "Artist - Title"
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" rehearsal "Artist - Title" --section "Chorus"
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" rehearsal "Artist - Title" --rollback
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" rehearsal "Artist - Title" --dry-run
```

- `rehearsal` reads the job id from `practice.json` (or `--job`) and exports `drums`, `bass` and `vocals` one at a time from StemDeck with `GET /api/jobs/{id}/mixdown.flac?stems=<stem>&gains=1`. It rejects a missing or empty stem, a non-FLAC response, a non-FLAC destination and any sample-rate, channel-count or frame-count mismatch between the three stems; it never resamples or pads. Exports go under `rehearsal\source\<song> - <stem>.flac` and are reused while the job id, byte size and SHA-256 match.
- The count-in comes from the StemDeck beat grid at `GET /api/jobs/{id}/beats`, never the job bpm. The lead-in is one full bar taken from the grid: for the whole song, the first full bar after any pickup; for a picked section, the grid bar at the section start. Bar length and beat times use the recorded `beats` list and the active `beats_per_bar` region, so irregular meters shorten or lengthen the bar. The generated click is 16-bit stereo at the stems' sample rate, places one 45 ms sine ping on each grid beat with the first beat accented (1760 Hz, louder) and the rest lower (1175 Hz), and is silent everywhere else.
- Every set keeps the 0.25 s (11,025 frames at 44.1 kHz) silent guard and one-bar count-in in its generated click file (`click`) only. The click file is stereo 16-bit FLAC: guard silence, one bar of click pings, then zeros for the section's music frames; its length is `guard + lead-in + music`. The three stems are the shared full-length exported FLAC files (`drums`, `bass`, `vocals`) under `rehearsal/source/`: one copy each, shared by the whole and every section snapshot, never re-encoded or sliced. For a section set the music is the section's start-to-end frames from the full stem.
- The click player uses Loop Start `(guard + lead-in) / click total * 100` and Loop End 100%, with Keep Loop On Track 0, so its first start plays the guard and count-in, and later wraps skip the count-in. The three stem players share Loop Start `section start frame / full stem frames * 100` and Loop End `section end frame / full stem frames * 100`, with Keep Loop On Track 1 so a newly loaded full stem starts at its loop start. `pre_roll` is `(guard + lead-in) / sample rate` seconds stored per snapshot; when a playing state starts, the Stem Cycler runs the click at once and holds `stem_run`/`stem_seek` at 0 V for that pre-roll, then raises both to 10 V in the same sample: `stem_seek` 100% with Loop Mode on wraps the full stem to its section loop start, so all three stems start together. Every section start, including a snapshot switch while a mix is playing, therefore keeps its guard and one-bar count-in (the captain's answers: generated click, count-in before each picked section), and later loop wraps return straight to the section music. The whole-song set loops the full song from frame 0.
- `practice.json` records under `rehearsal`: the count-in choices, per-stem exports (path, bytes, SHA-256, frames, rate, channels, bits), each set (`whole` or `section:<name>`) with snapshot name and token, bar start/meter/start time/length, click offsets, guard/lead-in/pre-roll/music/stem/click frames, click and stem loop percentages, and each file's path, bytes, SHA-256, frames, sample rate, channels and bits. The three stem file entries point at the shared source files; only the click file sits under `rehearsal/whole/` or `rehearsal/section-<name>/`. Re-running reuses matching files and sets.
- With no `--section`, the stage builds the whole song plus a matched set for every section in `sections.json` (default in the song folder), sorted by start time; repeated section names keep their first name and take ` (2)`, ` (3)` and so on in start order, and `practice.json` records both `name` and `original_section_name`. `--section NAME` builds only the named sections (a final suffixed name such as `Verse x16 (2)` selects one copy; the unsuffixed original name of a duplicate is ambiguous and rejected). `--cycler-bundle` supplies a prebuilt Stem Cycler archive, `--announcer-bundle` supplies a prebuilt Stem Announcer archive, `--reuse-backup <dir>` records an existing complete, manifest-verified backup instead of creating a fresh one before deploy, `--prune-old-uploads` removes superseded rehearsal audio uploads for the song after the saved bundle verifies, `--prune-uploads-only` removes them without rebuilding or redeploying (both run after live verification), `--ffmpeg`/`--ffprobe` override tool discovery (the helper also finds them in `C:\StemDeck\data\ffmpeg`), and `--dry-run` prints the plan without exporting or writing.

For Are You Gonna Go My Way (`b00ad1446e4c`, 44.1 kHz stereo): the three full stems are 9,497,089 frames (215.353492 s). The whole-song click is 11,025 guard + 84,792 lead-in + 9,497,089 music = 9,592,906 frames with click Loop Start 0.998831845% and Loop End 100%; its pre-roll is 95,817 frames (2.172721 s) and the stems loop 0-100%. The `Chorus` section (62.773-74.034 s) uses bar 33 (beat 133, 4/4, 1.862646 s): click file 11,025 guard + 82,143 lead-in + 496,610 music = 589,778 frames, click Loop Start 15.797130446%, while the full stems loop 29.148816021%-34.377892005% with pre-roll 93,168 frames (2.112653 s).

### Rehearsal Backing board

- Plugins: Neural Amp Modeler 2.0 (`nam`), four Audio File Plus 4.2 instances at `/graph/drums`, `/graph/bass`, `/graph/vocals` and `/graph/click`, Stem Cycler (`urn:mogul:stem-cycler`) at `/graph/cycler` and Stem Announcer (`urn:mogul:stem-announcer`) at `/graph/announcer`. The stock Audio File plugin is not used on this board. The stage installs the Stem Announcer bundle when missing and adds the announcer instance to an existing board that lacks it.
- Wiring: `capture_1` -> `nam/input`; `nam/output` -> `playback_1` and `playback_2`; each of the four players' `lv2_audio_out_1` -> `playback_1` and `lv2_audio_out_2` -> `playback_2`; the announcer's `out_l` -> `playback_1` and `out_r` -> `playback_2`. Click is mixed on top of the stems and stays at Volume 100 whenever a playing state is active. The `click` file holds the guard and one-bar count-in with a 45 ms sine ping on each grid beat (first accented at 1760 Hz, the rest at 1175 Hz; 0.25, 0.72, 1.21 and 1.68 s and music at 2.17 s for the whole song), then zeros for the music frames. The three full stems hold the song's music only, so during a playing state's pre-roll the click is heard alone while the stems stay off; the stems then start at their loop point together and the click becomes silent.
- Each Audio File Plus player snapshot stores `host_sync` 0, `loop_mode` 1, `quad_channels` 0, `volume` 100, `seek` 100, and the set's Loop Start and Loop End. The click player stores `keep_loop_on_track` 0 with Loop Start `(guard + lead-in) / click total * 100` and Loop End 100; the three stems store `keep_loop_on_track` 1 with Loop Start/End for the full file. The snapshot also stores the Stem Cycler's `click_loop` input at that same click Loop Start percent, and the `click_loop_cv` output continuously drives the click player's `loop_start` through a CV map: Audio File Plus resets its loop point while loading a new click file when a playing snapshot switches to a different click path, and the CV map restores the snapshot value within one audio block. The snapshot captures the state-000 parked values (Seek 100% while silent; when playing, the click seek CV returns it to 0% and the parked stem seek 100% with Loop Mode on wraps a full stem to its section Loop Start; during pre-roll `stem_seek` is 0% and holds the stems at file frame zero). In the normal Enabled CV mode the snapshot stores `bypassed: false` and MOD-UI's designated Enabled port at `enabled` 1.0; MOD-UI snapshot load skips that designated port and derives it from `bypassed`, while the run CV maps drive Enabled to 0 at runtime in state 000. In the `:bypass` fallback the snapshot stores `bypassed: true` and `enabled` 0.0. The NAM snapshot stores the chosen capture path and the recorded NAM base input/output levels (`rehearsal.nam_levels` in `practice.json`, or snapshot 0 on the first run); an empty `Default` snapshot is removed from the board.
- Stem Cycler controls: `next` advances one state on a new low or high level and rests at 0.5 (neutral); `flip_bass`, `flip_drums` and `flip_vocals` are trigger/toggled inputs whose default and saved value is 0.5 (neutral). A value of 0.75 or above or 0.25 or below toggles that stem's bit once, whether it rose (On, 1.0) or fell (Off, 0.0); 0.5 never toggles. mod-host resets a trigger port to its 0.5 default after one block, so every On or Off pulse from the LCD Parameters menu (and an Off or On knob turn) flips the stem, while a snapshot switch that writes the saved 0.5 leaves the current mix alone. A `tag` change resets the state to 000. Each snapshot also stores `pre_roll` seconds and an integer `snapshot` token (1..N per board) in the cycler block.
- Stem Announcer behavior: its `run`, `gate_bass`, `gate_drums` and `gate_vocals` inputs read the cycler CV outputs scaled to 0-1. Run at or below 0.5 means state 000; run above 0.5 decodes the gates bass (MSB), drums and vocals (LSB) into states 1-7. A new decoded state stops any clip playing and plays that state's bundled phrase once on both outputs; state 1's phrase starts about 8.5 ms after the gate ramp midpoint and fits the one-bar count-in (1.21 s against 1.92 s whole song and 1.86 s Chorus); later phrases play over the running mix at volume 100. The first block after activation records the current state without playing, so loading the parked board stays silent, and a candidate state must hold for about 1 ms so a one-sample transient while two gate ramps cross 0.5 does not announce. The phrases are `All off` (state 0), `Drums on, bass on, vocals on` (1), `Drums on, bass on, vocals off` (2), `Drums off, bass on, vocals on` (3), `Drums off, bass on, vocals off` (4), `Drums on, bass off, vocals on` (5), `Drums on, bass off, vocals off` (6) and `Drums off, bass off, vocals on` (7). No speech engine runs on the Pi-Stomp; the eight 44.1 kHz 16-bit mono WAV clips are pre-rendered on the PC (states 1-7 about 1.21 s, state 0 about 0.24 s).
- Stem Cycler state 0 (000) outputs Run 0 V, Seek 10 V, Stem Run 0 V, Stem Seek 10 V and all gates 10 V. Playing states 1-7 output Run 10 V and Seek 0 V for the click at once, hold Stem Run 0 V and Stem Seek 0 V for the snapshot's pre-roll seconds, then raise both to 10 V in the same sample for the stems; each gate goes to 10 V when its stem bit is on and 0 V when off, ramping over about 15 ms. Bits read bass (MSB), drums, vocals (LSB):

| State | bass drums vocals | Player volumes (every player) |
| --- | --- | --- |
| 0 | 000 | all four Volume 100, disabled; click and stem Seek 100 |
| 1 | 111 | bass, drums, vocals (+ click) at 100; click Seek 0; stems start after pre-roll at Seek 100 |
| 2 | 110 | bass, drums (+ click) at 100; vocals 0, click 100; click Seek 0; released stems Seek 100 |
| 3 | 101 | bass, vocals (+ click) at 100; drums 0, click 100; click Seek 0; released stems Seek 100 |
| 4 | 100 | bass (+ click) at 100; drums and vocals 0; click Seek 0; released stems Seek 100 |
| 5 | 011 | drums, vocals (+ click) at 100; bass 0; click Seek 0; released stems Seek 100 |
| 6 | 010 | drums (+ click) at 100; bass and vocals 0; click Seek 0; released stems Seek 100 |
| 7 | 001 | vocals (+ click) at 100; bass and drums 0; click Seek 0; released stems Seek 100 |

| CV source | Target | Range | Operational mode |
| --- | --- | --- | --- |
| `run` | `enabled` on click | 0-1 | `=` |
| `run` (fallback when Enabled refuses CV) | `:bypass` on click | 0-1 | `=` |
| `stem_run` | `enabled` on drums, bass, vocals | 0-1 | `=` |
| `stem_run` (fallback when Enabled refuses CV) | `:bypass` on drums, bass, vocals | 0-1 | `=` |
| `seek` | `seek` on click | 0-100 | `=` |
| `click_loop` | `loop_start` on click | 0-100 | `=` |
| `stem_seek` | `seek` on drums, bass, vocals | 0-100 | `=` |
| `gate_bass` | `volume` on bass | 0-100 | `=` |
| `gate_drums` | `volume` on drums | 0-100 | `=` |
| `gate_vocals` | `volume` on vocals | 0-100 | `=` |
| `run` | `run` on announcer | 0-1 | `=` |
| `gate_bass` | `gate_bass` on announcer | 0-1 | `=` |
| `gate_drums` | `gate_drums` on announcer | 0-1 | `=` |
| `gate_vocals` | `gate_vocals` on announcer | 0-1 | `=` |

- CV mappings are registered through `POST /pedalboard/cv_addressing_plugin_port/add` for each `/cv/graph/cycler/<port>` and mapped with `/effect/parameter/address/...`, so MOD-UI saves them in `addressings.json` under `{ "name": ..., "addrs": [...] }`. Footswitch B is bound to Stem Cycler `next` with MIDI learn (MIDI channel 14 stored as 13, CC 61; alternating press values 127/0 give one new edge per tap). There is no footswitch D binding to Stem Cycler. If MOD-UI refuses the `run`/`stem_run` maps to a player's `enabled` port, the stage clears any partial enabled maps and maps `run` to click `:bypass` and `stem_run` to the three stems' `:bypass` ports instead, keeping the seek, stem seek, gate and announcer maps; the announcer's `run` input stays mapped to `run` in both modes. mod-host inverts bypass CV values, so 0 V bypasses and 10 V plays. Snapshots in that fallback mode store `bypassed: true`, and `practice.json` records `cv_mode: "bypass"` (normal deploys record `cv_mode: "enabled"`).
- Every snapshot of a song stores the same integer `tag` in 1-127 (one per song, reused from the existing song snapshots or `practice.json` and across redeploys), its own `snapshot` token, its `pre_roll` seconds, its `click_loop` percent, `next` 0.5 (neutral) and the three flips at 0.5 (neutral); deploy writes the neutral flips, pre-roll, click_loop and snapshot token before each snapshot save and before the final board save, and verification rejects a snapshot or TTL flip left at another value or a snapshot/pre-roll/click_loop/token that differs from its set record. The Stem Cycler resets to state 000 only when the tag value changes, so changing sections within the song keeps the current stem mix; a song with a different tag starts silent at 000. Loading a snapshot restores its saved player ports (volume, seek and, in the `:bypass` fallback mode, bypass), and `mod-host-pistomp` `0.10.6-10+cvfix3` marks each CV-mapped port's CV source pending on that external `param_set` or `bypass` and reasserts all pending cycler enabled, volume, seek and bypass outputs together once the snapshot's writes have been quiet for 250 ms. On a snapshot token change while a mix is playing the Stem Cycler holds all four players off for a 0.5 s block-aligned settle window (so the reassert finishes first), then restarts the click at 0% and runs the new snapshot's pre-roll before releasing the three stems at the section's loop start; loading the whole snapshot of the same song likewise keeps the current mix and restarts its pre-roll. Every snapshot also stores the announcer with `volume` 100 and `bypassed` false; deploy writes both before each snapshot save and before the final board save, and verification rejects a snapshot whose announcer volume is not 100 or that is bypassed. Snapshot 0 is the whole-song snapshot and the saved board's current snapshot is 0.
- Snapshot names are section first: `Whole - Rehearsal - <song abbreviation>` and `<section> - Rehearsal - <song abbreviation>` (for example `Whole - Rehearsal - AYGGMW`), in whole-then-section start order. The stage uploads the three shared full stems once plus each set's click file (14 files for 11 snapshots instead of 44). Deploy lists the Pi-Stomp `Audio Tracks` folder and records earlier rehearsal audio files for the song that the new sets no longer name as `pending_removals`; it leaves them in place so a live verification can still compare against the old slice files. After the live suite passes, run `rehearsal "<song>" --prune-uploads-only` (or rerun the deploy with `--prune-old-uploads`) to remove them and record them as `removed_uploads`. Deploy saves or refreshes the new snapshots, removes old-format snapshots for the song (`Rehearsal - <song>`, `Rehearsal - <song> - <section>`, and earlier full `Artist - Title` or bare-title snapshots) and an empty `Default` snapshot through `/snapshot/remove`, checks the remaining order and snapshot 0, reloads snapshot 0, and only then saves the board. After that snapshot 0 load, the deploy resolves snapshot 0's owner before loading: a matching current-song whole or section entry supplies its click/stem loop points, frames, pre-roll, snapshot token and tag; any other snapshot 0 (such as another song on a shared board) has its stored player loop points, file paths, pre-roll, snapshot token and tag read from the saved bundle first. The deploy then reopens its websockets, waits for snapshot 0's files to load, re-applies and settles snapshot 0's own player settings, pre-roll, snapshot token and tag, and waits for them to stay stable before saving, because MOD-UI's `pedalboard/save` recaptures the current snapshot through `snapshot_save` and a file reload would otherwise recapture `loop_start` 0. Before configuring each new snapshot, it reads the live cycler tag and bounces Tag to park state 000, because the snapshot scan and footswitch B MIDI learn can leave the cycler playing with click Seek CV 0; every player's Seek then settles at 100 before the snapshot is saved.
- Footswitch B's long-press `next_snapshot` is kept in the Pi-Stomp's default HMI config; the board has no `config.yml` re-listing footswitches, so the default longpress groups stay at one member per solo action. The HMI patch in `hmi-longpress-repeat/` repeats a solo `next_snapshot` callback 1.0 s after the first longpress and every 1.0 s while the switch stays `LONGPRESSED`; toggles (tuner, tap tempo), pedalboard changes and chords do not repeat, and release stops the timer. The installed pi-Stomp OS 3.4.2 ships `pistomp/footswitch_chords.py` (SHA-256 `e24cedc09d040da3e6c1dee30b74b70f3aaa00a75b61e93cfa0d49d47de3db7a`); its `FootswitchChords.poll()` runs at the HMI's 100 Hz cadence, and its 0.5 s `AdcSwitch` hold threshold delivers the first longpress synchronously (there is no 0.4 s longpress wait on this version). `hmi-longpress-repeat/build.sh` builds a one-shot LV2 installer bundle (`urn:mogul:hmi-hold-repeat-installer`) with the same upload route as `mod-host-cv-fix`; `hmi-longpress-repeat/deploy.py --host <ipv4>` uploads it through `/effect/install/`, triggers it, waits for the log `hmi-hold-repeat-install.log` to report the patched SHA-256, `py_compile ok` and `service-mod-ala-pi-stomp active`, restores the previous current board and uninstalls the one-shot bundle through `/package/uninstall`. The installer refuses any target file whose SHA-256 is neither the known original nor the patched file, keeps the original at `/home/pistomp/data/user-files/hmi-hold-repeat/footswitch_chords.py.orig`, and restores it if `py_compile` fails. To roll back the HMI patch without SSH, upload an installer bundle whose `install.sh` copies that backup back to `pistomp/footswitch_chords.py`, byte-compiles it and restarts `mod-ala-pi-stomp.service`. On the board, a tap of B is a short press whose HMI `MidiCcEffect` sends CC 61 as 127 or 0 alternately over the virtual Midi Through port; JACK exposes that as `system:midi_capture_1`, which is connected to `mod-host:midi_in`, so each tap changes the `next` level once and advances one mix state. A hold sends no CC: `next_snapshot` loads the next snapshot and leaves the mix parked at 000, because snapshots store the state-000 player values and the neutral 0.5 cycler ports, so no stem or click plays until a tap of B or a stem flip leaves 000.
- The stage saves a fresh Pi-Stomp backup before touching the board, writes `Rehearsal Backing` with `pedalboard/save`, packs and verifies the bundle (`snapshots.json`, `addressings.json`, main TTL wiring including the announcer outputs, four Audio File Plus instances, Stem Cycler with the new bundle, Stem Announcer with its plugin block, snapshot data and wiring, no stock Audio File, exactly one `cycler/next` MIDI binding at channel 13 CC 61, no old-format or `Default` snapshot, section-first snapshot order with snapshot 0 the whole song and saved current snapshot 0, one shared song tag, cycler `next` 0.5 and the three flips at 0.5 in every snapshot and the TTL, all CV maps, no forbidden stem-backing wording), and restores the previously current board. On any failure during the deploy it removes a newly created board and restores the previous current board. Snapshot names use only rehearsing wording.
- Rollback: `rehearsal "Artist - Title" --rollback` loads the board recorded as `current_before` in the last deploy (`--rollback-board <bundle>` overrides) and checks that it is current; this restores the previous current board without deleting `Rehearsal Backing` or its snapshots. To return the device to its pre-board state, restore the fresh backup recorded in `practice.json` (`rehearsal.deploy.backup.dir`).
- Stem Cycler installation: if `/effect/get?uri=urn:mogul:stem-cycler` lacks a valid binary, the `state` output, the `stem_run`/`stem_seek`/`click_loop_cv` outputs, any of the `flip_bass`/`flip_drums`/`flip_vocals`/`pre_roll`/`snapshot`/`click_loop` inputs, version 1.4 (LV2 minor 1 / micro 4, release 1.4.0), the modgui resources (`resourcesDirectory`, `iconTemplate`, `settingsTemplate`, `javascript`, `stylesheet`) or gui `monitoredOutputs` state, the stage builds `stem-cycler.lv2/build/stem-cycler.lv2.tar.gz` with `stem-cycler.lv2/build-aarch64.sh` (podman or docker bookworm container with the aarch64 cross compiler and LV2 headers; `--cycler-bundle` skips the build) and installs it with `POST /effect/install/` (`application/gzip`). It polls `/effect/get` until the new ports, version and gui fields are present, and stops the deploy on failure. A valid 1.3 or older binary therefore does not skip the install. The aarch64 archive contains `stem-cycler.lv2/` with `manifest.ttl`, `stem-cycler.ttl`, `stem-cycler.so` and `modgui/` (`icon.html`, `settings.html`, `javascript.js`, `stylesheet.css`).
- Stem Announcer installation: if `/effect/get?uri=urn:mogul:stem-announcer` lacks a valid binary, the `run`, `gate_bass`, `gate_drums`, `gate_vocals` and `volume` inputs, the `out_l` and `out_r` audio outputs or version 1.0 (LV2 minor 1 / micro 0, release 1.0.0), the stage builds `stem-announcer.lv2/build/stem-announcer.lv2.tar.gz` with `stem-announcer.lv2/build-aarch64.sh` (podman or docker bookworm container with the aarch64 cross compiler and LV2 headers; `--announcer-bundle` skips the build), checks the archive has the TTL files, the `.so` and all eight clips, and installs it with `POST /effect/install/` (`application/gzip`). It polls `/effect/get` until the ports and version are present, and stops the deploy on failure. The archive contains `stem-announcer.lv2/` with `manifest.ttl`, `stem-announcer.ttl`, `stem-announcer.so` and `clips/state0.wav` through `clips/state7.wav`.
- Live check after deploy (about six minutes with the reboot and CPU-load checks): `python guitar-pipeline\test_rehearsal_live.py --modes board,states,pre-roll,sync,section,reboot,cpu-load --out rehearsal-live.json` checks the saved bundle and backup (including per-role loop points, pre-roll and snapshot tokens), the live snapshot list/order with no `Default` and snapshot 0 whole, all eight states in order under alternating footswitch B CC 61 channel 14 values, a click-only pre-roll before the stems release, whole-song positions/sync across a real wrap (a single over-limit spread sample with within-limit samples on both sides is treated as MOD-UI per-plugin feedback jitter; two consecutive over-limit samples or an edge sample fail), a muted-stem sample, the section snapshot keeping the 110 mix across load and pre-rolling its click before the stems start at the section loop point and wrap, a tag change resetting live state to 000, persistence of the board, Stem Cycler 1.4, Stem Announcer 1.0, snapshot and MIDI binding across a Pi-Stomp reboot, and four-file streamed playback while MOD-UI CPU monitoring reports plugin load. `--modes all` runs those seven checks. `--modes board-rollback` checks the rollback result after running `rehearsal --rollback`; keep it out of a pre-rollback run. The script restores the Pi-Stomp MIDI device list, the live mix to 000 and the previous current board. The observer websocket echoes every MOD-UI `data_ready <counter>` message back so `plugin_cpu_load` meter traffic keeps flowing during playback; after a Pi-Stomp reboot the check re-loads the board with TouchOSC enabled and retries the footswitch press with a board reload because the first post-boot presses can be lost; on Windows pass `--pistomp` with the Pi-Stomp's IPv4 address to avoid an IPv6 `flowinfo` error during reboot polling.

## Back up and update the Pi-Stomp

### Back up the custom boards without SSH

`guitar-pipeline/pistomp_backup.py` (also in `C:\Users\bmogi\Music\GuitarPipeline\tools\`) reads the device through its open web endpoints: MOD-UI on port 80 and the MOD file manager on port 8081. It needs no SSH password and uses only the Python standard library.

```
python "C:\Users\bmogi\Music\GuitarPipeline\tools\pistomp_backup.py" --out "C:\Users\bmogi\Music\GuitarPipeline\backups\pistomp-v3.0.3"
```

It writes:

- `data\.pedalboards\` with all 25 saved boards, including the 9 custom boards: `Are_You_Gonna_Go`, `Cranberries`, `DS1_Comp`, `Fallout_Boy`, `Ramones`, `SlyFamilyStn`, `Sum41`, `When_I_Come_Arou`, `Yardbirds`.
- `data\user-files\` with all NAM Models (including the `pelennor2170-NAM_models` collection), Audio Recordings and the rest of `user-files`.
- `data\banks.json` rebuilt from `GET /banks`, so the four banks (`Experimental`, `SetlistA`, `ChaosAfterDark`, `omgwtfbbq`) keep their board lists.
- `pistomp_backup.zip` in the layout `util/data-restore.sh` expects: entries relative to `/home/pistomp/data`. It carries only the custom boards, all `user-files` and `banks.json`; factory boards are left out so the new image's updated starter boards are not overwritten. Timestamps are preserved from the device.
- `backup-manifest.json` with counts, custom/factory board lists and SHA-256 checksums.

The backup does not include `config/`, `last.json` or the user-installed `.lv2` plugins (NAM 2.0 at `/home/pistomp/.lv2/`); those paths are not exposed by the web endpoints. The new image supplies its own default config, and pi-Stomp OS 3.2+ ships NAM 2.0 as a factory plugin. For those settings too, use the on-device System Menu > Backup > Backup to a USB drive (writes `backups/pistomp_backup.zip` on the USB drive; on older images this is under Pedalboard Management).

### Update from the v3.0.3 legacy image

The imager manifest (`https://treefallsound.github.io/pi-gen-pistomp/imager/pistomp.json`) still ships **pi-Stomp OS 3.3.3** (release 2026-09-25) as the flashed image, and the stable apt repository then updates the pi-stomp package to **3.4.2-0** (pi-Stomp OS 3.4.2, released 2026-12-18). The v3.0.3 legacy image has no update or recovery entry, and the `trixie` package repository targets OS 3.2+, so the update is a microSD-card reflash to the 3.3.3 image, a restore of the backup, and then an in-place update through the recovery menu to OS 3.4.2.

1. Copy `C:\Users\bmogi\Music\GuitarPipeline\backups\pistomp-v3.0.3\pistomp_backup.zip` to `backups\pistomp_backup.zip` on a USB drive (500 MB or more free; FAT32 or exFAT is safe).
2. Power off and unplug the Pi-Stomp, then remove the microSD card from the mainboard inside the enclosure and insert it into a computer with an SD-card slot or USB adapter.
3. Open Raspberry Pi Imager (v2.0.11 or newer; v2.1.0 is installed at `C:\Program Files\Raspberry Pi Ltd\Imager\rpi-imager.exe`). In App Options > Content Repository > EDIT, choose **Use custom URL** and enter `https://treefallsound.github.io/pi-gen-pistomp/imager/pistomp.json`, then APPLY & RESTART.
4. Choose Device **Raspberry Pi 5**, Choose OS **pi-Stomp OS 3.3.3**, Choose Storage **the microSD card**, then NEXT.
5. In Customisation, click EDIT SETTINGS: hostname `pistomp`, username `pistomp`, a password of your choice, timezone `America/Los_Angeles`, Wi-Fi details, and Enable SSH if wanted. Click NEXT, WRITE, and confirm the erase.
6. When write and verification finish, eject the card, insert it into the Pi-Stomp mainboard, and connect power. First boot takes about a minute and reboots once; wait for the home or welcome screen.
7. Insert the USB drive with the backup into the Pi-Stomp. On the welcome screen choose **Restore** (it becomes available about a second after the drive connects), wait for the restore to finish, then choose **Start**.
8. Open the recovery menu and apply the updates: on the 3.3.3 image choose System Menu > Updates and Recovery. On OS 3.4.2 the System Menu is a grid of tiles, and the Recovery tile (which shows the updates icon and alternates its label between Recovery and Updates when updates are waiting) opens the same menu. In the Recovery and Updates menu choose **Updates**, then **Update all** (current pi-stomp package is **3.4.2-0**), confirm, and reboot if asked. After the reboot the System Menu tiles are Tuner, Banks, Boards, Backup, the audio card, Capture, Recovery and About.

If there is no USB drive, the manual gives an SCP restore route (`scp -r` from the backup folder into `pistomp@pistomp.local:/home/pistomp/data/` using the new SSH password). After the update, confirm `http://pistomp.local/pedalboard/list` lists the 9 custom boards, `GET /banks` shows the four banks, and `GET /effect/get?uri=http%3A%2F%2Fgithub.com%2Fmikeoliphant%2Fneural-amp-modeler-lv2` reports version 2.0. To check the chosen A2 capture on a song board, export its bundle with `GET /pedalboard/pack_bundle/?bundlepath=/home/pistomp/data/.pedalboards/<bundle>` and confirm `effect-0/effect.ttl` names the chosen A2 file in `#model` and `effect-0/` carries it. If the new image's NAM plugin is older, update it with MOD-UI's plugin installer as described above.

Verified on 2026-12-22 after the reflash and the recovery-menu update to pi-Stomp OS 3.4.2 (applied through the recovery menu; stable package `pi-stomp 3.4.2-0`): the device is up on the OS 3.3.3 image base (kernel `6.18.36-rpi-v8-rt`, Python 3.11.18); the web API's `/system/info` release fields still read Unknown and `/hello` returns a null version, so read the software version on the device under System Menu > About. All 25 boards (9 custom, none broken) and 4 banks are present; all 9 custom board bundles and the 15 top-level NAM Models files match the pre-update backup; NAM reports version 2.0; both song boards still have their chosen A2 capture selected (`effect-0/effect.ttl` and the bundled `.nam` match the song folder, header 0.7.0); and the A1 fallbacks remain in NAM Models. The device boots on factory board `AmpBud` until a board is chosen, because `last.json` is not in the backup.

#### Scripted setup and checks (optional)

These are the HTTP and WebSocket calls that the manual steps above use; useful for rebuilding a board without dragging plugins.

- Build a board: `GET /reset`, `GET /effect/add//graph/nam?x=600&y=400&uri=<encoded NAM plugin URI>`, then `GET /effect/connect//graph/capture_1,/graph/nam/input` and `/effect/connect//graph/nam/output,/graph/playback_1` (and `playback_2`).
- Select the model: open `ws://pistomp.local/websocket` (answer `ping` with `pong` and `data_ready` with itself) and send `patch_set /graph/nam http://github.com/mikeoliphant/neural-amp-modeler-lv2#model p <full path under /home/pistomp/data/user-files/NAM Models/>`. The NAM parameter is write-only, so mod-host echoes back `patch_set /graph/nam 1 <uri> p <path>` when the plugin accepted the file, and an empty value when it rejected it (A2 on old software, or a bad path). Give the plugin a few seconds after adding it before the first try.
- Save the board: `POST /pedalboard/save` with form fields `title=<song title>&asNew=1`; the reply carries `bundlepath`.
- Check the saved model without loading the board: `GET /pedalboard/pack_bundle/?bundlepath=<bundlepath>` returns a `.tar.gz` of the bundle; inside it `effect-0/effect.ttl` records the selected model under the NAM `#model` key and `effect-0/` carries the `.nam` file.
- The helper switches boards with `GET /reset`, then `POST /pedalboard/load_bundle/` (form field `bundlepath=<bundle>`), and checks `GET /pedalboard/current`; this works for saved boards including `Practice Backing`. It restores the previously current board at the end of `deploy`. You can still pick boards on the Pi-Stomp screen or MOD-UI list.

## What is already set up

- `Songs\Lenny Kravitz - Are You Gonna Go My Way\` with the chosen A2 capture (Tone3000 64049 model 515504, "Skylark Coles Center") and three Skylark A2 alternates (the near-linear Tone3000 72212 model 598076, Tone3000 64049 model 515503 and Tone3000 72212 model 598070), plus A1 fallbacks under `tone\A1\`. Pi-Stomp board `Are You Gonna Go My Way` (bundle `Are_You_Gonna_Go.pedalboard`) is saved with the chosen A2 capture selected; A1 fallbacks stay uploaded under `NAM Models`. On 2026-12-28 the board, the `Practice Backing` snapshot `AYGGMW` and the 11 `Rehearsal Backing` `AYGGMW` snapshots were switched from 72212/598076 (NAM gain heuristic 0.056, loudness -19.87 dB, 6.6% THD at -18 dBFS RMS, decay fell 8.5 dB) to 64049/515504 (gain heuristic 0.753, loudness -14.69 dB, 88.9% THD, decay held within 0.3 dB) because the old capture stayed nearly clean with no sustain; the old capture remains under `tone\alternates\` and `WICA` was unchanged.
- `Songs\Green Day - When I Come Around\` with the chosen A2 capture (Tone3000 96546 model 807422, Marshall 1959BJA DOOKIE Guitar Tone) and three Green Day A2 alternates, plus A1 fallbacks under `tone\A1\`. Pi-Stomp board `When I Come Around` (bundle `When_I_Come_Arou.pedalboard`) is saved with the chosen A2 capture selected; A1 fallbacks stay uploaded under `NAM Models`.
- All A2 and A1 captures for both songs are uploaded to the Pi-Stomp `NAM Models` folder.
- Pi-Stomp updated from v3.0.3 to pi-Stomp OS 3.3.3 (reflash) and then to OS 3.4.2 through the recovery menu (System Menu > Updates and Recovery on 3.3.3, Recovery tile on 3.4.2, then Updates > Update all), restored from `C:\Users\bmogi\Music\GuitarPipeline\backups\pistomp-v3.0.3\` (9 custom boards, all user files, both DI recordings, four banks). Verified on 2026-12-22 on OS 3.4.2: the 9 custom boards, 4 banks, all 15 top-level NAM Models files and both boards' chosen A2 captures are intact. The device boots on factory board `AmpBud` until a board is chosen; select `Are You Gonna Go My Way` or a bank on the screen.
- StemDeck's Experimental online sources are on, and its `cookies_file` setting now points to `C:\StemDeck\data\cookies.txt`, refreshed from Firefox profile `firefox:Bret Mogilefsky` (`C:\StemDeck\data\cookies.txt.bak` keeps the previous file). The refreshed file was verified on 2026-12-24 against `https://www.youtube.com/watch?v=i8dh9gDzmz8`, where earlier StemDeck imports got `HTTP Error 403: Forbidden`; the file and its backup stay out of git, logs and evidence.
- StemDeck v0.23.0 is installed with FFmpeg, CUDA torch and the six-stem models (`demucs_model: htdemucs_6s`, `demucs_device: cuda`). Done job `b00ad1446e4c` is Are You Gonna Go My Way (460 beats, corrected grid with 114 bar starts, a 5-beat pickup and a 3/4 partial final bar); its 10 Sheet sections total 114 measures and were synced as manual. Done job `202218bbdeda` is When I Come Around (324 beats, corrected grid with 71 bar starts, a 3-beat pickup and a 7/8 partial final bar); its 10 Sheet sections total 71 measures and were synced as manual. Both map tabs reconcile with their grids, and a second `sync` reports both songs up to date.
- Generic Pi-Stomp board `Practice Backing` (bundle `/home/pistomp/data/.pedalboards/Practice_Backing.pedalboard`) is saved with NAM 2.0 and Audio File Plus 4.2 (`urn:danmigdev:audiofile-plus`) wired and footswitch D (MIDI channel 14, CC 63) bound to Audio File Enabled. It has two snapshots at indexes 0-1, both with NAM Input/Output levels 0.0, Volume 100, Enabled 0 (bypassed), Host Sync 0, Loop Mode 1, Seek 0, Loop Start 0, Loop End 100 and Keep Loop On Track 0: `AYGGMW` at index 0 (the 2026-12-25 abbreviation redeploy created the abbreviated snapshot for Lenny Kravitz and removed the old full-name snapshot), with NAM path `Lenny Kravitz - Are You Gonna Go My Way (Tone3000 64049 515504).nam` (switched from `Lenny Kravitz - Are You Gonna Go My Way (Tone3000 72212 598076).nam` on 2026-12-28) and Audio File path `Lenny Kravitz - Are You Gonna Go My Way - backing (no guitar).flac`; and `WICA` at index 1, created by the 2026-12-26 Green Day deploy, with NAM path `Green Day - When I Come Around (Tone3000 96546 807422).nam` and Audio File path `Green Day - When I Come Around - backing (no guitar).flac` (live Audio File output length 179.77 s, 2 channels). The other 25 boards (9 custom, 16 factory) are unchanged and still load (any that include Audio File use stock v150.22); all 4 banks and earlier backups are untouched. The pre-change backup `C:\Users\bmogi\Music\GuitarPipeline\backups\pistomp-20261225-074330` keeps the two-snapshot Practice board, the post-change backup `pistomp-20261225-083431` (542 user files; `pistomp_backup.zip` SHA-256 `4ccb9b45903cc05c15385af9f8c1654a78a8bc03db6e87c16d10902f1dce60e4`) records the board without `Default`, and the abbreviation redeploy backup `pistomp-20261225-231636` (27 boards; 4 banks; 548 user files; `pistomp_backup.zip` SHA-256 `f15d53bf7d7aff0197458e02aca1dbf91d0d6a4716ef214dec22dcb9e5f84b88`) records the board with `AYGGMW` and the old full-name snapshot removed. The 2026-12-26 Green Day deploy saved fresh backup `C:\Users\bmogi\Music\GuitarPipeline\backups\pistomp-20261227-011550` (27 boards: 11 custom, 16 factory; 4 banks; 519 user files; `pistomp_backup.zip` SHA-256 `9a4425f1e6e45266010a2552226133adb611f03f441ff2456c95e08301372ba7`), added `WICA` at index 1, verified its snapshot/audio settings and footswitch D binding, and restored `current_before` `When_I_Come_Arou.pedalboard`. The live suite `guitar-pipeline/test_audiofile_plus.py` verified bundle metadata and live load, seek jump, A/B loop wrap, and loading all 26 boards. On 2026-12-28 the AYGGMW tone fix first backed up the Pi-Stomp and MOD Desktop boards (`pistomp-20261228-pre-ayggmw-tone-fix`: 27 boards, 4 banks, 533 user files, `pistomp_backup.zip` SHA-256 `1524b9c3bb2f3e04407c3f0d7c07e696b1168d22464c35d898d69a6d03c75b2f`; MOD Desktop `backups\mod-desktop-20261228-pre-ayggmw-tone`), then redeployed `AYGGMW` with the new NAM path while keeping NAM Input/Output levels 0.0/0.0, `quality_scale` 1.0 and the `WICA` snapshot unchanged. That deploy recorded the NAM capture check (gain heuristic 0.753, loudness -14.69 dB, cabinet included, no tone warnings) and saved fresh backup `pistomp-20261228-060014` (27 boards, 4 banks, 533 user files, 648 archive entries, `pistomp_backup.zip` 518,848,184 bytes, SHA-256 `8c02b82151e84847a43f72bbf0c8dee6d498d6a057fcd769d80fc5cf93ebe959`).
- Pi-Stomp board `Rehearsal Backing` (bundle `/home/pistomp/data/.pedalboards/Rehearsal_Backin.pedalboard`) is installed and listed, with NAM 2.0, four Audio File Plus 4.2 players (`drums`, `bass`, `vocals`, `click`) and Stem Cycler 1.4 (`urn:mogul:stem-cycler`, with the `state` output, `stem_run`/`stem_seek`/`click_loop_cv` CV outputs, `flip_bass`/`flip_drums`/`flip_vocals`/`pre_roll`/`snapshot`/`click_loop` inputs at their neutral or per-set values and modgui files). Footswitch B (MIDI channel 14, CC 61) is bound to `cycler/next`; the HMI keeps B's default long-press `next_snapshot`, and the patched `footswitch_chords.py` repeats a solo `next_snapshot` every 1.0 s after the 0.5 s long-press while B stays held. The board holds 22 snapshots at indexes 0-21 in whole-then-section start order. Indexes 0-10 are Lenny Kravitz's snapshots with shared song tag 1 and section-first abbreviated names: `Whole - Rehearsal - AYGGMW` at index 0 (saved current snapshot 0) followed by `Intro - Rehearsal - AYGGMW`, `Verse - Rehearsal - AYGGMW`, `Chorus - Rehearsal - AYGGMW`, `Interlude - Rehearsal - AYGGMW`, `Verse 2 - Rehearsal - AYGGMW`, `Chorus 2 - Rehearsal - AYGGMW`, `Breakdown - Rehearsal - AYGGMW`, `Solo - Rehearsal - AYGGMW`, `Interlude 2 - Rehearsal - AYGGMW` and `Outro-Chorus - Rehearsal - AYGGMW`. Indexes 11-21 are Green Day's snapshots added on 2026-12-26 with shared song tag 2: `Whole - Rehearsal - WICA` followed by `Intro - Rehearsal - WICA`, `Verse - Rehearsal - WICA`, `Pre-Chorus - Rehearsal - WICA`, `Chorus - Rehearsal - WICA`, `Verse 2 - Rehearsal - WICA`, `Pre-Chorus 2 - Rehearsal - WICA`, `Chorus 2 - Rehearsal - WICA`, `Solo - Rehearsal - WICA`, `Pre-Chorus 3 - Rehearsal - WICA` and `Outro-Chorus - Rehearsal - WICA`. There is no `Default` or old-format snapshot. The 2026-12-25 deploy saved fresh backup `C:\Users\bmogi\Music\GuitarPipeline\backups\pistomp-20261225-074330` (27 boards: 11 custom, 16 factory; 4 banks; 533 user files; `pistomp_backup.zip` SHA-256 `f383c124708143926080cdd4b7b8d6d5c0fa54ad6fb5f19fedabf4f9fb1d8938`), installed Stem Cycler 1.2 built from `stem-cycler.lv2` (archive SHA-256 `1ff136f856ae57137ef2c8ff53a8199eb12304d1b5a31d67baaaf74353cc7c26`, `lv2:minorVersion` 1, `lv2:microVersion` 2, MOD-UI version `1.2`), rewrote all 11 snapshots with neutral 0.5 flip values, verified the saved bundle including whole-song snapshot 0 `loop_start` 0.998831845 %, and restored `current_before` `Practice_Backing.pedalboard`. The full-stem pre-roll deploy (2026-12-26, helper 0.31.0, Stem Cycler 1.4 built from `stem-cycler.lv2`, archive SHA-256 `72e4230ff162c01cc49724e7725bcf0bf7a2111f5ad5b0541e4747fc19bfa178`, `lv2:minorVersion` 1, `lv2:microVersion` 4, MOD-UI version `1.4`) reused verified backup `pistomp-20261226-003812` and replaced the slice uploads with the 3 shared full stems plus 11 click files (14 audio files); it stores per-role loop points, `pre_roll` seconds, `click_loop` percent and one `snapshot` token per snapshot, adds the `/cv/graph/cycler/click_loop_cv` map onto the click player's `loop_start` so a playing snapshot switch does not lose the click loop point when Audio File Plus reloads its click file, and verifies the bundle. The live suite passed board, states, pre-roll (stems released after 2.28 s), whole-song sync (wrap 214.75 s, max spread 90.0 frames), section wrap (13.78 s, max spread 310.4 frames) and cpu-load (12,232 plugin readings, max spread 498.4 frames) in `evidence/rehearsal-live.json`; the reboot check passed on the earlier 1.3 deploy in `evidence/rehearsal-live-rest.json` and was not rerun after the click loop CV port. After live verification, `rehearsal "<song>" --prune-uploads-only` removed 70 superseded rehearsal uploads, left the 14 kept audio files on the Pi-Stomp, and recorded `removed_uploads` with `pending_removals` empty and `pruned_utc` 2026-12-26T08:38:55Z in `practice.json`. The 2026-12-26 abbreviation redeploy saved fresh backup `C:\Users\bmogi\Music\GuitarPipeline\backups\pistomp-20261226-003812` (27 boards: 11 custom, 16 factory; 4 banks; 588 user files; `pistomp_backup.zip` SHA-256 `04ed97efeb030232eeb3bb3a2a7857f8c12711f1206ce66f359f37d6f053f8b3`), installed Stem Announcer 1.0 built from `stem-announcer.lv2` (archive SHA-256 `b520d4cff7bdc202010a5b1a220e87a0f458bb4619b14887849abb5a652f0bbc`), verified the saved bundle with the abbreviated snapshot names and all 11 snapshots' Seek 100, and restored `current_before` `Practice_Backing.pedalboard`. The live suite `test_rehearsal_live.py` verifies the bundle, snapshots, CV maps (including the click loop map), MIDI binding, eight states, pre-roll and whole and section wrap sync, rollback, reboot persistence and four-file streaming under CPU monitoring on the Pi-Stomp; the `:bypass` CV fallback has host-test coverage only because the device accepts Enabled CV addressing.
- MOD Desktop 0.14.4 is installed at `C:\Program Files\MOD Desktop` (NAM `lv2:minorVersion 2`, Audio File 160) with the Focusrite USB ASIO device chosen. `Practice_Backing.pedalboard` has staged `AYGGMW` and `WICA`: the Lenny Kravitz song files (NAM 295,647 bytes, SHA-256 `7e0c13898549221ebd5ff7da1622df6893f46a0404edfaee912f129b6c2406f1`, backing 28,174,987 bytes, SHA-256 `7d7b669a7570ba94a0c08cd92bf76abd12ae3381d9807e046f1b5773dd7d244b`) and the Green Day - When I Come Around NAM (294,153 bytes, SHA-256 `61992cdf5d48783ea3a964b4b019e2fa8b92e290fe76189f0bbe3ccdd70bc6f0`) and backing (36,951,824 bytes, SHA-256 `15ecf84e1e80a968a045d748de59c65f932b6449e8682f85ba4a6d2e22a7972c`) in `...\user-files\NAM Models\` and `...\Audio Tracks\`. On 2026-12-28 the redeployed `AYGGMW` snapshot at index 0 uses the new Skylark Coles Center NAM; `WICA` at index 1 is unchanged; the live check loaded `AYGGMW` with NAM Input/Output levels 0.0/0.0, `quality_scale` 1.0, Audio File `length` 215.35 s and `num_channels` 2 and a non-empty NAM path echo. On 2026-12-28 the board documentation fix backed up the boards to `backups\mod-desktop-20261228-pre-board-notes`, rewrote the bundle with only `nam`, `audiofile` and unconnected `notes` blocks, the five canonical arcs and a 307-character `PRACTICE BACKING` note (font 20, at `(1240, 400)`) in both `AYGGMW` and `WICA`, and reloaded `AYGGMW` live with path echoes, length 215.35 s and 2 channels; current files are `Practice_Backing.ttl` SHA-256 `c9ce7e8fa32d813980391ba47f87bf885a5641803dcce4ebb0c99ce6d05971b8` and `snapshots.json` SHA-256 `4e3ff72d424babc1137f9a3fb9e1d49e10b2774af746b8caee6ee39e42df5d7a`.
- `Rehearsal_Backing.pedalboard` on MOD Desktop carries 22 snapshots: 11 for `AYGGMW` at indexes 0-10 (switched to the Skylark Coles Center NAM on 2026-12-28) and 11 for `WICA` at indexes 11-21 (`Whole - Rehearsal - WICA` through `Outro-Chorus - Rehearsal - WICA`), with `current` index 0 (`Whole - Rehearsal - AYGGMW`). The mirror copied the WICA NAM and 14 rehearsal audio files (drums, bass, vocals, whole and section click files) into `...\user-files\NAM Models\` and `...\Audio Tracks\`, kept Neural Amp Modeler and four stock Audio File players, and omitted the unavailable Stem Cycler and Stem Announcer. The live check loaded `Whole - Rehearsal - AYGGMW` (index 0: path echoes for NAM, drums, bass, vocals and click; lengths 215.353 s for the three stems and 217.526 s for click, 2 channels each) and `Intro - Rehearsal - AYGGMW` (index 1: click echo and click length 35.254 s, stems still 215.353 s). The mirror itself left the Pi-Stomp boards and backups untouched; the Pi-Stomp rehearsal deploy switched snapshots 0-10 to the new NAM in place, kept `WICA` indexes 11-21 unchanged and restored `current_before` `Are_You_Gonna_Go.pedalboard`, reusing the verified pre-change backup `pistomp-20261228-pre-ayggmw-tone-fix`. On 2026-12-28 the board documentation fix rewrote it with only `nam`, `bass`, `click`, `drums`, `vocals` and unconnected `notes` blocks, 11 canonical arcs and a 358-character `REHEARSAL BACKING` note (font 20, at `(1420, 70)`) in all 22 snapshots, and reloaded two snapshots live; current files are `Rehearsal_Backing.ttl` SHA-256 `b7adf78ca423e0382e7baa2b1b527819cba3e5dd7f62413a8ee8472021a8af2e` and `snapshots.json` SHA-256 `779c4726942e41ebf133e7912bef2c12d3ccb2161e03681eaf4d7d61cd6f5226`.
- `Songs\Lenny Kravitz - Are You Gonna Go My Way\` holds `practice.json`, the exported no-guitar FLAC in `backing\` (28,174,987 bytes, SHA-256 `7d7b669a7570ba94a0c08cd92bf76abd12ae3381d9807e046f1b5773dd7d244b`), and the deployed snapshot state. The Pi-Stomp backup taken before the Audio File Plus backing deploy is `C:\Users\bmogi\Music\GuitarPipeline\backups\pistomp-20261224-030106` (26 boards: 10 custom, 16 factory; 4 banks; 355 user files; `pistomp_backup.zip` SHA-256 `1688747c6ec1469b17f419fa0a9c7c29f3d6405f4971f858d52e9538344c82d4`). The `deploy` rerun after the Audio File Plus rebuild verified the saved song snapshot has `bypassed: true` and `enabled: 0.0`, live `length` 215.35 s and 2 channels while loading, and the footswitch D binding (`audiofile/enabled`, channel 13, CC 63).
- `Songs\Green Day - When I Come Around\` holds `practice.json`, `sections.json` (10 shared-Sheet sections from map tab `WICA`, 71 measures reconciled to StemDeck job `202218bbdeda`'s 71-bar grid), the exported no-guitar FLAC in `backing\` (36,951,824 bytes, SHA-256 `15ecf84e1e80a968a045d748de59c65f932b6449e8682f85ba4a6d2e22a7972c`), and the deployed `Practice Backing` snapshot `WICA` at index 1 (NAM path `/home/pistomp/data/user-files/NAM Models/Green Day - When I Come Around (Tone3000 96546 807422).nam`, Audio File path `/home/pistomp/data/user-files/Audio Tracks/Green Day - When I Come Around - backing (no guitar).flac`, live length 179.77 s, 2 channels, Enabled 0, Volume 100, Host Sync 0, Loop Mode 1). The Pi-Stomp backup taken before these deploys is `C:\Users\bmogi\Music\GuitarPipeline\backups\pistomp-20261227-pre-green-day` (27 boards: 11 custom, 16 factory; 4 banks; 518 user files; `pistomp_backup.zip` SHA-256 `ac95fdc22cc33c2e6e4a380afa8fa2e6f241ae34c050f969b5410e016bd561c9`); the `Practice Backing` deploy saved fresh backup `C:\Users\bmogi\Music\GuitarPipeline\backups\pistomp-20261227-011550` (27 boards: 11 custom, 16 factory; 4 banks; 519 user files; `pistomp_backup.zip` SHA-256 `9a4425f1e6e45266010a2552226133adb611f03f441ff2456c95e08301372ba7`) and restored `current_before` `When_I_Come_Arou.pedalboard`. The `Rehearsal Backing` deploy reused the verified pre-deploy backup `pistomp-20261227-pre-green-day`, uploaded the 14 Green Day rehearsal audio files (3 shared stems and 11 click files), saved `Whole - Rehearsal - WICA` through `Outro-Chorus - Rehearsal - WICA` at indexes 11-21 with song tag 2, verified the saved `Rehearsal Backing` bundle and restored `current_before` `When_I_Come_Arou.pedalboard`; Green Day `practice.json` records `rehearsal.sets` for the whole song and 10 sections with `snapshot_index` 11-21, `snapshot_token` 1-11, `pre_roll_seconds` 2.607-2.712, and the deploy `verification` with 22 snapshot names and current snapshot 0. The Green Day live rehearsal suite passed board, states, pre-roll (18 samples, stems released after 2.78 s), whole-song sync (wrap at 179.30 s, max spread 1293.4 frames, ignoring one isolated 23167.99-frame feedback spike) and Chorus section wrap (12.67 s, max spread 216.8 frames) in `evidence/green_day_rehearsal_live_verified.json`; two further sync and section runs also passed in `evidence/green_day_rehearsal_live_rerun2.json` and `evidence/green_day_rehearsal_live_rerun3.json`.
- Pi-Stomp `mod-host-pistomp` is rebuilt locally as `0.10.6-10+cvfix3` (from stock `0.10.6-10`) with `guitar-pipeline/mod-host-cv-fix/mod-host-cv-fix.patch` and `mod-host-cpu-monitor.patch` on TreeFallSound/mod-host commit `45abf7a0`. The built package (`SHA-256 be6a3db2cafde706242e587d969d104fe4f4a3c95e56c5d2a0430f00bc3e9a7a`), installer bundle (`SHA-256 3c7ad783f418d665674965d416c608a4c743bc1138248484a5cc57432102c1b8`) and patches are saved in `C:\Users\bmogi\Music\GuitarPipeline\backups\mod-host-pistomp-0.10.6-10+cvfix3\`; `/usr/bin/mod-host` on the device has SHA-256 `9b14f501c6fbb15577b210aa824938280ac3f2bb8b68813e2b582aefeac93304`, and `/usr/bin/hmi-reset` has SHA-256 `8771ab6b9da81fe4cb18c8346ac4d06b617e12b2414242041064971951e7d558`. On 2026-12-24 `deploy.py` installed `0.10.6-10+cvfix3` first over `0.10.6-10+cvfix2` and then again after the quiet-period rebuild, each time with dpkg exit 0, mod-host and mod-ui active, the installer bundle removed and the board restored. With that final `0.10.6-10+cvfix3`, `test_rehearsal_live.py` passed the board check, all eight footswitch B states (000, 111, 110, 101, 100, 011, 010, 001, 000), whole-song sync (wrap at 216.91 s, max spread 588.0 frames), section keep-mix recall (wrap 13.39 s, max spread 0.0 frames; three section-only runs measured 0.0, 1058.4 and 0.0 frames), reboot (uptime 467 -> 12) and CPU-load streaming (3407 readings, max spread 1528.8 frames), and `python -m unittest test_rehearsal` passed 40 tests in each of ten consecutive runs. Earlier with `0.10.6-10+cvfix2` `test_pistomp_endpoints.py` passed the CPU-load streaming and reboot uptime-reset checks and `test_modhost_cv.py` passed all CV mapping checks; the Rehearsal Backing live proof passed its reboot and CPU-load checks.

## Limits

- Stems are approximate; Demucs six-stem output can leave bleed or artifacts.
- A capture, IR and EQ get close to the record, not identical. Audition alternates on the Pi-Stomp through the Headrush FRFR if the first one feels off.
- Tone3000 capture names are user-typed and carry no guaranteed provenance.
- Only download and separate audio you have the right to use, and do not share stems or captures.
- The Stem Announcer has eight fixed phrases and no speech engine; rewording a phrase means replacing its WAV clip and rebuilding the bundle on the PC. Its audio plays over the running mix at Volume 100 with no ducking, and its clips have host-test and bundle-check coverage in `stem-announcer.lv2/` while the live board deploy and audible Pi-Stomp check remain to be run. The announcer's first block after activation stays silent, so a snapshot load that keeps a playing mix does not re-announce the current state.
- Stock Audio File v150.22 repeats or pauses only the whole file. It has no timecode seek, section jump or section loop, and the helper does not bind Loop Mode to footswitch C. Audio File Plus 4.2 adds Seek, Loop Start, Loop End and Keep Loop On Track on `Practice Backing` and the four players of `Rehearsal Backing` only. A mirrored MOD Desktop `Rehearsal Backing` board converts those four players to stock Audio File when Audio File Plus is absent, so it carries all snapshot names and audio files but no stem mix automation or section start offset: all four players start bypassed, and a section snapshot only switches the short click file while the shared stems still start at 0.
- `Rehearsal Backing` mix state is driven by Stem Cycler CV outputs; the live check injects footswitch B values through the TouchOSC MIDI loopback as a stand-in for a physical press and reads MOD-UI ports and position outputs, not the physical switch hardware. The footswitch alternates 127/0 between presses, so each tap is one edge; a physical tap of B sends that same CC 61 over Midi Through into `system:midi_capture_1` and `mod-host:midi_in`. The generated click is the count-in bar only, in the `click` file: it plays when a playing state leaves 000, at the guard-plus-lead-in offsets (0.25, 0.72, 1.21 and 1.68 s for the whole song; first beat accented at 1760 Hz), and is silent after the bar while the click player stays at Volume 100 in every playing state. A hold of B loads the next section snapshot: from parked 000 it stays parked, so no click or count-in plays until a tap of B or a stem flip leaves 000; while a mix is playing, a changed snapshot token holds all players off for 0.5 s, then restarts that mix's click count-in and pre-roll and starts the shared stems at the new section's loop point. The default run builds every section in `sections.json` sorted by start with duplicate names suffixed in start order. The HMI hold-repeat is tested in host tests against the pi-Stomp 3.4.2 `FootswitchChords` source and its install is verified live; the physical B button's tap and hold timing remains the captain's field check. Rollback restores the previous current board; deleting `Rehearsal Backing`, the Stem Cycler bundle or the HMI patch is manual through MOD-UI or the recorded backup restore. The `:bypass` CV fallback path is exercised by a host test; the live check follows whichever `cv_mode` the deploy recorded, so the live Pi-Stomp only uses `:bypass` if its MOD-UI refuses Enabled CV addressing. On 2026-12-25 the live check also recorded the board output through MOD-UI's recorder: from parked 000 each Flip control committed through MOD-UI `param_set` (the HMI parameter path) toggled its stem on 1.0 and back off on 0.0 (states 4, 6 and 7, with only that stem and click at Volume 100), the recorded output held the four count-in clicks at 0.25, 0.72, 1.21 and 1.68 s (first accented at 1760 Hz) after leaving 000, and drums, bass and vocals each appeared in their recorded output at their stem entry times and were cut when their Flip was switched off; the physical B button's tap and hold timing remains the captain's field check.
- Audio File Plus 4.2 is installed on the Pi-Stomp only; MOD Desktop 0.14.4 keeps stock Audio File 160 and has no seek or section loop. Direct Google Docs reading (as opposed to the shared Google Sheet via the Sheets API) and DeFormer stem splitting are out of scope for this workflow; the local section table fallback stays in `sections.txt`, and new songs download with the `youtube` command, `sync`, the local `split` command or an existing StemDeck job. `sync` needs StemDeck for an exported backing or rehearsal stems and the Pi-Stomp for a missing or stale deploy, so a sync that only reads Sheet sections still needs both services reachable whenever a song has undeployed stages; songs with no `sections.json` skip the rehearsal stage and report `rehearsal pending`. `sync` decides what needs deploying from each song's recorded `practice.json` state; it does not query the live Pi-Stomp snapshot lists, so a snapshot deleted by hand on the Pi-Stomp still looks deployed until its deploy record is cleared or the song is redeployed.
- Full stems are longer than Audio File Plus's 30 s streaming threshold, so the three stems stream through its 6 s ring buffer; a section wrap or pre-roll release seeks each stem to its loop start, which can flush and refill the buffer. All three stems seek together from the same `stem_seek` CV and keep their aligned positions, and the live suite measures their position spread across whole-song and section wraps; any audible refill gap is common to the stems and under the 55 ms live spread limit. The per-section click files are short and load entirely.
- `sections` never guesses boundaries: a measure count that disagrees with StemDeck's bar grid stops before PATCH and asks for a corrected table or grid.
- MOD-UI's snapshot loader skips specially designated ports such as Audio File Enabled, so a song snapshot stores Enabled 0 with Audio File bypassed. Verify on the Pi-Stomp that switching songs leaves the backing off; the captain's footswitch press and recall check remain the field test.
- MOD Desktop 0.14.4 is a parallel practice station, not a replacement for the Pi-Stomp, and its pedalboards stay on the PC. It has no Share button, Banks, Plugin Store or File Manager, and no footswitch on the PC: the copied MIDI binding needs a MIDI input and is untested. Copying a board back to the Pi-Stomp would need its plugin version fields rebuilt. Audio File still plays, pauses and repeats the whole file only (no seek or section jump). The mirrored `Rehearsal Backing` board has no Stem Cycler or Stem Announcer on stock MOD Desktop, so its CV mix gates, pre-roll, click loop CV and announcer are absent; each player must be enabled by hand and section snapshots change only the click file. MOD Desktop still holds its loaded pedalboard folder open; the mirror updates files in place when Windows refuses the folder rename, and an obsolete file locked by MOD Desktop may remain in the bundle folder. Each mirrored board carries a Notes documentation panel at its own canvas spot; Notes has no audio ports and is intentionally unconnected, and its board-specific text lives in every snapshot, so it shows once a snapshot loads and switching snapshots never brings back the copied NAM sample instructions. The mirror drops any source plugin block outside the board's canonical chain, so stray sample-board components are omitted and recorded under `removed_instances` instead of appearing unconnected on the board.
- The helper mirrors to MOD Desktop only when its checks pass: the installed NAM TTL reports `lv2:minorVersion` 2 or higher (old 0.0.12 NAM 1.0 is refused), its `plugins\*.lv2\manifest.ttl` files advertise Neural Amp Modeler and Audio File or Audio File Plus, and the resolved data, `user-files` and `pedalboards` folders exist. Missing pieces record `skipped` with a reason without touching MOD Desktop; write or validation failures record `failed` without failing an already-saved Pi-Stomp deploy. MOD Desktop's folders follow the Windows Documents folder, which may be OneDrive-redirected; use the helper's resolved paths or pass `--mod-data-dir` / `--user-files` / `--pedalboards-dir` when diagnosing a custom setup.
- The helper needs StemDeck 0.23.0 at `http://127.0.0.1:8000`, Pi-Stomp MOD-UI on port 80 and its file manager on port 8081; the MOD Desktop mirror and live checks also use `http://127.0.0.1:18181` when MOD Desktop is running. A saved board and a physical footswitch D press remain the final field checks; the helper verifies the saved snapshot paths, Enabled 0 and MIDI binding.
- The `youtube` command writes the logged-in browser cookies to `C:\StemDeck\data\cookies.txt` (backing up the previous file as `cookies.txt.bak`), which StemDeck's Experimental `YouTube cookies` setting reads. Keep those cookie files private and out of git, logs, screenshots and evidence; the browser profile must already be signed in to YouTube. The helper resolves Firefox Profile Group display names through Firefox's `Profile Groups\*.sqlite` database (other browser specs pass to yt-dlp unchanged). StemDeck 0.23.0 retries a failed YouTube request with the configured cookies only after its bot-check errors, so a bare `HTTP Error 403: Forbidden` that does not mention a bot check may still require a fresh cookie export or a retry from StemDeck.
- MOD-UI's bundle loader drops MIDI addressings on specially designated ports such as Audio File Enabled, so a saved `Practice Backing` reopened in MOD-UI loses the footswitch D binding until `deploy` repeats MIDI learn. `deploy` does that before every save; the 10-second loopback device use is restored afterward. If a deploy is interrupted mid-learn, check the Pi-Stomp MIDI device list.
- MOD-UI's snapshot loader skips specially designated ports such as Audio File Enabled, so a song snapshot stores Enabled 0 with Audio File bypassed. Verify on the Pi-Stomp that switching songs leaves the backing off; the captain's footswitch press and recall check remain the field test.
- Audio File Plus Seek and loop controls need Host Sync 0; `section` forces it. Seek and loop changes made through `section` are runtime cues, not snapshot data; a snapshot recall starts from the stored loop/full-track state. MIDI CC resolution is coarse (128 steps, about 1.70 s per step on the 215.353 s backing), so use `section` or snapshot recall for exact section jumps; no physical footswitch was tested for seek or A/B this round.
- Files longer than 30 s stream through Audio File Plus's 6 s ring buffer, so a far seek may play silence until the buffer refills. The plugin was cross-built for aarch64 in a bookworm container; the Pi-Stomp's own build toolchain was not exercised. MOD-UI's `/effect/install/` has no documented uninstall endpoint, so rollback deletes the bundle through MOD File Manager if wanted or leaves it unused beside stock Audio File.
- The plugin CV mapping, CV reassertion, CPU monitor and reboot fixes are local device packages (`mod-host-pistomp` `0.10.6-10+cvfix3` and `/usr/bin/hmi-reset`); a pi-Stomp OS update that reinstalls or upgrades the stock `mod-host-pistomp` or `mod-ui` packages replaces `/usr/bin/mod-host` or the helper and can bring the CV mapping crash, CPU monitor false response or reboot HTTP 500 back until `mod-host-cv-fix/build.sh` and `deploy.py` are run again. Run `test_modhost_cv.py` and `test_pistomp_endpoints.py` after OS updates.
