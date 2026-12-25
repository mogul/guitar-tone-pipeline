#!/usr/bin/env python3
"""Pre-render the eight Stem Announcer voice clips on Windows.

The Pi-Stomp never synthesizes speech: this build-time helper uses Windows
SpeechSynthesizer once on the PC to render the eight fixed phrases, trims
silence, resamples to 44.1 kHz/16-bit mono with short fades, and writes
clips/state0.wav through clips/state7.wav for the LV2 bundle.
"""

import argparse
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import wave

RATE = 44100
SPEECH_RATE = 8
VOICE_PREFIX = "Microsoft Zira"
SILENCE_THRESHOLD = 300
PRE_ROLL_SECONDS = 0.020
POST_ROLL_SECONDS = 0.040
FADE_SECONDS = 0.005
TARGET_PEAK = 0.90
PHRASES = (
    "All off",
    "Drums on, bass on, vocals on",
    "Drums on, bass on, vocals off",
    "Drums off, bass on, vocals on",
    "Drums off, bass on, vocals off",
    "Drums on, bass off, vocals on",
    "Drums on, bass off, vocals off",
    "Drums off, bass off, vocals on",
)


def _powershell():
    for name in ("powershell.exe", "powershell", "pwsh"):
        path = shutil.which(name)
        if path:
            return path
    raise SystemExit("generate_clips.py: PowerShell is required for Windows speech synthesis")


def _synthesize(powershell, phrase, destination):
    script = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$v = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Name -like '%s*' } | Select-Object -First 1; "
        "if ($v) { $s.SelectVoice($v.VoiceInfo.Name) }; "
        "$s.Rate = %d; "
        "$s.SetOutputToWaveFile('%s'); $s.Speak('%s'); $s.Dispose()"
        % (VOICE_PREFIX, SPEECH_RATE, destination.replace("'", "''"), phrase.replace("'", "''"))
    )
    subprocess.run([powershell, "-NoProfile", "-Command", script], check=True)


def _read_pcm16_mono(path):
    with wave.open(path, "rb") as wav:
        if wav.getsampwidth() != 2 or wav.getnchannels() != 1:
            raise SystemExit("generate_clips.py: unexpected SAPI WAV format in %s" % path)
        rate = wav.getframerate()
        count = wav.getnframes()
        raw = wav.readframes(count)
    return rate, list(struct.unpack("<%dh" % count, raw))


def _trim(samples, rate):
    loud = [index for index, value in enumerate(samples) if abs(value) > SILENCE_THRESHOLD]
    if not loud:
        raise SystemExit("generate_clips.py: synthesized phrase contains no audio")
    first = max(0, loud[0] - int(PRE_ROLL_SECONDS * rate))
    last = min(len(samples), loud[-1] + int(POST_ROLL_SECONDS * rate))
    trimmed = samples[first:last]
    while trimmed and trimmed[0] == 0:
        trimmed.pop(0)
    while trimmed and trimmed[-1] == 0:
        trimmed.pop()
    return trimmed


def _resample(samples, source_rate, target_rate):
    if source_rate == target_rate:
        return list(samples)
    ratio = source_rate / float(target_rate)
    length = int(round(len(samples) * target_rate / float(source_rate)))
    result = []
    for index in range(length):
        position = index * ratio
        left = int(math.floor(position))
        fraction = position - left
        a = samples[left] if left < len(samples) else 0
        b = samples[left + 1] if left + 1 < len(samples) else a
        result.append(a + (b - a) * fraction)
    return result


def _fade(samples, rate):
    count = min(int(FADE_SECONDS * rate), len(samples) // 2)
    for index in range(count):
        gain = (index + 0.5) / count
        samples[index] *= gain
        samples[-1 - index] *= gain
    return samples


def _normalize(samples):
    peak = max(abs(value) for value in samples)
    if peak <= 0:
        raise SystemExit("generate_clips.py: synthesized phrase is silent")
    scale = (TARGET_PEAK * 32767.0) / peak
    return [max(-32768, min(32767, int(round(value * scale)))) for value in samples]


def _write_wav(path, samples, rate):
    with wave.open(path, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(struct.pack("<%dh" % len(samples), *samples))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Render the eight Stem Announcer clips")
    parser.add_argument("--output-dir", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "clips"))
    args = parser.parse_args(argv)
    powershell = _powershell()
    os.makedirs(args.output_dir, exist_ok=True)
    temp = tempfile.mkdtemp(prefix="stem-announcer-clips-")
    try:
        for state, phrase in enumerate(PHRASES):
            raw_path = os.path.join(temp, "state%d.wav" % state)
            _synthesize(powershell, phrase, raw_path)
            source_rate, samples = _read_pcm16_mono(raw_path)
            samples = _trim(samples, source_rate)
            samples = _resample(samples, source_rate, RATE)
            samples = _fade(samples, RATE)
            samples = _normalize(samples)
            destination = os.path.join(args.output_dir, "state%d.wav" % state)
            _write_wav(destination, samples, RATE)
            print("state %d  %.3f s  %6d bytes  %s" % (
                state, len(samples) / float(RATE), os.path.getsize(destination), phrase))
    finally:
        shutil.rmtree(temp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
