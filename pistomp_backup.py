#!/usr/bin/env python3
"""Back up a pi-Stomp's saved boards and user files over HTTP and build a restore archive.

Uses only the web endpoints already open on the device (MOD-UI on port 80 and the
MOD file manager on port 8081), so it needs no SSH password. Standard library only.

The output directory keeps an unpacked copy of the device data that HTTP exposes
(data/.pedalboards, data/user-files, data/banks.json) plus pistomp_backup.zip.
The ZIP has the layout util/data-restore.sh expects: entries relative to
/home/pistomp/data, ready for the device's Restore action or for `unzip -o`.
"""

import argparse
import hashlib
import json
import os
import shutil
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timezone

DEFAULT_HOST = "pistomp.local"
FILE_MANAGER_PORT = 8081
RESTORE_ARCHIVE_NAME = "pistomp_backup.zip"

# Starter pedalboards shipped in the pi-Stomp OS image
# (TreeFallSound/pi-stomp-pedalboards). Boards outside this set are the captain's
# own. The restore archive carries only custom boards so the current image's
# updated starter boards are not overwritten by the device's `unzip -o` restore.
FACTORY_BOARDS = frozenset(
    {
        "AmpBud.pedalboard",
        "BassBalls.pedalboard",
        "Edgy.pedalboard",
        "Enchilada.pedalboard",
        "Fixx_It.pedalboard",
        "Floyd.pedalboard",
        "Grungy.pedalboard",
        "Metal_90s.pedalboard",
        "Metalorgy.pedalboard",
        "NAM.pedalboard",
        "Playgnd.pedalboard",
        "RemainCalm.pedalboard",
        "Rush_n.pedalboard",
        "StripeWhite.pedalboard",
        "Zeppelin.pedalboard",
        "default.pedalboard",
    }
)

USER_AGENT = "guitar-pipeline-pistomp-backup/1"


def open_opener():
    # Ignore any system proxy: the device answers on the local network only.
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def fetch_bytes(opener, url, timeout=120):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with opener.open(req, timeout=timeout) as resp:
        return resp.read()


def fetch_json(opener, url):
    return json.loads(fetch_bytes(opener, url).decode("utf-8"))


def download(opener, url, dest, timeout=300):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    digest = hashlib.sha256()
    size = 0
    with opener.open(req, timeout=timeout) as resp, open(dest, "wb") as out:
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            out.write(chunk)
            digest.update(chunk)
            size += len(chunk)
    return size, digest.hexdigest()


def fs_path(path):
    # NAM model names under user-files can push a Windows path past MAX_PATH;
    # the extended-length prefix keeps the backup usable from any output folder.
    if os.name != "nt":
        return path
    path = os.path.abspath(path)
    if path.startswith("\\\\?\\"):
        return path
    return "\\\\?\\" + path


def safe_member_name(name):
    name = name.replace("\\", "/")
    while name.startswith("./"):
        name = name[2:]
    name = name.lstrip("/")
    parts = [part for part in name.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        raise ValueError("unsafe tar member: %r" % name)
    return "/".join(parts)


def extract_tar(archive_path, dest_dir, expected_top=None):
    dest_abs = fs_path(dest_dir)
    os.makedirs(dest_abs, exist_ok=True)
    files = 0
    dirs = 0
    total = 0
    with tarfile.open(archive_path, "r:*") as tf:
        members = []
        for member in tf.getmembers():
            clean = safe_member_name(member.name)
            if not clean:
                continue
            if expected_top is not None and clean.split("/", 1)[0] != expected_top:
                raise ValueError("unexpected bundle top-level entry: %r" % member.name)
            members.append((member, clean))
        for member, clean in members:
            member.name = clean
        tf.extractall(dest_abs, members=[m for m, _ in members], filter="data")
        for member in tf.getmembers():
            if not member.isfile():
                continue
            files += 1
            total += member.size
        dirs = sum(1 for member in tf.getmembers() if member.isdir())
    return {"files": files, "dirs": dirs, "bytes": total}


def add_tree_to_zip(zf, root, arc_root):
    root_abs = fs_path(root)
    added = 0
    for dirpath, dirnames, filenames in os.walk(root_abs):
        dirnames.sort()
        filenames.sort()
        rel = os.path.relpath(dirpath, root_abs).replace(os.sep, "/")
        base = arc_root if rel == "." else arc_root + "/" + rel
        if rel != ".":
            info = zipfile.ZipInfo(base + "/")
            st = os.stat(dirpath)
            info.date_time = time.localtime(st.st_mtime)[:6]
            info.external_attr = (0o40755 << 16) | 0x10
            zf.writestr(info, b"")
        for name in filenames:
            src = os.path.join(dirpath, name)
            if os.path.islink(src):
                continue
            arcname = base + "/" + name
            zf.write(src, arcname)
            added += 1
    return added


def build_restore_zip(zip_path, data_dir, custom_boards):
    zf = zipfile.ZipFile(
        zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True
    )
    files = 0
    with zf:
        for board in custom_boards:
            src = os.path.join(data_dir, ".pedalboards", board)
            files += add_tree_to_zip(zf, src, ".pedalboards/" + board)
        files += add_tree_to_zip(zf, os.path.join(data_dir, "user-files"), "user-files")
        banks = fs_path(os.path.join(data_dir, "banks.json"))
        zf.write(banks, "banks.json")
        files += 1
    return files


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--out", required=True, help="output directory (must be new or empty)")
    parser.add_argument("--force", action="store_true", help="replace an existing output directory")
    args = parser.parse_args(argv)

    base = "http://" + args.host
    file_base = "http://%s:%d" % (args.host, FILE_MANAGER_PORT)
    out_dir = os.path.abspath(args.out)
    if os.path.exists(out_dir):
        if not args.force:
            if os.listdir(out_dir):
                parser.error("output directory is not empty: %s (use --force)" % out_dir)
        else:
            shutil.rmtree(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    data_dir = os.path.join(out_dir, "data")
    boards_dir = os.path.join(data_dir, ".pedalboards")
    user_files_dir = os.path.join(data_dir, "user-files")
    os.makedirs(boards_dir, exist_ok=True)
    os.makedirs(user_files_dir, exist_ok=True)

    opener = open_opener()
    boards = fetch_json(opener, base + "/pedalboard/list")
    current_board = fetch_bytes(opener, base + "/pedalboard/current").decode("utf-8").strip()
    banks_raw = fetch_json(opener, base + "/banks")

    with tempfile.TemporaryDirectory(prefix="pistomp-backup-") as tmp:
        for board in sorted(boards, key=lambda b: b["bundle"]):
            bundle = board["bundle"]
            bundle_name = os.path.basename(bundle.rstrip("/"))
            url = base + "/pedalboard/pack_bundle/?bundlepath=" + urllib.parse.quote(bundle, safe="/")
            archive = os.path.join(tmp, bundle_name + ".tar.gz")
            download(opener, url, archive)
            extract_tar(archive, boards_dir, expected_top=bundle_name)

        user_tgz = os.path.join(tmp, "user-files.tgz")
        user_bytes, user_sha = download(opener, file_base + "/download/directory/..tgz", user_tgz)
        user_stats = extract_tar(user_tgz, user_files_dir)

    banks = [
        {
            "title": bank["title"],
            "pedalboards": [
                {"bundle": pb["bundle"], "title": pb["title"]}
                for pb in bank.get("pedalboards", [])
            ],
        }
        for bank in banks_raw
    ]
    banks_path = os.path.join(data_dir, "banks.json")
    with open(banks_path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(banks, fh, indent=4)

    board_names = sorted(
        name
        for name in os.listdir(boards_dir)
        if os.path.isdir(os.path.join(boards_dir, name)) and name.endswith(".pedalboard")
    )
    custom_boards = [name for name in board_names if name not in FACTORY_BOARDS]
    factory_present = [name for name in board_names if name in FACTORY_BOARDS]

    zip_path = os.path.join(out_dir, RESTORE_ARCHIVE_NAME)
    zip_files = build_restore_zip(zip_path, data_dir, custom_boards)
    zip_bytes = os.path.getsize(zip_path)
    zip_sha = sha256_file(zip_path)

    manifest = {
        "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": {
            "base_url": base,
            "file_manager_url": file_base,
        },
        "device": {
            "current_pedalboard": current_board,
            "pedalboard_count": len(board_names),
            "bank_titles": [bank["title"] for bank in banks],
        },
        "boards": {
            "all": board_names,
            "factory": factory_present,
            "custom": custom_boards,
        },
        "user_files": {
            "archive_bytes": user_bytes,
            "archive_sha256": user_sha,
            **user_stats,
        },
        "restore_archive": {
            "path": RESTORE_ARCHIVE_NAME,
            "bytes": zip_bytes,
            "sha256": zip_sha,
            "file_entries": zip_files,
            "custom_boards": custom_boards,
            "includes_user_files": True,
            "includes_banks_json": True,
        },
    }
    manifest_path = os.path.join(out_dir, "backup-manifest.json")
    with open(manifest_path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(manifest, fh, indent=2)
        fh.write("\n")

    print("backup directory: %s" % out_dir)
    print("boards: %d total, %d custom, %d factory" % (len(board_names), len(custom_boards), len(factory_present)))
    print("custom boards: %s" % ", ".join(custom_boards))
    print("banks: %d (%s)" % (len(banks), ", ".join(b["title"] for b in banks)))
    print("user files: %d files, %d dirs, %.1f MiB" % (user_stats["files"], user_stats["dirs"], user_stats["bytes"] / 1048576))
    print("restore archive: %s (%d bytes, %d files, sha256 %s)" % (RESTORE_ARCHIVE_NAME, zip_bytes, zip_files, zip_sha))
    return 0


if __name__ == "__main__":
    sys.exit(main())
