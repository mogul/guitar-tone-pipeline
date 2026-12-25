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
  echo "build.sh: podman or docker is required for the arm64 build" >&2
  exit 1
fi

image="${IMAGE:-docker.io/library/debian:bookworm-slim}"
build_dir="$here/build"
out="$build_dir/out"
bundle="$build_dir/hmi-hold-repeat.lv2"
rm -rf "$bundle"
mkdir -p "$out" "$bundle"

host_dir="$here"
have_cygpath=0
if command -v cygpath >/dev/null 2>&1; then
  host_dir="$(cygpath -m "$here")"
  have_cygpath=1
fi
container=("$engine" run --rm -v "$host_dir:/src" -w /src "$image" /bin/sh -eu -c '
if ! command -v aarch64-linux-gnu-gcc >/dev/null 2>&1 || [ ! -f /usr/include/lv2/lv2plug.in/ns/lv2core/lv2.h ]; then
  apt-get update
  apt-get install -y --no-install-recommends \
    gcc-aarch64-linux-gnu libc6-dev-arm64-cross lv2-dev binutils-aarch64-linux-gnu
fi
aarch64-linux-gnu-gcc -O2 -std=c99 -Wall -Wextra -Werror -fPIC -shared \
  -Wl,--no-undefined installer/hmi-installer.c -o build/hmi-hold-repeat.lv2/hmi-installer.so
aarch64-linux-gnu-readelf -h build/hmi-hold-repeat.lv2/hmi-installer.so | grep -q "Machine:.*AArch64"
')
if [ "$have_cygpath" = 1 ]; then
  MSYS_NO_PATHCONV=1 "${container[@]}"
else
  "${container[@]}"
fi

# Upstream TreeFallSound pi-stomp v3.4.2 pistomp/footswitch_chords.py.
original_sha="e24cedc09d040da3e6c1dee30b74b70f3aaa00a75b61e93cfa0d49d47de3db7a"
patched_sha="$(sha256sum footswitch_chords.py | awk '{print $1}')"
cp footswitch_chords.py "$bundle/footswitch_chords.py"
cp installer/manifest.ttl "$bundle/manifest.ttl"
cp installer/hmi-installer.ttl "$bundle/hmi-installer.ttl"
sed -e "s/@ORIGINAL_SHA256@/$original_sha/g" -e "s/@PATCHED_SHA256@/$patched_sha/g" \
  installer/install.sh > "$bundle/install.sh"
chmod 755 "$bundle/install.sh"

archive="$out/hmi-hold-repeat.lv2.tar.gz"
tar -C "$build_dir" -czf "$archive" hmi-hold-repeat.lv2
listing="$(tar -tzf "$archive" | sort)"
expected="$(printf '%s\n' \
  hmi-hold-repeat.lv2/ \
  hmi-hold-repeat.lv2/footswitch_chords.py \
  hmi-hold-repeat.lv2/hmi-installer.so \
  hmi-hold-repeat.lv2/hmi-installer.ttl \
  hmi-hold-repeat.lv2/install.sh \
  hmi-hold-repeat.lv2/manifest.ttl)"
if [ "$listing" != "$expected" ]; then
  echo "build.sh: unexpected archive contents:" >&2
  printf '%s\n' "$listing" >&2
  exit 1
fi
printf 'built %s\n' "$archive"
printf 'original sha256 %s\n' "$original_sha"
printf 'patched sha256 %s\n' "$patched_sha"
(cd "$out" && sha256sum "$(basename "$archive")")
