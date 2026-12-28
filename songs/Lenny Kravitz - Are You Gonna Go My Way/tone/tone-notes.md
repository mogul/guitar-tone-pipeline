# Lenny Kravitz - Are You Gonna Go My Way tone notes

## ToneAdapt rig (free community page, no subscription)

- Source: https://www.toneadapt.com/community/are-you-gonna-go-my-way--lenny-kravitz--riff--distorted--guitar
- Song: Lenny Kravitz - Are You Gonna Go My Way (Distorted)
- Guitar: 1953 Gibson Les Paul Goldtop conversion
- Pickups: Original PAF-style humbuckers
- Amp: Gibson Skylark combo amp
- Effects: None
- Knobs: Gain 6.5, Bass 6, Mid 7, Treble 7, Presence 6, Reverb 2

## Chosen capture

- File: `tone/Lenny Kravitz - Are You Gonna Go My Way (Tone3000 64049 515504).nam`
- Tone3000: tone 64049 "skylark — Full Rig", model 515504 "Skylark Coles Center", gear amp-cab, architecture A2
- Page: https://www.tone3000.com/tones/64049
- License: TONE3000 personal use; do not share or bundle this file.
- NAM check: Skylark Coles Center; architecture SlimmableContainer; gear amp_cab (cabinet included, no IR); tone tube; gain heuristic 0.753 (compressed); loudness -14.69 dB

## Alternate capture

- File: `tone/alternates/Lenny Kravitz - Are You Gonna Go My Way (Tone3000 72212 598076).nam`
- Tone3000: tone 72212 "GIBSON GA5 SKYLARK 1964", model 598076 "GIBS GA5 SKYLARK CRUNCH", gear amp-cab, architecture A2
- Page: https://www.tone3000.com/tones/72212
- License: TONE3000 personal use; do not share or bundle this file.
- NAM check: GIBS GA5 SKYLARK CRUNCH; architecture SlimmableContainer; gear amp_cab (cabinet included, no IR); tone gisbon ga5; gain heuristic 0.056 (near-linear); loudness -19.87 dB

## Alternate capture

- File: `tone/alternates/Lenny Kravitz - Are You Gonna Go My Way (Tone3000 64049 515503).nam`
- Tone3000: tone 64049 "skylark — Full Rig", model 515503 "Skylark Coles Off Axis fix", gear amp-cab, architecture A2
- Page: https://www.tone3000.com/tones/64049
- License: TONE3000 personal use; do not share or bundle this file.
- NAM check: Skylark Coles Off Axis fix; architecture SlimmableContainer; gear amp_cab (cabinet included, no IR); tone tube; gain heuristic 0.748 (compressed); loudness -14.38 dB

## Alternate capture

- File: `tone/alternates/Lenny Kravitz - Are You Gonna Go My Way (Tone3000 72212 598070).nam`
- Tone3000: tone 72212 "GIBSON GA5 SKYLARK 1964", model 598070 "GIBS GA5 SKYLARK + OD3", gear amp-cab, architecture A2
- Page: https://www.tone3000.com/tones/72212
- License: TONE3000 personal use; do not share or bundle this file.
- NAM check: GIBS GA5 SKYLARK + OD3; architecture SlimmableContainer; gear amp_cab (cabinet included, no IR); tone gisbon ga5; gain heuristic 0.401 (compressed); loudness -15.11 dB

## Loading on the Pi-Stomp v3

1. Copy the chosen .nam file to `/home/pistomp/data/user-files/NAM Models/`.
2. In MOD-UI add Neural Amp Modeler and pick the model in its parameter list.
   Pi-Stomp software before v3.1.0 (NAM plugin 1.0.1) loads A1 captures only and drops A2 captures; pi-Stomp v3.1.0+ has NAM plugin 2.0 with A2 support. If the model clears itself, pick an A1 capture or update the Pi-Stomp software.
3. An amp-cab capture already includes a cabinet. The Pi-Stomp feeds a flat-response FRFR speaker, so add no IR loader.
4. Set input and output gain out of the red, then save the pedalboard and add it to a bank.
5. For an amp-only capture, add an IR loader and an IR file after the NAM plugin.

## A1 fallback captures

The Pi-Stomp originally ran NAM plugin 1.0.1, which rejected Tone3000 A2 captures and loaded A1 captures only. These A1 captures were added as a working fallback and all of them are uploaded to the Pi-Stomp NAM Models folder.

- `tone/A1/Lenny Kravitz - Are You Gonna Go My Way (Tone3000 64049 110867).nam` - tone 64049 "skylark - Full Rig", model 110867 "Skylark Coles Off Axis fix", amp-cab, A1
- `tone/A1/Lenny Kravitz - Are You Gonna Go My Way (Tone3000 64049 110874).nam` - tone 64049 "skylark - Full Rig", model 110874 "Skylark Coles Center", amp-cab, A1
- `tone/A1/Lenny Kravitz - Are You Gonna Go My Way (Tone3000 64049 117260).nam` - tone 64049 "skylark - Full Rig", model 117260 "skylark_audix", amp-cab, A1

## A2 captures on the Pi-Stomp (OS 3.4.2)

The Pi-Stomp runs pi-Stomp OS 3.4.2, updated from the flashed OS 3.3.3 image through the recovery menu (Updates > Update all), with Neural Amp Modeler plugin 2.0, which loads A2 captures. The board "Are You Gonna Go My Way" is saved with the chosen A2 capture `Lenny Kravitz - Are You Gonna Go My Way (Tone3000 64049 515504).nam` (file header version 0.7.0). Verified on 2026-12-22 after the update, the board then carried the then-chosen `Lenny Kravitz - Are You Gonna Go My Way (Tone3000 72212 598076).nam` and its bundle matched the pre-update backup, with all 15 top-level NAM Models files matching the backup.

On 2026-12-28 the previous chosen capture `Lenny Kravitz - Are You Gonna Go My Way (Tone3000 72212 598076).nam` ("GIBS GA5 SKYLARK CRUNCH") was found to sound nearly clean with no sustain: its NAM metadata has a gain heuristic of 0.056415 and loudness -19.87 dB, and offline NAM inference at -18 dBFS RMS sine measured 6.6% THD, and on a decaying guitar-like signal the output fell 8.5 dB instead of holding sustain. The chosen capture `Lenny Kravitz - Are You Gonna Go My Way (Tone3000 64049 515504).nam` ("Skylark Coles Center") is the driven Skylark full-rig capture: gain heuristic 0.752512, loudness -14.69 dB (close to the Green Day WICA capture's -14.50 dB), 88.9% THD at -18 dBFS RMS and a decaying output that held within 0.3 dB. Both are amp-cab captures, so the chain needs no IR loader. The old capture stays in `tone/alternates/` and the A1 captures stay uploaded in the Pi-Stomp NAM Models folder as fallbacks; pick one in the Neural Amp Modeler model list if an A2 capture causes XRUNs (or lower the plugin's Quality control). If the board is rebuilt, pick `Lenny Kravitz - Are You Gonna Go My Way (Tone3000 64049 515504).nam` again and save the board. The update path and checks are in `RUNBOOK.md` under Update from the v3.0.3 legacy image.
