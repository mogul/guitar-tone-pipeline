#!/usr/bin/env bash
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$here"

engine="${ENGINE:-}"
if [ -z "$engine" ]; then
  if command -v podman >/dev/null 2>&1; then
    engine=podman
  elif command -v docker >/dev/null 2>&1; then
    engine=docker
  fi
fi
if [ -z "$engine" ]; then
  echo "build.sh: podman or docker is required for the trixie arm64 build" >&2
  exit 1
fi

image="${IMAGE:-localhost/mod-host-cross:trixie}"
build_dir="$here/build"
cache="$build_dir/cache"
out="$build_dir/out"
mkdir -p "$cache" "$out"

mod_host_commit=45abf7a031019b8fb164fc46530e2b871df40cea
mod_host_tarball="mod-host-${mod_host_commit}.tar.gz"
mod_host_url="https://github.com/TreeFallSound/mod-host/archive/${mod_host_commit}.tar.gz"
mod_host_sha256=1615dd2e1761f7fd5c1f9c5d0e3d23944bee2f416faa1dc013574168fbf0823d
hylia_deb="hylia_1.0-2_arm64.deb"
hylia_url="https://treefallsound.github.io/pi-gen-pistomp/pool/main/h/hylia/hylia_1.0-2_arm64.deb"
hylia_sha256=8953bbba444184d78a325ed090f297869b1a145fa88c138b2a909e526987b24e
stock_deb="mod-host-pistomp_0.10.6-10_arm64.deb"
stock_deb_url="https://github.com/TreeFallSound/pi-gen-pistomp/releases/download/debpkg/mod-host-pistomp/0.10.6-10/mod-host-pistomp_0.10.6-10_arm64.deb"
stock_deb_sha256=97a72f36208939399cedd20085837a9001bd3b83e480baad3310ddd13088182c

fetch() {
  url="$1"
  sha256="$2"
  dest="$3"
  if [ ! -f "$dest" ] || ! printf '%s  %s\n' "$sha256" "$dest" | sha256sum -c --status 2>/dev/null; then
    curl -fsSL -o "$dest" "$url"
  fi
  printf '%s  %s\n' "$sha256" "$dest" | sha256sum -c -
}

fetch "$mod_host_url" "$mod_host_sha256" "$cache/$mod_host_tarball"
fetch "$hylia_url" "$hylia_sha256" "$cache/$hylia_deb"
fetch "$stock_deb_url" "$stock_deb_sha256" "$cache/$stock_deb"

# Start from a fresh upstream tree so the patch must apply cleanly every run.
rm -rf "$build_dir/mod-host-src" "$build_dir/extract"
mkdir -p "$build_dir/extract"
tar -xzf "$cache/$mod_host_tarball" -C "$build_dir/extract"
mv "$build_dir/extract/mod-host-${mod_host_commit}" "$build_dir/mod-host-src"
rmdir "$build_dir/extract"

host_root="$here"
have_cygpath=0
if command -v cygpath >/dev/null 2>&1; then
  host_root="$(cygpath -m "$here")"
  have_cygpath=1
fi
if [ "$have_cygpath" = 1 ]; then
  MSYS_NO_PATHCONV=1 "$engine" build -t "$image" -f Containerfile .
  MSYS_NO_PATHCONV=1 "$engine" run --rm -v "$host_root:/work" -w /work "$image" /bin/sh /work/container-build.sh
else
  "$engine" build -t "$image" -f Containerfile .
  "$engine" run --rm -v "$host_root:/work" -w /work "$image" /bin/sh /work/container-build.sh
fi

deb="$out/mod-host-pistomp_0.10.6-10+cvfix2_arm64.deb"
bundle="$out/modhost-installer.lv2.tar.gz"
for path in "$deb" "$bundle"; do
  if [ ! -f "$path" ]; then
    echo "build.sh: missing output $path" >&2
    exit 1
  fi
done
listing="$(tar -tzf "$bundle" | sort)"
expected="$(printf '%s\n' \
  modhost-installer.lv2/ \
  modhost-installer.lv2/install.sh \
  modhost-installer.lv2/manifest.ttl \
  modhost-installer.lv2/mod-host-pistomp_0.10.6-10+cvfix2_arm64.deb \
  modhost-installer.lv2/modhost-installer.so \
  modhost-installer.lv2/modhost-installer.ttl)"
if [ "$listing" != "$expected" ]; then
  echo "build.sh: unexpected installer archive contents:" >&2
  printf '%s\n' "$listing" >&2
  exit 1
fi
printf 'built %s\n' "$deb"
printf 'built %s\n' "$bundle"
(cd "$out" && sha256sum "$(basename "$deb")" "$(basename "$bundle")")
