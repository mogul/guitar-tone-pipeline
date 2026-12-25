#!/usr/bin/env python3
"""Install the Pi-Stomp HMI footswitch long-press repeat patch without SSH.

MOD-UI installs the uploaded one-shot LV2 installer bundle; its binary starts
install.sh as the pistomp user, which checks the installed pi-stomp version,
replaces pistomp/footswitch_chords.py with the patched copy, byte-compiles it
and restarts mod-ala-pi-stomp. This script waits for the installer log, checks
that the patch and restart succeeded, restores the board that was current
before the upload and uninstalls the one-shot bundle from MOD-UI's list.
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
INSTALLER_URI = "urn:mogul:hmi-hold-repeat-installer"
INSTALLER_BUNDLE = "/home/pistomp/.lv2/hmi-hold-repeat.lv2"
LAUNCH_LOG = "hmi-hold-repeat-launch.log"
INSTALL_LOG = "hmi-hold-repeat-install.log"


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
    status, body = _request(
        opener, "GET", fm_base + "/download/file/" + urllib.parse.quote(name), timeout=timeout)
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


def _uninstall(opener, base, bundle_path):
    data = json.dumps([bundle_path]).encode("utf-8")
    status, body = _request(
        opener, "POST", base + "/package/uninstall", data=data,
        headers={"Content-Type": "application/json", "X-Requested-With": "XMLHttpRequest"},
        timeout=60)
    try:
        reply = json.loads(body.decode("utf-8", "replace"))
    except ValueError:
        reply = {}
    print("uninstall %s: %s %s" % (bundle_path, status, _text(status, body)[:160]), flush=True)
    return status == 200 and bool(reply.get("ok"))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default=os.environ.get("PISTOMP_HOST", "pistomp.local"),
                        help="Pi-Stomp host name or address (default: pistomp.local)")
    parser.add_argument("--bundle", default=os.path.join(HERE, "build", "out", "hmi-hold-repeat.lv2.tar.gz"),
                        help="installer bundle built by build.sh")
    parser.add_argument("--file-port", type=int, default=8081, help="MOD File Manager port (default: 8081)")
    parser.add_argument("--timeout", type=float, default=120.0,
                        help="seconds to wait for the installer log to report done (default: 120)")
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

    # A previous failed run may have left the one-shot installer listed.
    status, body = _request(opener, "GET", base + "/effect/list", timeout=60)
    effects = json.loads(body) if status == 200 else []
    if any(e.get("uri") == INSTALLER_URI for e in effects):
        if not _uninstall(opener, base, INSTALLER_BUNDLE):
            # The effect stays in use while the current board still holds it;
            # resetting and reloading the board drops the graph reference.
            if not _restore_board(opener, base, original):
                raise SystemExit("could not restore board to release stale installer bundle")
            if not _uninstall(opener, base, INSTALLER_BUNDLE):
                raise SystemExit("could not uninstall stale installer bundle")
        time.sleep(1.0)
    status, body = _request(opener, "GET", base + "/effect/list", timeout=60)
    effects_before = len(json.loads(body)) if status == 200 else None
    print("effects before: %s" % effects_before, flush=True)

    with open(args.bundle, "rb") as fh:
        bundle_data = fh.read()
    cleanup_state = {"ran": False, "restored": False, "uninstalled": False}

    def cleanup_installer():
        if cleanup_state["ran"]:
            return cleanup_state["restored"], cleanup_state["uninstalled"]
        cleanup_state["ran"] = True
        # The trigger adds the installer at /graph/hmiinstaller even when the
        # current board path does not change, so always reload the board to
        # release the plugin before uninstalling its bundle.
        restored = _restore_board(opener, base, original)
        if restored:
            print("restored current: %s" % original, flush=True)
        else:
            print("could not restore original board %s" % original, flush=True)
        time.sleep(0.6)
        uninstalled = _uninstall(opener, base, INSTALLER_BUNDLE)
        if not uninstalled:
            print("could not uninstall one-shot installer bundle", flush=True)
        time.sleep(0.6)
        cleanup_state["restored"] = restored
        cleanup_state["uninstalled"] = uninstalled
        return restored, uninstalled

    cleanup_started = False
    try:
        cleanup_started = True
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
        # /effect/add//graph/installer returns false on the live Practice Backing
        # board even for this valid plugin; a distinct graph path instantiates it.
        status, body = _request(opener, "GET", base + "/effect/add//graph/hmiinstaller?" + query, timeout=60)
        print("trigger installer: %s %s (%.1fs)" % (status, _text(status, body)[:200], time.time() - t0), flush=True)
        if status != 200 or _text(status, body).lower() == "false":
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

        ok = True
        for required in ("target-after ", "py_compile ok", "service-mod-ala-pi-stomp active"):
            if required not in install_log:
                print("installer log lacks %r" % required, flush=True)
                ok = False

        for _ in range(60):
            status, _ = _request(opener, "GET", base + "/system/info", timeout=6)
            if status == 200:
                break
            time.sleep(1.0)
        else:
            print("MOD-UI did not answer after the installer finished", flush=True)
            ok = False

        status, body = _request(opener, "GET", base + "/pedalboard/current", timeout=20)
        current = _text(status, body) if status == 200 else ""
        print("current after install: %s" % current, flush=True)
        restored, uninstalled = cleanup_installer()
        if not restored or not uninstalled:
            ok = False
        status, body = _request(opener, "GET", base + "/effect/list", timeout=60)
        if status == 200:
            effects = json.loads(body)
            listed = any(e.get("uri") == INSTALLER_URI for e in effects)
            print("effects after: %d (installer listed: %s)" % (len(effects), listed), flush=True)
            if listed:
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
    finally:
        if cleanup_started and not cleanup_state["ran"]:
            cleanup_installer()


if __name__ == "__main__":
    main()
