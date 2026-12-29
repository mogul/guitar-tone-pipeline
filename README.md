# From Google Sheet to live tones

**Guitar tone pipeline.** Edit one Google Sheet and get your song's live guitar tone for performing with a band, optional backing for solo, busking and practice, and band mixes for playing with others — on a pedal (Pi-Stomp) and mirrored on your computer (MOD Desktop).

You do not need a paid account or a subscription. The Google Sheet is the control plane: it holds your song list and each song's section map, and a single sync step turns it into everything you need to play.

## How it works at a glance

```mermaid
flowchart LR
    Sheet["Google Sheet<br/>song list and section map"]
    Sync["Sync<br/>builds and updates everything"]
    Ready["Your pedal or computer"]
    Tone["Live guitar tone"]
    Stage["Stage Backing<br/>live band performance with optional backing<br/>for solo, busking and practice"]
    Band["Band Backing<br/>playing with others: band mixes and count-in click"]

    Sheet --> Sync --> Ready
    Ready --> Tone
    Ready --> Stage
    Ready --> Band
```

1. **Edit the Google Sheet.** Add a song, its source link, and a section map (section names and bar counts).
2. **Run sync.** It reads the Sheet, imports anything new, updates anything changed, and puts the result on your pedal and computer.
3. **Play.** Use **Stage Backing** to perform live with a band, with the backing track optional for solo, busking or practice. Use **Band Backing** to play with others, with separate band mixes and a count-in click.

## What you get

- **A live guitar tone.** Each song gets a guitar tone capture from the free Tone3000 library, selected by the pipeline to match the recording's rig.
- **An optional backing track.** The song with the guitar part removed, ready to turn on for solo, busking or practice, or leave off while playing live with a band.
- **Section maps.** Intro, verse, chorus and so on, matched to the song's real bar timing, so you can jump to a section or loop a section on the pedal.
- **A band board for playing with others.** Drums, bass and vocals kept separate, with a one-bar count-in click before the band comes in. You can switch between band mixes on the pedal to fill in for a missing bandmate.
- **The same boards on your computer.** MOD Desktop mirrors the pedal's boards for playing without a pedal attached.

## The pieces, in plain words

| Piece | What it does for you |
| --- | --- |
| **Google Sheet** | The control plane: a shared spreadsheet holding your song list and each song's section map. It is the only place you edit songs. |
| **Sync** | The helper action that reads the Sheet and makes your pedal and computer match it. |
| **StemDeck** | A desktop app that separates a song into six parts (vocals, drums, bass, guitar, piano, other) and keeps the song's beat and bar grid. |
| **ToneAdapt** | A free community page showing the guitar, amp and pedal rig used on the recording. The helper uses it to research captures. |
| **Tone3000** | A free library of guitar tone captures that the helper selects from. No account is needed; captures are for personal use only. |
| **Pi-Stomp** | The physical pedal board (with footswitches and a small screen) that plays your guitar tone, backing track and band audio. |
| **MOD Desktop** | A desktop app that gives your computer the same boards, without a pedal. |
| **Board** | A saved setup on the pedal or computer. `Stage Backing` holds your song tones and optional backing tracks: use it for performing live with a band, or turn on the backing for solo, busking or practice. `Band Backing` holds the band mixes and count-ins for playing with others. |
| **Snapshot** | A saved preset within a board: one per song on `Stage Backing`, and the whole song plus each section on `Band Backing`. |

## What lives in the Google Sheet

Think of the Sheet as your songbook. It has two kinds of tabs.

### The Cover tab

One row per song:

| Artist | Song | Source link | Song map tab |
| --- | --- | --- | --- |
| Green Day | When I Come Around | `https://www.youtube.com/watch?v=...` | `WICA` |
| Lenny Kravitz | Are You Gonna Go My Way | `https://www.youtube.com/watch?v=...` | `AYGGMW` |

- **Artist** and **Song** make the song's name everywhere (`Artist - Song`).
- **Source link** is where sync gets the audio for a new song. For example, paste a YouTube link.
- **Song map tab** is the exact name of that song's tab in the same Sheet.
- Optional columns — `Documented bpm`, `Method app link`, `StemDeck job` and `Notes` — are kept for reference and band coordination.

### Each song's map tab

One row per section, in song order:

| Section | Bars |
| --- | --- |
| Intro | 8 |
| Verse | 16 |
| Chorus | 8 |
| Outro | 4 |

- **Section** is the name. Keep names unique; a `Total` row is ignored.
- **Bars** is the number of bars (measures) in that section.
- Extra columns to the right, such as Lead, Rhythm, Bass, Vocals or Notes, are for the band; the pipeline ignores them.

Sync checks each map against the song's bar grid. If the bar counts do not line up, it stops and tells you rather than guessing.

## Everyday use

1. **Put the song in the Sheet.** Add a Cover row and a map tab for the song. The pipeline handles guitar tone capture selection; manual overrides are in the [Runbook](RUNBOOK.md).
2. **Run sync.** It reads the Sheet and does only the missing work: imports new songs, updates changed section maps, exports backing and band audio when needed, and deploys anything missing or stale to the pedal before mirroring it to the computer. Running it again with no changes is safe and reports everything up to date. The single command is `python guitar_pipeline.py sync` (it takes no song arguments); one-time setup is in the [Runbook](RUNBOOK.md).
3. **Play on the pedal.**
   - **Live with a band:** choose the `Stage Backing` board and your song's snapshot (shown as initials, like `WICA` for *When I Come Around*). The backing starts off, so you can play live with your band without it. Tap footswitch **D** to start or pause it for solo, busking or practice. Long-press **A** or **B** to move between song snapshots; long-press **C** opens the tuner.
   - **Playing with others:** choose the `Band Backing` board and the whole-song or section snapshot you want. Tap footswitch **B** to cycle through the band mixes; hold **B** to move to the next snapshot. A one-bar count-in plays before the band comes in.
4. **Or play on the computer.** Open MOD Desktop, choose `Stage Backing` or `Band Backing`, and pick the song snapshot. Use the on-screen controls shown in the board's yellow Notes panel to start the backing and turn parts on or off. See "Good to know" for how the computer is simpler than the pedal.

## The deeper view: how the whole pipeline works

```mermaid
flowchart TB
    subgraph Control["1. Google Sheet: the control plane"]
        Cover["Cover tab<br/>songs, source links, map tab names"]
        MapTab["Song map tab<br/>section names and bar counts"]
    end

    Sync["2. Sync<br/>reads what changed"]

    Cover --> Sync
    MapTab --> Sync

    subgraph Prep["3. Prepared for each song"]
        Audio["Song audio<br/>from the Cover Source link"]
        Split["StemDeck<br/>separates into 6 parts"]
        Sections["Section timings<br/>Sheet sections matched to the bar grid"]
        Backing["Backing track<br/>song without guitar"]
        RehAudio["Band audio<br/>drums, bass, vocals and count-in click"]
        Tone["Guitar tone capture<br/>selected by the pipeline"]
        Audio --> Split
        Split --> Backing
        Split --> Sections
        MapTab -.->|"section rows"| Sections
        Split --> RehAudio
        Sections --> RehAudio
    end

    Sync -->|"new song"| Audio

    Deploy["4. Deploy and mirror<br/>pedal first, then computer"]
    Backing --> Deploy
    Sections --> Deploy
    RehAudio --> Deploy
    Tone --> Deploy
    Sync --> Deploy

    PiPractice["Pedal: Stage Backing<br/>tone and optional backing"]
    PcPractice["Computer: Stage Backing<br/>mirrored"]
    PiReh["Pedal: Band Backing<br/>whole song and section mixes"]
    PcReh["Computer: Band Backing<br/>mirrored"]

    Deploy --> PiPractice --> StageUse["Live band performance<br/>optional backing for solo, busking and practice"]
    Deploy --> PcPractice --> StageUse
    Deploy --> PiReh --> Group["Playing with others<br/>fill in for missing bandmates"]
    Deploy --> PcReh --> Group
```

In plain words:

- **The Sheet stays in charge.** Sync reads the Cover tab and each song's map tab; nothing else decides which songs exist or how they are arranged.
- **Every song runs through the same build.** Its audio comes from the Source link, StemDeck separates it into six parts and records the bar grid, and the Sheet's Section and Bars rows are matched to that grid for exact section timings. The no-guitar backing track and the band audio (drums, bass, vocals plus a count-in click for the whole song and each section) are exported from those parts.
- **The tone is selected once per song.** The pipeline researches the recording rig and selects a matching tone capture for the song folder. Deploy puts that tone together with the optional backing and band audio on the pedal's two boards, then mirrors them to MOD Desktop.
- **Only what is missing or stale gets rebuilt.** A second sync with no Sheet changes reports the songs up to date.

## Good to know

- **Free, but personal.** ToneAdapt and Tone3000 need no paid account. Tone3000 captures are licensed for personal use — do not share or redistribute captures, stems, backing tracks or browser cookie files. Only use audio you have the right to use.
- **The pedal is the full experience.** MOD Desktop mirrors the same boards, songs and audio on the computer, but its built-in player lacks the pedal's section looping and automatic band-mix switching. On the computer, turn players on and off yourself; section snapshots change the count-in click while the shared drum, bass and vocal tracks start from the beginning. Use the pedal for full section loops and one-tap band mixes.
- **The pedal screen uses initials.** To fit the small screen, songs are labelled with the uppercase initials of their title: `WICA` for *When I Come Around*, `AYGGMW` for *Are You Gonna Go My Way*.
- **Sync adds and updates; it does not delete.** Removing a row from the Sheet does not remove the song from your pedal or computer.
- **Stems and tones are close, not identical.** Separated parts and tone captures approximate the recording; the pipeline selects the closest available match, and manual overrides are in the [Runbook](RUNBOOK.md).

## Setup, commands and troubleshooting

Everything technical lives in **[RUNBOOK.md](RUNBOOK.md)**, written for the Windows computer where this pipeline was first set up:

- one-time installation and setup (StemDeck, Pi-Stomp, MOD Desktop, the helper and the Google Sheet connection)
- exact commands and flags for every stage
- Google Sheet setup under "Shared Google Sheet section corpus"
- backing up, restoring and updating the Pi-Stomp
- limits and known constraints
