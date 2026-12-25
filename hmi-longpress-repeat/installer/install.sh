#!/bin/sh
# One-shot installer for the Pi-Stomp HMI hold-repeat patch.
set -x
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
exec > /home/pistomp/data/user-files/hmi-hold-repeat-install.log 2>&1

BUNDLE=/home/pistomp/.lv2/hmi-hold-repeat.lv2
TARGET=/home/pistomp/pi-stomp/pistomp/footswitch_chords.py
PATCHED="$BUNDLE/footswitch_chords.py"
BACKUP=/home/pistomp/data/user-files/hmi-hold-repeat/footswitch_chords.py.orig
EXPECTED_ORIG=@ORIGINAL_SHA256@
EXPECTED_PATCHED=@PATCHED_SHA256@

echo "start $(date -u +%Y-%m-%dT%H:%M:%SZ)"
if [ ! -f "$TARGET" ] || [ ! -f "$PATCHED" ]; then
    echo "error missing target or patched file"
    exit 1
fi
current="$(sha256sum "$TARGET" | awk '{print $1}')"
echo "target-before $current"
if [ "$current" = "$EXPECTED_PATCHED" ]; then
    echo "already patched"
elif [ "$current" = "$EXPECTED_ORIG" ]; then
    mkdir -p "$(dirname "$BACKUP")"
    if [ ! -f "$BACKUP" ]; then
        cp -p "$TARGET" "$BACKUP"
    fi
    cp "$PATCHED" "$TARGET"
    chown pistomp:pistomp "$TARGET" 2>/dev/null || true
    chmod 644 "$TARGET"
else
    echo "error unexpected footswitch_chords.py hash $current; refusing to patch"
    exit 1
fi
after="$(sha256sum "$TARGET" | awk '{print $1}')"
echo "target-after $after"
if [ "$after" != "$EXPECTED_PATCHED" ]; then
    echo "error target hash does not match patched file"
    exit 1
fi
if python3 -m py_compile "$TARGET"; then
    echo "py_compile ok"
else
    echo "error py_compile failed; restoring original"
    if [ -f "$BACKUP" ]; then
        cp -p "$BACKUP" "$TARGET"
    fi
    exit 1
fi
sudo systemctl restart mod-ala-pi-stomp.service
sleep 1
state="$(systemctl is-active mod-ala-pi-stomp.service 2>&1)"
echo "service-mod-ala-pi-stomp $state"
if [ "$state" != "active" ]; then
    echo "error mod-ala-pi-stomp is $state"
    exit 1
fi
echo "done $(date -u +%Y-%m-%dT%H:%M:%SZ)"
