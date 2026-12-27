#!/usr/bin/env python3
"""Check the Stem Cycler LV2 bundle declaration against the plugin contract."""
import re
import sys
from pathlib import Path

PLUGIN_URI = "urn:mogul:stem-cycler"
EXPECTED_MINOR_VERSION = 1
EXPECTED_MICRO_VERSION = 4
EXPECTED_PORTS = [
    # symbol, index, kind, default, min, max, name, properties
    ("next", 0, "input", 0.5, 0.0, 1.0, "Next", set()),
    ("tag", 1, "input", 0.0, 0.0, 127.0, "Tag", {"lv2:integer"}),
    ("run", 2, "output", 0.0, 0.0, 10.0, "Run", set()),
    ("seek", 3, "output", 10.0, 0.0, 10.0, "Seek", set()),
    ("gate_bass", 4, "output", 10.0, 0.0, 10.0, "Gate Bass", set()),
    ("gate_drums", 5, "output", 10.0, 0.0, 10.0, "Gate Drums", set()),
    ("gate_vocals", 6, "output", 10.0, 0.0, 10.0, "Gate Vocals", set()),
    ("flip_bass", 7, "input", 0.5, 0.0, 1.0, "Flip Bass", {"pprops:trigger", "lv2:toggled"}),
    ("flip_drums", 8, "input", 0.5, 0.0, 1.0, "Flip Drums", {"pprops:trigger", "lv2:toggled"}),
    ("flip_vocals", 9, "input", 0.5, 0.0, 1.0, "Flip Vocals", {"pprops:trigger", "lv2:toggled"}),
    ("state", 10, "control_output", 0.0, 0.0, 7.0, "State", {"lv2:integer"}),
    ("pre_roll", 11, "input", 0.0, 0.0, 10.0, "Pre-roll", set()),
    ("stem_run", 12, "output", 0.0, 0.0, 10.0, "Stem Run", set()),
    ("stem_seek", 13, "output", 10.0, 0.0, 10.0, "Stem Seek", set()),
    ("snapshot", 14, "input", 0.0, 0.0, 127.0, "Snapshot", {"lv2:integer"}),
    ("click_loop", 15, "input", 0.0, 0.0, 100.0, "Click Loop", set()),
    ("click_loop_cv", 16, "output", 0.0, 0.0, 10.0, "Click Loop", set()),
]
EXPECTED_MODGUI_FILES = {
    "modgui:resourcesDirectory": "<modgui>",
    "modgui:iconTemplate": "<modgui/icon.html>",
    "modgui:settingsTemplate": "<modgui/settings.html>",
    "modgui:javascript": "<modgui/javascript.js>",
    "modgui:stylesheet": "<modgui/stylesheet.css>",
}


def number(text, pattern, what):
    match = re.search(pattern, text)
    if not match:
        raise AssertionError("missing %s" % what)
    return float(match.group(1))


def bracket_block(text, start):
    begin = text.find("[", start)
    if begin < 0:
        raise AssertionError("missing blank node after %s" % text[start:start + 40])
    depth = 0
    for index in range(begin, len(text)):
        if text[index] == "[":
            depth += 1
        elif text[index] == "]":
            depth -= 1
            if depth == 0:
                return text[begin:index + 1]
    raise AssertionError("unclosed blank node after %s" % text[start:start + 40])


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
        properties = set()
        prop_match = re.search(r"lv2:portProperty\s+([^;]+);", block)
        if prop_match:
            properties = {item.strip() for item in prop_match.group(1).split(",")}
        ports.append(
            {
                "symbol": symbol,
                "index": index,
                "name": name,
                "types": types,
                "properties": properties,
                "default": number(block, r"lv2:default\s+(-?[0-9.]+)", "default of %s" % symbol),
                "minimum": number(block, r"lv2:minimum\s+(-?[0-9.]+)", "minimum of %s" % symbol),
                "maximum": number(block, r"lv2:maximum\s+(-?[0-9.]+)", "maximum of %s" % symbol),
                "block": block,
            }
        )
    ports.sort(key=lambda port: port["index"])
    return ports


def check_modgui(directory, ttl):
    gui_index = ttl.find("modgui:gui")
    if gui_index < 0:
        raise AssertionError("TTL does not declare modgui:gui")
    gui_block = bracket_block(ttl, gui_index)
    for prop, value in EXPECTED_MODGUI_FILES.items():
        if not re.search(r"%s\s+%s\s*;" % (re.escape(prop), re.escape(value)), gui_block):
            raise AssertionError("modgui:gui must declare %s %s" % (prop, value))

    monitors_index = gui_block.find("modgui:monitoredOutputs")
    if monitors_index < 0:
        raise AssertionError("modgui:gui must declare modgui:monitoredOutputs")
    monitors = bracket_block(gui_block, monitors_index)
    symbols = re.findall(r'lv2:symbol\s+"([^"]+)"', monitors)
    if symbols != ["state"]:
        raise AssertionError("modgui:monitoredOutputs must be one blank node with lv2:symbol \"state\", found %r" % (symbols,))

    for prop in EXPECTED_MODGUI_FILES:
        match = re.search(r"%s\s+<([^>]+)>" % re.escape(prop), gui_block)
        target = directory / match.group(1)
        if prop == "modgui:resourcesDirectory":
            if not target.is_dir():
                raise AssertionError("modgui resources directory %s is missing" % match.group(1))
        elif not target.is_file() or target.stat().st_size == 0:
            raise AssertionError("modgui resource %s is missing or empty" % match.group(1))
    print("bundle-modgui: monitoredOutputs %s and resources in %s" % (
        ", ".join(symbols), directory / "modgui"))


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

    minor = number(ttl, r"lv2:minorVersion\s+(\d+)", "lv2:minorVersion")
    micro = number(ttl, r"lv2:microVersion\s+(\d+)", "lv2:microVersion")
    if minor != EXPECTED_MINOR_VERSION or micro != EXPECTED_MICRO_VERSION:
        raise AssertionError("plugin version is %d.%d, expected %d.%d" %
                             (minor, micro, EXPECTED_MINOR_VERSION, EXPECTED_MICRO_VERSION))

    ports = parse_ports(ttl)
    if len(ports) != len(EXPECTED_PORTS):
        raise AssertionError("expected %d ports, found %d" % (len(EXPECTED_PORTS), len(ports)))

    for port, expected in zip(ports, EXPECTED_PORTS):
        symbol, index, kind, default, minimum, maximum, name, properties = expected
        if port["symbol"] != symbol or port["index"] != index:
            raise AssertionError("port %d/%s does not match expected %d/%s" %
                                 (port["index"], port["symbol"], index, symbol))
        if port["name"] != name:
            raise AssertionError("port %s name is %r, expected %r" % (symbol, port["name"], name))
        if port["properties"] != properties:
            raise AssertionError("port %s properties are %s, expected %s" %
                                 (symbol, sorted(port["properties"]), sorted(properties)))
        if kind == "input":
            if port["types"] != {"lv2:InputPort", "lv2:ControlPort"}:
                raise AssertionError("input %s must be lv2:InputPort and lv2:ControlPort, got %s" %
                                     (symbol, sorted(port["types"])))
            if "lv2:CVPort" in port["block"] or "mod:CVPort" in port["block"]:
                raise AssertionError("input %s must not be a CV port" % symbol)
        elif kind == "output":
            if port["types"] != {"lv2:OutputPort", "lv2:CVPort", "mod:CVPort"}:
                raise AssertionError("output %s must be lv2:OutputPort, lv2:CVPort and mod:CVPort, got %s" %
                                     (symbol, sorted(port["types"])))
            if "lv2:ControlPort" in port["block"]:
                raise AssertionError("output %s must not be lv2:ControlPort" % symbol)
            if minimum != 0.0 or maximum != 10.0:
                raise AssertionError("output %s range must be 0 to 10 V, got %s to %s" %
                                     (symbol, port["minimum"], port["maximum"]))
        else:
            if port["types"] != {"lv2:OutputPort", "lv2:ControlPort"}:
                raise AssertionError("control output %s must be lv2:OutputPort and lv2:ControlPort, got %s" %
                                     (symbol, sorted(port["types"])))
            if "lv2:CVPort" in port["block"] or "mod:CVPort" in port["block"]:
                raise AssertionError("control output %s must not be a CV port" % symbol)
        if port["default"] != default or port["minimum"] != minimum or port["maximum"] != maximum:
            raise AssertionError("port %s ranges are %s/%s/%s, expected %s/%s/%s" %
                                 (symbol, port["minimum"], port["maximum"], port["default"],
                                  minimum, maximum, default))

    check_modgui(directory, ttl)
    print("bundle-declarations: %s version %d.%d in %s" % (PLUGIN_URI, minor, micro, directory))
    for port in ports:
        if "lv2:CVPort" in port["types"]:
            kind_label = "CV"
        elif "lv2:ControlPort" in port["types"]:
            kind_label = "control"
        else:
            kind_label = "other"
        print("  index %d %-12s %-10s %s..%s default %s%s" % (
            port["index"], port["symbol"], kind_label,
            port["minimum"], port["maximum"], port["default"],
            (" [" + ", ".join(sorted(port["properties"])) + "]") if port["properties"] else ""))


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
