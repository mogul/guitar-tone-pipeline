# Guitar practice and Pi-Stomp tone pipeline

A repeatable, $0, no-subscription route from an assigned song to a six-stem StemDeck practice session, a Tone3000 NAM capture and a footswitch-toggled backing track on the Pi-Stomp v3, with a parallel practice station in MOD Desktop 0.14.4 on the PC. Helper version 0.24.0.

## What is installed

| Piece | Where | Notes |
| --- | --- | --- |
| StemDeck v0.23.0 | `C:\StemDeck\StemDeck.exe` | Portable app; no installer exists. Keeps its library, models and settings inside `C:\StemDeck\data`. Local API at `http://127.0.0.1:8000`. |
| Pipeline helper v0.24.0 | `C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py` | Python 3 standard library only. `lookup`, `search`, `add`, plus the backing workflow stages `split`, `sections`, `backing`, `deploy`, `desktop` and `practice`. |
| Song folders | `C:\Users\bmogi\Music\GuitarPipeline\Songs\<Artist - Title>\` | `stems\`, `tone\`, `tone\alternates\`, `tone-notes.md`, `pistomp.txt`; workflow state in `practice.json`, tables in `sections.txt`, manual sections in `sections.json`, exported audio in `backing\`. |
| Pi-Stomp boards | `http://pistomp.local/` | Generic `Practice Backing` board (NAM 2.0 + Audio File v150.22) with one snapshot per song; the older per-song boards remain as fallback. |
| MOD Desktop 0.14.4 | `C:\Program Files\MOD Desktop\` | Windows PC practice station with NAM 2.3 and Audio File 160 (Carla). Data, user files and user pedalboards live under the Windows Documents folder's `MOD Desktop` folder; on this PC Documents is OneDrive-redirected, so the live folder is `C:\Users\bmogi\OneDrive\Documents\MOD Desktop`. Web GUI at `http://127.0.0.1:18181`; its user files are `...\user-files\NAM Models` and `...\user-files\Audio Tracks`. |

No account is needed for ToneAdapt community pages or Tone3000 capture downloads. Captures are for personal use only; do not share or redistribute them.

## Per-song steps

### 1. Get the audio

Use a School of Rock copy, a CD rip, or another copy you have the right to use. On this PC, `yt-dlp` is installed:

```
yt-dlp -f "bestaudio[ext=m4a]/bestaudio" -o "source.%(ext)s" "PASTE_SONG_URL"
```

Put `source.m4a` in the song folder and import it in StemDeck. StemDeck reads MP3, WAV, FLAC, OGG, Opus, M4A and MP4. StemDeck's own online search (Settings, Experimental) can also import a link.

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

### 5. Backing track, sections and per-song snapshot (helper v0.23.0)

Put the song's split audio in StemDeck first, or keep an existing done StemDeck job. The helper records the job and all later state in the song folder's `practice.json`. Every stage accepts `--dry-run` and prints its plan without changing StemDeck, the Pi-Stomp or `practice.json`.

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
```

- `split` uploads local audio or submits a URL to StemDeck, polls `GET /api/jobs/{id}` and records the job id. A recorded job that is active is resumed; a recorded done job is reused. Cancel only with `--cancel`. A recorded failed job is replaced only when you pass a new `--audio` or `--url`.
- `sections` writes only on a complete reconciliation. It PATCHes `GET/PATCH /api/jobs/{id}/sections` with `id`, `name`, `start`, `end`, `color`, inferred `kind` and `locked: true`, checks that the response says `sections_source: manual`, and saves `sections.json`. Re-running an unchanged table sends no PATCH.
- `backing` exports every job stem except `guitar` at gain 1 through `GET /api/jobs/{id}/mixdown.flac` (or `.mp3` with `--format mp3`). Add `--omit drums` (repeatable) for a band mix without drums. It refuses if the job has no guitar stem, saves the file under `backing\` with the song name and omitted stems in its name, and records its path and SHA-256 in `practice.json`. Re-running an unchanged backing reuses the file; different omit sets each keep their own file.
- `deploy` uploads the chosen `.nam` to Pi-Stomp `NAM Models` and the backing file to `Audio Tracks` through the MOD file manager on port 8081 (multipart `file[]`), skipping a file whose name and byte size already match. It loads `Practice Backing`, sets both paths through MOD-UI `patch_set`, sets Audio File Volume 100 and Host Sync 0 through `param_set`, and disables Audio File with `param_set :bypass 1` (MOD-UI records its designated `Enabled` port at 0 and the plugin as bypassed). The NAM plugin's input and output levels stay as the board base (the `Default` snapshot). Because MOD-UI drops MIDI addressings on designated ports such as `Enabled` when it loads a saved bundle, `deploy` repeats the footswitch D MIDI learn (temporarily adding the TouchOSC loopback MIDI device, sending CC 63 on channel 14, then restoring the original device list) before saving. It creates a snapshot named exactly the song title with `snapshot/saveas`, or updates the same-name snapshot with `snapshot/save` on a rerun (never a duplicate). It saves the `Practice Backing` bundle, reads back `snapshots.json` (and the main TTL) from `pack_bundle`, saves a fresh Pi-Stomp backup under `backups\pistomp-<UTC time>` (short dated folder so deep NAM model paths stay under Windows' 260-character limit), and restores the previously current board. Snapshot index, file paths, upload results and verification output are recorded in `practice.json`.
- `practice` runs `split`, `sections`, `backing` and `deploy` in order in one command. Finished stages skip. Use `--skip-sections` to leave the saved sections unchanged when no reconciled table is available yet. `--nam` overrides the capture chosen from `pistomp.txt` or the song's `tone\` folder, and `--backing` overrides the recorded backing.

One-command run for a song whose table reconciles:

```
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" practice "Artist - Title"
```

On the Pi-Stomp select `Practice Backing` on the board menu, then long-press A or B to pick the song snapshot. Each song snapshot starts with the backing off. A click of footswitch D toggles Audio File `Enabled`, pausing or resuming the backing; A/B long-press navigates snapshots, C stays free (and long-press C opens the tuner). Each song snapshot stores both file paths, its NAM levels, Audio File Volume, `Enabled 0` and Host Sync 0. Loop Mode stays on, so the stock Audio File plugin repeats the whole file.

### 6. Put the captures on the Pi-Stomp v3

1. Connect the Pi-Stomp to the same Wi-Fi and open `http://pistomp.local:8081/` (MOD File Manager).
2. Open `NAM Models`, upload the chosen `.nam` (and any alternates) from the song's `tone\` folder. Spaces and brackets in the file name are fine; subfolders are walked too.
3. Open `http://pistomp.local/`, add **Neural Amp Modeler**, connect `capture_1` to its input and its output to `playback_1` and `playback_2`, then pick the capture in the plugin's **Neural Model** list.
4. An `amp-cab` capture needs no cabinet IR. Add an IR loader only when a capture is `amp` only.
5. Set the NAM plugin's Input Lvl and Output Lvl so the meter stays out of the red, then save the pedalboard under the song title and add it to a bank (`Banks`).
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
- User pedalboards: `C:\Users\bmogi\OneDrive\Documents\MOD Desktop\pedalboards` (`Practice_Backing.pedalboard`)

The helper asks Windows for the real Documents folder and also honors `MOD_DATA_DIR`, `MOD_USER_FILES_DIR` and `MOD_USER_PEDALBOARDS_DIR` when set, matching the env vars the MOD Desktop launcher gives its own processes.

#### Stage the song for the PC

From the song folder, after `backing` has recorded its FLAC:

```
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" desktop "Artist - Title"
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" desktop "Artist - Title" --dry-run
python "C:\Users\bmogi\Music\GuitarPipeline\tools\guitar_pipeline.py" desktop "Artist - Title" --bundle-source "C:\Users\bmogi\Music\GuitarPipeline\backups\pistomp-20261223-085737"
```

- The stage first checks `C:\Program Files\MOD Desktop\plugins\neural_amp_modeler.lv2\neural_amp_modeler.ttl` reports `lv2:minorVersion` 2 or higher and refuses to write when it sees NAM 1.0 (0.0.12).
- It resolves the song's chosen `.nam` from `practice.json` (`nam`, falling back to `pistomp.txt`) and its backing from `practice.json` (`backing_last`); `--nam` and `--backing` override them.
- It copies the `.nam` into `...\user-files\NAM Models\` and the backing file into `...\user-files\Audio Tracks\`, skipping a copy when the existing name and byte size match.
- It reads the generic `Practice Backing` bundle from the Pi-Stomp at `GET http://pistomp.local/pedalboard/pack_bundle/?bundlepath=/home/pistomp/data/.pedalboards/Practice_Backing.pedalboard` (read-only). `--bundle-source` takes a local backup folder (such as a `backups\pistomp-...` directory), a `.pedalboard` folder, or a bundle `.tar.gz`/`.zip` when the Pi-Stomp is offline.
- It writes `...\MOD Desktop\pedalboards\Practice_Backing.pedalboard`, replacing it when its content changes and leaving it untouched otherwise. Every snapshot's `/home/pistomp/data/user-files/...` NAM and Audio File paths are rewritten to the Windows user-files paths; the `Default` snapshot stays empty.
- The snapshot named after the song keeps NAM Input/Output levels and `quality_scale` 1, Audio File bypassed `true`, `enabled` 0, `volume` 100, `host_sync` 0 and `loop_mode` 1, so it starts with the backing off. A missing song snapshot is added from `Default`; an existing one is updated in place.
- It verifies the saved `snapshots.json`, both staged files, the two plugin blocks, the five connections and the TTL title `Practice Backing`, and records the `desktop` block (bundle, user-files paths, sizes, SHA-256 values and verification) in `practice.json`.
- When MOD Desktop answers at `127.0.0.1:18181`, it also checks `/pedalboard/list` shows `Practice Backing` unbroken and loads the song snapshot to confirm a non-empty NAM `patch_set` echo and Audio File `length` and `num_channels` above 0. It records the live result or records that the app was not answering. A running MOD Desktop caches its pedalboard list; the helper nudges that cache when the newly written board is not listed yet. The stage never writes to the Pi-Stomp or its backups.

#### Daily use on the PC

1. Run the `desktop` command for the song (rerun it after changing the capture or backing; matching files skip and the snapshot updates in place).
2. Open `http://127.0.0.1:18181`, choose `Practice Backing`, then pick the snapshot named after the song.
3. Click the Audio File plugin's power/bypass toggle to start the backing, and click it again to pause. The snapshot starts bypassed, so nothing plays until the click.
4. Plug the guitar into the Scarlett input 1 and listen on the 2i2 outputs. The NAM capture provides the guitar tone; the same song snapshot still works on the Pi-Stomp unchanged.

## Practice Backing board layout

The generic `Practice Backing` board is saved at `/home/pistomp/data/.pedalboards/Practice_Backing.pedalboard` alongside the per-song boards. Existing boards, banks, prior backups and boot-last are untouched; choose `Practice Backing` on the board menu yourself.

- Plugins: Neural Amp Modeler 2.0 (`nam`) and stock Audio File v150.22 (`audiofile`). The base `Default` snapshot leaves both file paths empty; each song gets its own snapshot named after the song.
- Wiring: `capture_1` -> `nam/input`; `nam/output` -> `playback_1` and `playback_2`; `audiofile/lv2_audio_out_1` -> `playback_1`; `audiofile/lv2_audio_out_2` -> `playback_2`.
- Audio File: Loop Mode on, Host Sync 0, Volume 100. Each song snapshot sets Enabled 0 (Audio File bypassed).
- Footswitch D click: MIDI learn bound Audio File `Enabled` to MIDI channel 14 (stored 0-based as channel 13), CC 63. A click pauses or resumes the backing. A/B long-press keeps snapshot navigation, and footswitch C click stays free (long-press C is the tuner). This board adds no Loop Mode binding.
- The saved binding lives in `Practice_Backing.ttl` as `midi:binding` inside `<audiofile/enabled>`; `addressings.json` on this MOD-UI version holds only `{ "/bpm": [] }`. Verify both after saving a board.
- A physical click of footswitch D on the Pi-Stomp is the final field check; the helper verifies the saved snapshot, paths, Enabled 0 and MIDI binding.

## Back up and update the Pi-Stomp

### Back up the custom boards without SSH

`pistomp_backup.py` (also in `C:\Users\bmogi\Music\GuitarPipeline\tools\`) reads the device through its open web endpoints: MOD-UI on port 80 and the MOD file manager on port 8081. It needs no SSH password and uses only the Python standard library.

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

- `Songs\Lenny Kravitz - Are You Gonna Go My Way\` with the chosen A2 capture (Tone3000 72212 model 598076, GIBSON GA5 SKYLARK 1964 crunch) and three Skylark A2 alternates, plus A1 fallbacks under `tone\A1\`. Pi-Stomp board `Are You Gonna Go My Way` (bundle `Are_You_Gonna_Go.pedalboard`) is saved with the chosen A2 capture selected; A1 fallbacks stay uploaded under `NAM Models`.
- `Songs\Green Day - When I Come Around\` with the chosen A2 capture (Tone3000 96546 model 807422, Marshall 1959BJA DOOKIE Guitar Tone) and three Green Day A2 alternates, plus A1 fallbacks under `tone\A1\`. Pi-Stomp board `When I Come Around` (bundle `When_I_Come_Arou.pedalboard`) is saved with the chosen A2 capture selected; A1 fallbacks stay uploaded under `NAM Models`.
- All A2 and A1 captures for both songs are uploaded to the Pi-Stomp `NAM Models` folder.
- Pi-Stomp updated from v3.0.3 to pi-Stomp OS 3.3.3 (reflash) and then to OS 3.4.2 through the recovery menu (System Menu > Updates and Recovery on 3.3.3, Recovery tile on 3.4.2, then Updates > Update all), restored from `C:\Users\bmogi\Music\GuitarPipeline\backups\pistomp-v3.0.3\` (9 custom boards, all user files, both DI recordings, four banks). Verified on 2026-12-22 on OS 3.4.2: the 9 custom boards, 4 banks, all 15 top-level NAM Models files and both boards' chosen A2 captures are intact. The device boots on factory board `AmpBud` until a board is chosen; select `Are You Gonna Go My Way` or a bank on the screen.
- StemDeck v0.23.0 is installed with FFmpeg, CUDA torch and the six-stem models (`demucs_model: htdemucs_6s`, `demucs_device: cuda`). Existing done job `b00ad1446e4c` is Are You Gonna Go My Way (460 beats, 125 bar starts with a 5-beat pickup and a partial final bar); its 10 saved auto sections total 114 measures and do not reconcile with the grid, so no PATCH was sent to preserve them until a corrected `sections.txt` table is pasted.
- Generic Pi-Stomp board `Practice Backing` (bundle `/home/pistomp/data/.pedalboards/Practice_Backing.pedalboard`) is saved with NAM 2.0 and stock Audio File v150.22 wired and footswitch D (MIDI channel 14, CC 63) bound to Audio File Enabled. It has snapshots `Default` and `Lenny Kravitz - Are You Gonna Go My Way` (index 1): NAM path `Lenny Kravitz - Are You Gonna Go My Way (Tone3000 72212 598076).nam` with Input/Output levels 0.0, Audio File path `Lenny Kravitz - Are You Gonna Go My Way - backing (no guitar).flac`, Volume 100, Enabled 0 (bypassed), Host Sync 0, Loop Mode 1. All 25 earlier boards, 4 banks and the earlier backups are untouched.
- MOD Desktop 0.14.4 is installed at `C:\Program Files\MOD Desktop` (NAM `lv2:minorVersion 2`, Audio File 160) with the Focusrite USB ASIO device chosen. The `desktop` stage staged song `Lenny Kravitz - Are You Gonna Go My Way` into `C:\Users\bmogi\OneDrive\Documents\MOD Desktop\user-files\NAM Models\` (297,289 bytes, SHA-256 `7ee1e454dba341c886d9a06c7f9ba59599c4315a3b0311d225b157f02f83a354`) and `...\Audio Tracks\` (28,174,987 bytes, SHA-256 `7d7b669a7570ba94a0c08cd92bf76abd12ae3381d9807e046f1b5773dd7d244b`), wrote `...\MOD Desktop\pedalboards\Practice_Backing.pedalboard` (SHA-256 `0c77a9597f89814502b7e4f4bf2e3e1830e8fe0b80b5d2806be1aa22cc6e52be`) and recorded the `desktop` block in the song's `practice.json`. Rerunning changed no staged file and left the Pi-Stomp boards and backups untouched. Live check on MOD Desktop: `Practice Backing` listed unbroken, snapshot loaded with non-empty NAM path echo, Audio File `length` 215.35 s and `num_channels` 2.
- `Songs\Lenny Kravitz - Are You Gonna Go My Way\` holds `practice.json`, the exported no-guitar FLAC in `backing\` (28,174,987 bytes, SHA-256 `7d7b669a7570ba94a0c08cd92bf76abd12ae3381d9807e046f1b5773dd7d244b`), and the deployed snapshot state. The latest fresh Pi-Stomp backup is `C:\Users\bmogi\Music\GuitarPipeline\backups\pistomp-20261223-085737` (26 boards: 10 custom, 16 factory; 4 banks; 355 user files; archive SHA-256 `9a34b486fda2be7bdf01921c1b31820cb7bdd64121720e7db7314b3aca8fd3b7`).
- `Songs\Green Day - When I Come Around\` has tone captures and fallback board only; no backing or `practice.json` yet.

## Limits

- Stems are approximate; Demucs six-stem output can leave bleed or artifacts.
- A capture, IR and EQ get close to the record, not identical. Audition alternates on the Pi-Stomp through the Headrush FRFR if the first one feels off.
- Tone3000 capture names are user-typed and carry no guaranteed provenance.
- Only download and separate audio you have the right to use, and do not share stems or captures.
- Stock Audio File v150.22 repeats or pauses only the whole file. It has no timecode seek, section jump or section loop, and the helper does not bind Loop Mode to footswitch C.
- Audio File Plus is not installed or tested. Direct Google Docs reading, DeFormer stem splitting and new song downloads are out of scope for this workflow; paste the section table into `sections.txt` and use the local split or existing StemDeck job.
- `sections` never guesses boundaries: a measure count that disagrees with StemDeck's bar grid stops before PATCH and asks for a corrected table or grid.
- MOD-UI's snapshot loader skips specially designated ports such as Audio File Enabled, so a song snapshot stores Enabled 0 with Audio File bypassed. Verify on the Pi-Stomp that switching songs leaves the backing off; the captain's footswitch press and recall check remain the field test.
- MOD Desktop 0.14.4 is a parallel practice station, not a replacement for the Pi-Stomp, and its pedalboards stay on the PC. It has no Share button, Banks, Plugin Store or File Manager, and no footswitch on the PC: the copied MIDI binding needs a MIDI input and is untested. Copying a board back to the Pi-Stomp would need its plugin version fields rebuilt. Audio File still plays, pauses and repeats the whole file only (no seek or section jump).
- The helper refuses to stage for MOD Desktop when its installed NAM TTL reports `lv2:minorVersion` below 2 (the old 0.0.12 NAM 1.0). MOD Desktop's user-files and user-pedalboard locations follow the Windows Documents folder, which may be OneDrive-redirected; use the helper's resolved paths or pass `--user-files` / `--pedalboards-dir` when diagnosing a custom setup.
- The helper needs StemDeck 0.23.0 at `http://127.0.0.1:8000`, Pi-Stomp MOD-UI on port 80 and its file manager on port 8081; the `desktop` live check also uses `http://127.0.0.1:18181` when MOD Desktop is running. A saved board and a physical footswitch D press remain the final field checks; the helper verifies the saved snapshot paths, Enabled 0 and MIDI binding.
- MOD-UI's bundle loader drops MIDI addressings on specially designated ports such as Audio File Enabled, so a saved `Practice Backing` reopened in MOD-UI loses the footswitch D binding until `deploy` repeats MIDI learn. `deploy` does that before every save; the 10-second loopback device use is restored afterward. If a deploy is interrupted mid-learn, check the Pi-Stomp MIDI device list.
- MOD-UI's snapshot loader skips specially designated ports such as Audio File Enabled, so a song snapshot stores Enabled 0 with Audio File bypassed. Verify on the Pi-Stomp that switching songs leaves the backing off; the captain's footswitch press and recall check remain the field test.
