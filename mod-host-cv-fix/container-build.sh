#!/bin/sh
# Runs inside the Containerfile image with the mod-host-cv-fix folder at /work.
set -eu

mod_host_version="0.10.6-cvfix3"
base_version="0.10.6-10"
package_version="0.10.6-10+cvfix3"
deb_name="mod-host-pistomp_${package_version}_arm64.deb"
stock_deb="mod-host-pistomp_${base_version}_arm64.deb"
hylia_deb="hylia_1.0-2_arm64.deb"

cd /work/build/mod-host-src
patch --batch --forward -p1 < /work/mod-host-cv-fix.patch
patch --batch --forward -p1 < /work/mod-host-cpu-monitor.patch

# hylia is a static arm64 library shipped as a .deb; point pkg-config at the
# extracted copy so the cross Makefile finds its headers and archive.
rm -rf /tmp/hylia /tmp/hylia-pc
dpkg-deb -x "/work/build/cache/${hylia_deb}" /tmp/hylia
mkdir -p /tmp/hylia-pc
cat > /tmp/hylia-pc/hylia.pc <<'EOF'
prefix=/tmp/hylia/usr
exec_prefix=${prefix}
libdir=${prefix}/lib
includedir=${prefix}/include

Name: Hylia
Description: Host transport library for Ableton Link
Version: 1.0.1
Libs: -L${libdir} -lhylia -lstdc++
Cflags: -I${includedir}
EOF
PKG_CONFIG_LIBDIR="/tmp/hylia-pc:/usr/lib/aarch64-linux-gnu/pkgconfig:/usr/share/pkgconfig"
export PKG_CONFIG_LIBDIR

# The upstream Makefile stamps the version from `git describe`, which finds
# nothing in a release tarball; generate info.h here with the local version.
make clean >/dev/null 2>&1 || true
A=$(grep -n 'The commands supported' README.md | cut -d: -f1)
B=$(grep -n 'bye!' README.md | cut -d: -f1)
sed -n -e "${A},${B} p" -e "${B} q" README.md > help_msg
python3 utils/txt2cvar.py help_msg > src/info.h
rm help_msg
printf 'const char version[] = {"%s"};\n' "$mod_host_version" >> src/info.h

make CC=aarch64-linux-gnu-gcc -j"$(nproc)"
for bin in mod-host mod-host.so fake-input.so mod-monitor.so; do
    aarch64-linux-gnu-readelf -h "$bin" | grep -q 'Machine:.*AArch64'
done

aarch64-linux-gnu-gcc -shared -fPIC -O2 -Wall -Wextra -Werror \
    -o /work/build/out/modhost-installer.so /work/installer/modhost-installer.c

# Repack the stock package with the rebuilt binaries and local version.
rm -rf /tmp/pkgroot /tmp/shl
dpkg-deb -R "/work/build/cache/${stock_deb}" /tmp/pkgroot
install -m 755 mod-host /tmp/pkgroot/usr/bin/mod-host
install -m 644 mod-host.so fake-input.so mod-monitor.so \
    /tmp/pkgroot/usr/lib/aarch64-linux-gnu/jack/

mkdir -p /tmp/shl/debian
printf 'Source: mod-host-pistomp\n\nPackage: mod-host-pistomp\nArchitecture: arm64\n' > /tmp/shl/debian/control
shlibs=$(cd /tmp/shl && dpkg-shlibdeps -O \
    /tmp/pkgroot/usr/bin/mod-host \
    /tmp/pkgroot/usr/lib/aarch64-linux-gnu/jack/mod-host.so \
    /tmp/pkgroot/usr/lib/aarch64-linux-gnu/jack/fake-input.so \
    /tmp/pkgroot/usr/lib/aarch64-linux-gnu/jack/mod-monitor.so 2>/dev/null |
    sed -n 's/^shlibs:Depends=//p')
if [ -z "$shlibs" ]; then
    echo "container-build.sh: dpkg-shlibdeps returned no dependencies" >&2
    exit 1
fi

installed_size=$(du -sk --exclude=DEBIAN /tmp/pkgroot | cut -f1)
rm -rf /tmp/pkgroot/DEBIAN
mkdir -p /tmp/pkgroot/DEBIAN
cat > /tmp/pkgroot/DEBIAN/control <<EOF
Package: mod-host-pistomp
Version: ${package_version}
Architecture: arm64
Maintainer: pistomp <pistomp@example.com>
Installed-Size: ${installed_size}
Depends: ${shlibs}, liblilv-0-0, libserd-0-0, libfftw3-single3, liblo7, libreadline8, hylia, libzita-convolver4
Conflicts: mod-host
Replaces: mod-host
Provides: mod-host
Section: sound
Priority: optional
Description: MOD Host — LV2 plugin host for JACK (pi-Stomp fork)
 Forked from moddevices/mod-host with the fix/effect-drain-midi branch
 for proper MIDI effect drain on pedalboard changes.
 Local pi-Stomp rebuild: mod-host-cv-fix.patch handles effect_ CV source
 ports before jack_get_property in effects_cv_map so plugin CV mapping no
 longer segfaults mod-host and marks a CV-mapped port's CV source pending
 on external param_set/bypass so the CV loop reasserts the CV source once
 those writes settle; mod-host-cpu-monitor.patch adds the monitor_cpu_load command and
 per-instance cpu_monitor feedback for MOD-UI's CPU monitor endpoint.
Pistomp-Inputs: b388d0034c761406
Pistomp-Source-Commit: b56c25ee2c637906facf841c8225bc1b91b61025
Pistomp-Upstream-Commit: 45abf7a031019b8fb164fc46530e2b871df40cea
EOF

changelog_doc=/tmp/pkgroot/usr/share/doc/mod-host-pistomp/changelog.Debian.gz
zcat "$changelog_doc" > /tmp/changelog.old
{
    printf 'mod-host-pistomp (%s) unstable; urgency=medium\n\n' "$package_version"
    printf '  * Local pi-Stomp rebuild with mod-host-cv-fix.patch: handle effect_ CV\n'
    printf '    source ports in effects_cv_map before the JACK metadata lookup.\n'
    printf '  * Sync cached CV values in mod-host-cv-fix.patch when an external\n'
    printf '    param_set or bypass writes a CV-mapped port, so the CV loop\n'
    printf '    reasserts the cycler outputs together after those writes settle.\n'
    printf '  * Add mod-host-cpu-monitor.patch: monitor_cpu_load command and per-plugin\n'
    printf '    cpu_monitor feedback for MOD-UI CPU load monitoring.\n\n'
    printf ' -- pistomp <pistomp@example.com>  %s\n\n' "$(date -R)"
    cat /tmp/changelog.old
} > /tmp/changelog.new
gzip -9 -n -c /tmp/changelog.new > "$changelog_doc"

(cd /tmp/pkgroot && find . -path ./DEBIAN -prune -o -type f -print |
    sed 's|^\./||' | LC_ALL=C sort | xargs md5sum > /tmp/md5sums)
mv /tmp/md5sums /tmp/pkgroot/DEBIAN/md5sums
chmod 755 /tmp/pkgroot/DEBIAN
chmod 644 /tmp/pkgroot/DEBIAN/control /tmp/pkgroot/DEBIAN/md5sums

dpkg-deb --root-owner-group --build /tmp/pkgroot "/work/build/out/${deb_name}"
dpkg-deb -I "/work/build/out/${deb_name}" control

rm -rf /tmp/bundle
mkdir -p /tmp/bundle/modhost-installer.lv2
cp /work/installer/manifest.ttl /work/installer/modhost-installer.ttl \
    /tmp/bundle/modhost-installer.lv2/
install -m 644 /work/build/out/modhost-installer.so \
    /tmp/bundle/modhost-installer.lv2/modhost-installer.so
sed "s|@DEB@|${deb_name}|" /work/installer/install.sh > /tmp/bundle/modhost-installer.lv2/install.sh
chmod 755 /tmp/bundle/modhost-installer.lv2/install.sh
cp "/work/build/out/${deb_name}" /tmp/bundle/modhost-installer.lv2/
chmod 644 "/tmp/bundle/modhost-installer.lv2/${deb_name}"
tar -czf /work/build/out/modhost-installer.lv2.tar.gz -C /tmp/bundle modhost-installer.lv2
