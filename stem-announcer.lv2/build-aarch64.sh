#!/usr/bin/env bash
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$here"

engine="${ENGINE:-}"
if [ -z "$engine" ]; then
  # An installed podman client can have no reachable runtime; probe before
  # choosing it so docker still works on machines that have both.
  for candidate in podman docker; do
    if command -v "$candidate" >/dev/null 2>&1 && "$candidate" images >/dev/null 2>&1; then
      engine="$candidate"
      break
    fi
  done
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
aarch64-linux-gnu-readelf -h build/stem-announcer.lv2/stem-announcer.so | grep -q "Machine:.*AArch64"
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
  aarch64-linux-gnu-readelf -h build/stem-announcer.lv2/stem-announcer.so | grep -q "Machine:.*AArch64"
fi

archive="build/stem-announcer.lv2.tar.gz"
listing="$(tar -tzf "$archive" | sort)"
expected="$(printf '%s\n' \
  stem-announcer.lv2/ \
  stem-announcer.lv2/clips/ \
  stem-announcer.lv2/clips/state0.wav \
  stem-announcer.lv2/clips/state1.wav \
  stem-announcer.lv2/clips/state2.wav \
  stem-announcer.lv2/clips/state3.wav \
  stem-announcer.lv2/clips/state4.wav \
  stem-announcer.lv2/clips/state5.wav \
  stem-announcer.lv2/clips/state6.wav \
  stem-announcer.lv2/clips/state7.wav \
  stem-announcer.lv2/manifest.ttl \
  stem-announcer.lv2/stem-announcer.so \
  stem-announcer.lv2/stem-announcer.ttl)"
if [ "$listing" != "$expected" ]; then
  echo "build-aarch64.sh: unexpected archive contents:" >&2
  printf '%s\n' "$listing" >&2
  exit 1
fi
echo "built $here/$archive"
printf '%s\n' "$listing"
