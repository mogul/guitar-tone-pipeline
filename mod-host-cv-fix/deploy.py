#!/usr/bin/env python3
"""Install the patched mod-host-pistomp package on a Pi-Stomp without SSH.

The Pi-Stomp MOD-UI installs uploaded LV2 bundles, and mod-host loads their
binary as the pistomp user (which has passwordless sudo). This script uploads
the one-shot installer bundle built by build.sh, triggers it through MOD-UI,
waits for the installer log and restores the board that was current before the
upload.
"""

import argparse
import json
import os
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
INSTALLER_URI = "urn:mogul:modhost-cvfix-installer"
LAUNCH_LOG = "modhost-cvfix-launch.log"
INSTALL_LOG = "modhost-cvfix-install.log"


def _opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _request(opener, method, url, data=None, headers=None, timeout=30):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with opener.open(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except (urllib.error.URLError, OSError) as e:
        return None, ("ERR %s" % e).encode("utf-8")


def _text(status, body):
    return body.decode("utf-8", "replace").strip()


def _base_url(host, port=None):
    connect_host = host
    try:
        connect_host = socket.gethostbyname(host)
    except OSError:
        pass
    return "http://" + connect_host + ((":%d" % port) if port else "")


def _download(opener, fm_base, name, timeout=15):
    status, body = _request(opener, "GET", fm_base + "/download/file/" + urllib.parse.quote(name), timeout=timeout)
    if status == 200:
        return body.decode("utf-8", "replace")
    return None


def _restore_board(opener, base, original, attempts=6):
    for attempt in range(attempts):
        status, _ = _request(opener, "GET", base + "/reset", timeout=20)
        if status != 200:
            time.sleep(1.0)
            continue
        time.sleep(0.6)
        data = urllib.parse.urlencode({"bundlepath": original}).encode("utf-8")
        status, body = _request(
            opener, "POST", base + "/pedalboard/load_bundle/", data=data,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "X-Requested-With": "XMLHttpRequest",
            },
            timeout=30)
        print("load_bundle attempt %d: %s %s" % (attempt + 1, status, _text(status, body)[:160]), flush=True)
        if status != 200:
            time.sleep(1.5)
            continue
        time.sleep(1.0)
        status, body = _request(opener, "GET", base + "/pedalboard/current", timeout=15)
        current = _text(status, body)
        if current == original:
            return True
        time.sleep(1.5)
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default=os.environ.get("PISTOMP_HOST", "pistomp.local"),
                        help="Pi-Stomp host name or address (default: pistomp.local)")
    parser.add_argument("--bundle", default=os.path.join(HERE, "build", "out", "modhost-installer.lv2.tar.gz"),
                        help="installer bundle built by build.sh")
    parser.add_argument("--file-port", type=int, default=8081, help="MOD File Manager port (default: 8081)")
    parser.add_argument("--timeout", type=float, default=180.0,
                        help="seconds to wait for the installer log to report done (default: 180)")
    parser.add_argument("--no-restore", action="store_true", help="leave the board the installer left loaded")
    parser.add_argument("--keep-logs", action="store_true", help="leave the installer log files on the Pi-Stomp")
    args = parser.parse_args()

    if not os.path.isfile(args.bundle):
        parser.error("bundle not found: %s (run build.sh first)" % args.bundle)

    opener = _opener()
    base = _base_url(args.host)
    fm_base = _base_url(args.host, args.file_port)

    status, body = _request(opener, "GET", base + "/pedalboard/current", timeout=20)
    if status != 200:
        raise SystemExit("cannot reach Pi-Stomp MOD-UI at %s: HTTP %s %s" % (base, status, _text(status, body)[:200]))
    original = _text(status, body)
    print("original board: %s" % original, flush=True)

    status, body = _request(opener, "GET", base + "/effect/list", timeout=60)
    effects_before = len(json.loads(body)) if status == 200 else None
    print("effects before: %s" % effects_before, flush=True)

    with open(args.bundle, "rb") as fh:
        bundle_data = fh.read()
    status, body = _request(opener, "POST", base + "/effect/install/", data=bundle_data,
                            headers={"Content-Type": "application/gzip"}, timeout=120)
    print("upload bundle: %s %s" % (status, _text(status, body)[:300]), flush=True)
    if status != 200:
        raise SystemExit("bundle upload failed")
    try:
        upload = json.loads(body.decode("utf-8"))
    except ValueError:
        upload = {}
    result = upload.get("result") if isinstance(upload, dict) else None
    payload = result if isinstance(result, dict) else upload
    installed = payload.get("installed") if isinstance(payload, dict) else None
    if not isinstance(upload, dict) or not upload.get("ok") or INSTALLER_URI not in (installed or []):
        raise SystemExit("MOD-UI did not install %s" % INSTALLER_URI)

    status, body = _request(opener, "GET", base + "/effect/get?uri=" + urllib.parse.quote(INSTALLER_URI, safe=""),
                            timeout=30)
    print("installer effect: %s %s" % (status, _text(status, body)[:160]), flush=True)
    if status != 200:
        raise SystemExit("uploaded installer plugin is not visible")

    query = urllib.parse.urlencode({"x": 600, "y": 400, "uri": INSTALLER_URI})
    t0 = time.time()
    status, body = _request(opener, "GET", base + "/effect/add//graph/installer?" + query, timeout=60)
    print("trigger installer: %s %s (%.1fs)" % (status, _text(status, body)[:200], time.time() - t0), flush=True)
    if status != 200:
        launch = _download(opener, fm_base, LAUNCH_LOG)
        if launch:
            print("--- %s ---\n%s" % (LAUNCH_LOG, launch.rstrip()), flush=True)
        raise SystemExit("could not trigger installer plugin")

    deadline = time.time() + args.timeout
    install_log = None
    while time.time() < deadline:
        time.sleep(2.0)
        text = _download(opener, fm_base, INSTALL_LOG)
        if text is None:
            continue
        install_log = text
        if "done " in text:
            break
    if install_log is None:
        launch = _download(opener, fm_base, LAUNCH_LOG)
        if launch:
            print("--- %s ---\n%s" % (LAUNCH_LOG, launch.rstrip()), flush=True)
        raise SystemExit("installer log %s never appeared" % INSTALL_LOG)
    print("--- %s ---" % INSTALL_LOG, flush=True)
    print(install_log.rstrip(), flush=True)
    launch = _download(opener, fm_base, LAUNCH_LOG)
    if launch:
        print("--- %s ---" % LAUNCH_LOG, flush=True)
        print(launch.rstrip(), flush=True)
    if "done " not in install_log:
        raise SystemExit("installer did not report done within %.0f s" % args.timeout)

    for _ in range(60):
        status, _ = _request(opener, "GET", base + "/system/info", timeout=6)
        if status == 200:
            break
        time.sleep(1.0)
    else:
        raise SystemExit("MOD-UI did not answer after the installer finished")

    ok = True
    if not args.no_restore:
        status, body = _request(opener, "GET", base + "/pedalboard/current", timeout=20)
        current = _text(status, body) if status == 200 else ""
        print("current after install: %s" % current, flush=True)
        if current != original:
            if not _restore_board(opener, base, original):
                print("could not restore original board %s" % original, flush=True)
                ok = False
            else:
                print("restored current: %s" % original, flush=True)

    status, body = _request(opener, "GET", base + "/effect/list", timeout=60)
    if status == 200:
        effects = json.loads(body)
        listed = any(e.get("uri") == INSTALLER_URI for e in effects)
        print("effects after: %d (installer listed: %s)" % (len(effects), listed), flush=True)
        if listed:
            print("installer bundle is still visible in the effect list", flush=True)
            ok = False
        elif effects_before is not None and len(effects) != effects_before:
            print("effect count changed after removing the installer bundle (before %d, after %d)" % (
                effects_before, len(effects)), flush=True)
            ok = False
    else:
        print("effect/list after install: %s %s" % (status, _text(status, body)[:160]), flush=True)
        ok = False

    if not args.keep_logs:
        for name in (INSTALL_LOG, LAUNCH_LOG):
            status, _ = _request(opener, "POST", fm_base + "/remove/" + urllib.parse.quote(name), timeout=15)
            print("remove %s: %s" % (name, status), flush=True)

    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
