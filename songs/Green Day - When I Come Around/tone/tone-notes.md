# Green Day - When I Come Around tone notes

## ToneAdapt rig (free community page, no subscription)

- Source: https://www.toneadapt.com/community/when-i-come-around--green-day--riff--distorted--guitar
- Song: Green Day - When I Come Around (Distorted)
- Guitar: Fender Stratocaster 'Blue' (Fernandes Strat-style, Seymour Duncan JB in bridge, Bill Lawrence L-500XL in neck, DiMarzio Super Distortion in middle, but bridge pickup used for riff)
- Pickups: Seymour Duncan JB (bridge humbucker, likely used for riff)
- Amp: Marshall JCM800 2203 (modded, 'Dookie' mod, studio recording)
- Effects: None
- Knobs: Gain 7, Bass 5.5, Mid 7, Treble 7.5, Presence 5.5, Reverb 0.5

## Chosen capture

- File: `tone/Green Day - When I Come Around (Tone3000 96546 807422).nam`
- Tone3000: tone 96546 "Marshall 1959BJA DOOKIE Guitar Tone", model 807422 "Marshall SLP1959 DOOKIE/CRUNCH MOD ", gear amp-cab, architecture A2
- Page: https://www.tone3000.com/tones/96546
- License: TONE3000 personal use; do not share or bundle this file.

## Alternate capture

- File: `tone/alternates/Green Day - When I Come Around (Tone3000 74055 643872).nam`
- Tone3000: tone 74055 "GREEN DAY INSPIRED TONES", model 643872 "GREEN DAY - HOLIDAY", gear amp-cab, architecture A2
- Page: https://www.tone3000.com/tones/74055
- License: TONE3000 personal use; do not share or bundle this file.

## Alternate capture

- File: `tone/alternates/Green Day - When I Come Around (Tone3000 78832 691704).nam`
- Tone3000: tone 78832 "Marshall 1959BJA", model 691704 "Marshall 1959BJA SUPER BOWL SETTINGS v2", gear amp-cab, architecture A2
- Page: https://www.tone3000.com/tones/78832
- License: TONE3000 personal use; do not share or bundle this file.

## Alternate capture

- File: `tone/alternates/Green Day - When I Come Around (Tone3000 77398 674823).nam`
- Tone3000: tone 77398 "90s Punk  Full Rig Capture", model 674823 "Marshall SV20H 20 Watt Head & 1960 4x12 Full Rig Capture", gear amp-cab, architecture A2
- Page: https://www.tone3000.com/tones/77398
- License: TONE3000 personal use; do not share or bundle this file.

## Loading on the Pi-Stomp v3

1. Copy the chosen .nam file to `/home/pistomp/data/user-files/NAM Models/`.
2. In MOD-UI add Neural Amp Modeler and pick the model in its parameter list.
3. An amp-cab capture already includes a cabinet. The Pi-Stomp feeds a flat-response FRFR speaker, so add no IR loader.
4. Set input and output gain out of the red, then save the pedalboard and add it to a bank.
5. For an amp-only capture, add an IR loader and an IR file after the NAM plugin.

## A1 fallback captures

The Pi-Stomp originally ran NAM plugin 1.0.1, which rejected Tone3000 A2 captures and loaded A1 captures only. These A1 captures were added as a working fallback and all of them are uploaded to the Pi-Stomp NAM Models folder.

- `tone/A1/Green Day - When I Come Around (Tone3000 44209 233028).nam` - tone 44209 "Marshall JCM800 2203 Modified", model 233028 "[AMP] JCM800-2203-MODIFIED-HI The Goods - BLEND #1", amp-cab, A1
- `tone/A1/Green Day - When I Come Around (Tone3000 44209 233039).nam` - tone 44209 "Marshall JCM800 2203 Modified", model 233039 "[AMP] JCM800-2203-MODIFIED-HI Bad Boys - BLEND #1", amp-cab, A1
- `tone/A1/Green Day - When I Come Around (Tone3000 55954 321666).nam` - tone 55954 "Punk Tone - Jcm800_V30_Dyn906-P50/70", model 321666, amp-cab, A1 (JCM800 2203 with V30 cab)
- `tone/A1/Green Day - When I Come Around (Tone3000 76884 683631).nam` - tone 76884 "Marshall 1959BJA", model 683631 "Marshall 1959BJA SUPER BOWL SETTINGS" (Billie Joe's Super Bowl settings), amp only, A1; add a cabinet IR after NAM

## A2 captures on the Pi-Stomp (OS 3.4.2)

The Pi-Stomp runs pi-Stomp OS 3.4.2, updated from the flashed OS 3.3.3 image through the recovery menu (Updates > Update all), with Neural Amp Modeler plugin 2.0, which loads A2 captures. The board "When I Come Around" is saved with the chosen A2 capture `Green Day - When I Come Around (Tone3000 96546 807422).nam` selected (file header version 0.7.0). Verified on 2026-12-22 after the update: the board bundle matches the pre-update backup and still carries this A2 capture, and all 15 top-level NAM Models files, including the A1 fallbacks and the other Green Day A2 captures, match the backup. The A1 captures above stay uploaded in the Pi-Stomp NAM Models folder as fallbacks; pick one in the Neural Amp Modeler model list if an A2 capture causes XRUNs (or lower the plugin's Quality control). If the board is rebuilt, pick `Green Day - When I Come Around (Tone3000 96546 807422).nam` again and save the board. The update path and checks are in `RUNBOOK.md` under Update from the v3.0.3 legacy image.
