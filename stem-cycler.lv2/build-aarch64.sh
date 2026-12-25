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
image="${IMAGE:-docker.io/library/debian:bookworm-slim}"

if [ -n "$engine" ]; then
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
    gcc-aarch64-linux-gnu libc6-dev-arm64-cross lv2-dev make \
    binutils-aarch64-linux-gnu tar
fi
make aarch64
aarch64-linux-gnu-readelf -h build/stem-cycler.lv2/stem-cycler.so | grep -q "Machine:.*AArch64"
')
  if [ "$have_cygpath" = 1 ]; then
    MSYS_NO_PATHCONV=1 "${container[@]}"
  else
    "${container[@]}"
  fi
else
  if ! command -v aarch64-linux-gnu-gcc >/dev/null 2>&1; then
    echo "build-aarch64.sh: install aarch64-linux-gnu-gcc and lv2-dev, or podman/docker" >&2
    exit 1
  fi
  make aarch64
  aarch64-linux-gnu-readelf -h build/stem-cycler.lv2/stem-cycler.so | grep -q "Machine:.*AArch64"
fi

archive="build/stem-cycler.lv2.tar.gz"
listing="$(tar -tzf "$archive" | sort)"
expected="$(printf '%s\n' \
  stem-cycler.lv2/ \
  stem-cycler.lv2/manifest.ttl \
  stem-cycler.lv2/modgui/ \
  stem-cycler.lv2/modgui/icon.html \
  stem-cycler.lv2/modgui/javascript.js \
  stem-cycler.lv2/modgui/settings.html \
  stem-cycler.lv2/modgui/stylesheet.css \
  stem-cycler.lv2/stem-cycler.so \
  stem-cycler.lv2/stem-cycler.ttl)"
if [ "$listing" != "$expected" ]; then
  echo "build-aarch64.sh: unexpected archive contents:" >&2
  printf '%s\n' "$listing" >&2
  exit 1
fi
echo "built $here/$archive"
printf '%s\n' "$listing"
