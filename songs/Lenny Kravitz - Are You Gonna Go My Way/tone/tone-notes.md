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

- File: `tone/Lenny Kravitz - Are You Gonna Go My Way (Tone3000 72212 598076).nam`
- Tone3000: tone 72212 "GIBSON GA5 SKYLARK 1964", model 598076 "GIBS GA5 SKYLARK CRUNCH", gear amp-cab, architecture A2
- Page: https://www.tone3000.com/tones/72212
- License: TONE3000 personal use; do not share or bundle this file.

## Alternate capture

- File: `tone/alternates/Lenny Kravitz - Are You Gonna Go My Way (Tone3000 64049 515504).nam`
- Tone3000: tone 64049 "skylark — Full Rig", model 515504 "Skylark Coles Center", gear amp-cab, architecture A2
- Page: https://www.tone3000.com/tones/64049
- License: TONE3000 personal use; do not share or bundle this file.

## Alternate capture

- File: `tone/alternates/Lenny Kravitz - Are You Gonna Go My Way (Tone3000 64049 515503).nam`
- Tone3000: tone 64049 "skylark — Full Rig", model 515503 "Skylark Coles Off Axis fix", gear amp-cab, architecture A2
- Page: https://www.tone3000.com/tones/64049
- License: TONE3000 personal use; do not share or bundle this file.

## Alternate capture

- File: `tone/alternates/Lenny Kravitz - Are You Gonna Go My Way (Tone3000 72212 598070).nam`
- Tone3000: tone 72212 "GIBSON GA5 SKYLARK 1964", model 598070 "GIBS GA5 SKYLARK + OD3", gear amp-cab, architecture A2
- Page: https://www.tone3000.com/tones/72212
- License: TONE3000 personal use; do not share or bundle this file.

## Loading on the Pi-Stomp v3

1. Copy the chosen .nam file to `/home/pistomp/data/user-files/NAM Models/`.
2. In MOD-UI add Neural Amp Modeler and pick the model in its parameter list.
3. An amp-cab capture already includes a cabinet. The Pi-Stomp feeds a flat-response FRFR speaker, so add no IR loader.
4. Set input and output gain out of the red, then save the pedalboard and add it to a bank.
5. For an amp-only capture, add an IR loader and an IR file after the NAM plugin.

## A1 fallback captures

The Pi-Stomp originally ran NAM plugin 1.0.1, which rejected Tone3000 A2 captures and loaded A1 captures only. These A1 captures were added as a working fallback and all of them are uploaded to the Pi-Stomp NAM Models folder.

- `tone/A1/Lenny Kravitz - Are You Gonna Go My Way (Tone3000 64049 110867).nam` - tone 64049 "skylark - Full Rig", model 110867 "Skylark Coles Off Axis fix", amp-cab, A1
- `tone/A1/Lenny Kravitz - Are You Gonna Go My Way (Tone3000 64049 110874).nam` - tone 64049 "skylark - Full Rig", model 110874 "Skylark Coles Center", amp-cab, A1
- `tone/A1/Lenny Kravitz - Are You Gonna Go My Way (Tone3000 64049 117260).nam` - tone 64049 "skylark - Full Rig", model 117260 "skylark_audix", amp-cab, A1

## A2 captures on the Pi-Stomp (OS 3.4.2)

The Pi-Stomp runs pi-Stomp OS 3.4.2, updated from the flashed OS 3.3.3 image through the recovery menu (Updates > Update all), with Neural Amp Modeler plugin 2.0, which loads A2 captures. The board "Are You Gonna Go My Way" is saved with the chosen A2 capture `Lenny Kravitz - Are You Gonna Go My Way (Tone3000 72212 598076).nam` selected (file header version 0.7.0). Verified on 2026-12-22 after the update: the board bundle matches the pre-update backup and still carries this A2 capture, and all 15 top-level NAM Models files, including the A1 fallbacks and the other Lenny Kravitz A2 captures, match the backup. The A1 captures above stay uploaded in the Pi-Stomp NAM Models folder as fallbacks; pick one in the Neural Amp Modeler model list if an A2 capture causes XRUNs (or lower the plugin's Quality control). If the board is rebuilt, pick `Lenny Kravitz - Are You Gonna Go My Way (Tone3000 72212 598076).nam` again and save the board. The update path and checks are in `RUNBOOK.md` under Update from the v3.0.3 legacy image.
