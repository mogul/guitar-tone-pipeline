#!/usr/bin/env python3
"""Check the Stem Cycler LV2 bundle declaration against the plugin contract."""
import re
import sys
from pathlib import Path

PLUGIN_URI = "urn:mogul:stem-cycler"
EXPECTED_PORTS = [
    # symbol, index, kind, default, min, max
    ("next", 0, "input", 0.5, 0.0, 1.0),
    ("tag", 1, "input", 0.0, 0.0, 127.0),
    ("run", 2, "output", 0.0, 0.0, 10.0),
    ("seek", 3, "output", 10.0, 0.0, 10.0),
    ("gate_bass", 4, "output", 10.0, 0.0, 10.0),
    ("gate_drums", 5, "output", 10.0, 0.0, 10.0),
    ("gate_vocals", 6, "output", 10.0, 0.0, 10.0),
]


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
        types_match = re.search(r"\ba\s+([^;]+);", block)
        if not types_match:
            raise AssertionError("port %s has no rdf:type list" % symbol)
        types = {item.strip() for item in types_match.group(1).split(",")}
        ports.append(
            {
                "symbol": symbol,
                "index": index,
                "types": types,
                "default": number(block, r"lv2:default\s+(-?[0-9.]+)", "default of %s" % symbol),
                "minimum": number(block, r"lv2:minimum\s+(-?[0-9.]+)", "minimum of %s" % symbol),
                "maximum": number(block, r"lv2:maximum\s+(-?[0-9.]+)", "maximum of %s" % symbol),
                "block": block,
            }
        )
    ports.sort(key=lambda port: port["index"])
    return ports


def check_bundle(directory):
    directory = Path(directory)
    manifest = (directory / "manifest.ttl").read_text(encoding="utf-8")
    ttl = (directory / "stem-cycler.ttl").read_text(encoding="utf-8")

    if "<%s>" % PLUGIN_URI not in manifest:
        raise AssertionError("manifest does not name %s" % PLUGIN_URI)
    if not re.search(r"a\s+lv2:Plugin\s*;", manifest):
        raise AssertionError("manifest does not declare lv2:Plugin")
    if "lv2:binary <stem-cycler.so>" not in manifest:
        raise AssertionError("manifest does not name stem-cycler.so")
    if "rdfs:seeAlso <stem-cycler.ttl>" not in manifest:
        raise AssertionError("manifest does not point to stem-cycler.ttl")
    if "lv2:optionalFeature lv2:hardRTCapable" not in manifest:
        raise AssertionError("manifest does not declare lv2:hardRTCapable")

    if not re.search(r"<%s>\s*\n\s*a\s+lv2:Plugin,\s*mod:ControlVoltagePlugin\s*;" % re.escape(PLUGIN_URI), ttl):
        raise AssertionError("TTL does not declare a mod:ControlVoltagePlugin for %s" % PLUGIN_URI)
    if "lv2:AudioPort" in ttl or "AudioPort" in manifest:
        raise AssertionError("bundle must have no audio ports")

    ports = parse_ports(ttl)
    if len(ports) != len(EXPECTED_PORTS):
        raise AssertionError("expected %d ports, found %d" % (len(EXPECTED_PORTS), len(ports)))

    for port, expected in zip(ports, EXPECTED_PORTS):
        symbol, index, kind, default, minimum, maximum = expected
        if port["symbol"] != symbol or port["index"] != index:
            raise AssertionError("port %d/%s does not match expected %d/%s" %
                                 (port["index"], port["symbol"], index, symbol))
        if kind == "input":
            if port["types"] != {"lv2:InputPort", "lv2:ControlPort"}:
                raise AssertionError("input %s must be lv2:InputPort and lv2:ControlPort, got %s" %
                                     (symbol, sorted(port["types"])))
            if "lv2:CVPort" in port["block"] or "mod:CVPort" in port["block"]:
                raise AssertionError("input %s must not be a CV port" % symbol)
        else:
            if port["types"] != {"lv2:OutputPort", "lv2:CVPort", "mod:CVPort"}:
                raise AssertionError("output %s must be lv2:OutputPort, lv2:CVPort and mod:CVPort, got %s" %
                                     (symbol, sorted(port["types"])))
            if "lv2:ControlPort" in port["block"]:
                raise AssertionError("output %s must not be lv2:ControlPort" % symbol)
            if minimum != 0.0 or maximum != 10.0:
                raise AssertionError("output %s range must be 0 to 10 V, got %s to %s" %
                                     (symbol, port["minimum"], port["maximum"]))
        if port["default"] != default or port["minimum"] != minimum or port["maximum"] != maximum:
            raise AssertionError("port %s ranges are %s/%s/%s, expected %s/%s/%s" %
                                 (symbol, port["minimum"], port["maximum"], port["default"],
                                  minimum, maximum, default))

    tag_block = ports[1]["block"]
    if "lv2:portProperty lv2:integer" not in tag_block:
        raise AssertionError("tag port must declare lv2:integer")
    print("bundle-declarations: %s in %s" % (PLUGIN_URI, directory))
    for port in ports:
        print("  index %d %-12s %-10s %s..%s default %s" % (
            port["index"], port["symbol"],
            "control" if "lv2:ControlPort" in port["types"] else "CV",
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
