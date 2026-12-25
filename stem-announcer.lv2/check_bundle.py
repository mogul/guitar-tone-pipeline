#!/usr/bin/env python3
"""Check the Stem Announcer LV2 bundle declaration against the plugin contract."""
import re
import struct
import sys
import wave
from pathlib import Path

PLUGIN_URI = "urn:mogul:stem-announcer"
EXPECTED_MINOR_VERSION = 1
EXPECTED_MICRO_VERSION = 0
CLIPS = (
    ("state0.wav", "All off"),
    ("state1.wav", "Drums on, bass on, vocals on"),
    ("state2.wav", "Drums on, bass on, vocals off"),
    ("state3.wav", "Drums off, bass on, vocals on"),
    ("state4.wav", "Drums off, bass on, vocals off"),
    ("state5.wav", "Drums on, bass off, vocals on"),
    ("state6.wav", "Drums on, bass off, vocals off"),
    ("state7.wav", "Drums off, bass off, vocals on"),
)
EXPECTED_PORTS = [
    # symbol, index, kind, default, min, max, name
    ("run", 0, "control_input", 0.0, 0.0, 1.0, "Run"),
    ("gate_bass", 1, "control_input", 0.0, 0.0, 1.0, "Gate Bass"),
    ("gate_drums", 2, "control_input", 0.0, 0.0, 1.0, "Gate Drums"),
    ("gate_vocals", 3, "control_input", 0.0, 0.0, 1.0, "Gate Vocals"),
    ("volume", 4, "control_input", 100.0, 0.0, 100.0, "Volume"),
    ("out_l", 5, "audio_output", None, None, None, "Out Left"),
    ("out_r", 6, "audio_output", None, None, None, "Out Right"),
]
MAX_CLIP_SECONDS = 1.9


def number(text, pattern, what):
    match = re.search(pattern, text)
    if not match:
        raise AssertionError("missing %s" % what)
    return float(match.group(1))


def parse_ports(ttl):
    blocks = re.findall(r"\[([^\]]*lv2:index[^\]]*)\]", ttl, re.S)
    ports = []
    for block in blocks:
        index = int(re.search(r"lv2:index\s+(\d+)", block).group(1))
        symbol = re.search(r'lv2:symbol\s+"([^"]+)"', block).group(1)
        name = re.search(r'lv2:name\s+"([^"]+)"', block).group(1)
        types_match = re.search(r"\ba\s+([^;]+);", block)
        if not types_match:
            raise AssertionError("port %s has no rdf:type list" % symbol)
        types = {item.strip() for item in types_match.group(1).split(",")}
        default_match = re.search(r"lv2:default\s+(-?[0-9.]+)", block)
        ports.append(
            {
                "symbol": symbol,
                "index": index,
                "name": name,
                "types": types,
                "default": float(default_match.group(1)) if default_match else None,
                "minimum": number(block, r"lv2:minimum\s+(-?[0-9.]+)", "minimum of %s" % symbol)
                if "lv2:minimum" in block else None,
                "maximum": number(block, r"lv2:maximum\s+(-?[0-9.]+)", "maximum of %s" % symbol)
                if "lv2:maximum" in block else None,
                "block": block,
            }
        )
    ports.sort(key=lambda port: port["index"])
    return ports


def check_clips(directory):
    clips_dir = directory / "clips"
    if not clips_dir.is_dir():
        raise AssertionError("clips directory is missing")
    for filename, phrase in CLIPS:
        path = clips_dir / filename
        if not path.is_file() or path.stat().st_size == 0:
            raise AssertionError("clip %s is missing or empty" % filename)
        with wave.open(str(path), "rb") as wav:
            channels = wav.getnchannels()
            width = wav.getsampwidth()
            rate = wav.getframerate()
            frames = wav.getnframes()
            comp = wav.getcomptype()
            raw = wav.readframes(frames)
        if channels not in (1, 2) or width != 2 or rate != 44100 or comp != "NONE":
            raise AssertionError(
                "clip %s must be 44.1 kHz 16-bit PCM mono or stereo, got %d Hz/%d-bit/%d ch/%s"
                % (filename, rate, width * 8, channels, comp))
        if frames <= 0:
            raise AssertionError("clip %s has no frames" % filename)
        seconds = frames / float(rate)
        if seconds > MAX_CLIP_SECONDS:
            raise AssertionError("clip %s is %.3f s, longer than the %.1f s count-in limit"
                                 % (filename, seconds, MAX_CLIP_SECONDS))
        samples = struct.unpack("<%dh" % (len(raw) // 2), raw)
        if not any(abs(value) > 0 for value in samples):
            raise AssertionError("clip %s is silent" % filename)
        print("  clip %s %6d frames %.3f s  %s" % (filename, frames, seconds, phrase))


def check_bundle(directory):
    directory = Path(directory)
    manifest = (directory / "manifest.ttl").read_text(encoding="utf-8")
    ttl = (directory / "stem-announcer.ttl").read_text(encoding="utf-8")

    if "<%s>" % PLUGIN_URI not in manifest:
        raise AssertionError("manifest does not name %s" % PLUGIN_URI)
    if not re.search(r"a\s+lv2:Plugin\s*;", manifest):
        raise AssertionError("manifest does not declare lv2:Plugin")
    if "lv2:binary <stem-announcer.so>" not in manifest:
        raise AssertionError("manifest does not name stem-announcer.so")
    if "rdfs:seeAlso <stem-announcer.ttl>" not in manifest:
        raise AssertionError("manifest does not point to stem-announcer.ttl")
    if "lv2:optionalFeature lv2:hardRTCapable" not in manifest:
        raise AssertionError("manifest does not declare lv2:hardRTCapable")

    if not re.search(r"<%s>\s*\n\s*a\s+lv2:Plugin,\s*mod:AudioEffectPlugin\s*;" % re.escape(PLUGIN_URI), ttl):
        raise AssertionError("TTL does not declare a mod:AudioEffectPlugin for %s" % PLUGIN_URI)
    minor = number(ttl, r"lv2:minorVersion\s+(\d+)", "lv2:minorVersion")
    micro = number(ttl, r"lv2:microVersion\s+(\d+)", "lv2:microVersion")
    if minor != EXPECTED_MINOR_VERSION or micro != EXPECTED_MICRO_VERSION:
        raise AssertionError("plugin version is %d.%d, expected %d.%d" %
                             (minor, micro, EXPECTED_MINOR_VERSION, EXPECTED_MICRO_VERSION))

    comment = re.search(r'rdfs:comment\s+"""(.*?)"""', ttl, re.S)
    if not comment:
        raise AssertionError("TTL lacks an rdfs:comment describing the clips")
    compact_comment = " ".join(comment.group(1).split())
    for _filename, phrase in CLIPS:
        if phrase not in compact_comment:
            raise AssertionError("TTL comment lacks the phrase %r" % phrase)

    ports = parse_ports(ttl)
    if len(ports) != len(EXPECTED_PORTS):
        raise AssertionError("expected %d ports, found %d" % (len(EXPECTED_PORTS), len(ports)))
    for port, expected in zip(ports, EXPECTED_PORTS):
        symbol, index, kind, default, minimum, maximum, name = expected
        if port["symbol"] != symbol or port["index"] != index:
            raise AssertionError("port %d/%s does not match expected %d/%s" %
                                 (port["index"], port["symbol"], index, symbol))
        if port["name"] != name:
            raise AssertionError("port %s name is %r, expected %r" % (symbol, port["name"], name))
        if kind == "control_input":
            if port["types"] != {"lv2:InputPort", "lv2:ControlPort"}:
                raise AssertionError("input %s must be lv2:InputPort and lv2:ControlPort, got %s" %
                                     (symbol, sorted(port["types"])))
            if port["default"] != default or port["minimum"] != minimum or port["maximum"] != maximum:
                raise AssertionError("port %s ranges are %s/%s/%s, expected %s/%s/%s" %
                                     (symbol, port["minimum"], port["maximum"], port["default"],
                                      minimum, maximum, default))
            for forbidden in ("lv2:CVPort", "mod:CVPort", "lv2:AudioPort"):
                if forbidden in port["block"]:
                    raise AssertionError("input %s must not be %s" % (symbol, forbidden))
        else:
            if port["types"] != {"lv2:AudioPort", "lv2:OutputPort"}:
                raise AssertionError("output %s must be lv2:AudioPort and lv2:OutputPort, got %s" %
                                     (symbol, sorted(port["types"])))
            if port["default"] is not None or "lv2:ControlPort" in port["block"]:
                raise AssertionError("audio output %s must not carry control values" % symbol)

    check_clips(directory)
    print("bundle-declarations: %s version %d.%d in %s" % (PLUGIN_URI, minor, micro, directory))
    for port in ports:
        print("  index %d %-12s %-14s %s..%s default %s" % (
            port["index"], port["symbol"],
            "control" if "lv2:ControlPort" in port["types"] else "audio",
            port["minimum"], port["maximum"], port["default"]))


def main(argv):
    if len(argv) != 2:
        print("usage: check_bundle.py <bundle-dir>", file=sys.stderr)
        return 2
    try:
        check_bundle(argv[1])
    except AssertionError as error:
        print("FAIL: %s" % error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
