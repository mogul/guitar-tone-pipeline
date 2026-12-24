#!/bin/sh
# One-shot installer for the patched mod-host-pistomp package.
set -x
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
exec > /home/pistomp/data/user-files/modhost-cvfix-install.log 2>&1

BUNDLE=/home/pistomp/.lv2/modhost-installer.lv2
DEB="$BUNDLE/@DEB@"

echo "start $(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo "package-before $(dpkg-query -W -f='${Version}' mod-host-pistomp 2>&1)"
dpkg -i "$DEB"
echo "dpkg-exit $?"
echo "package-after $(dpkg-query -W -f='${Version}' mod-host-pistomp 2>&1)"
sha256sum /usr/bin/mod-host

# Pi-Stomp has no MOD HMI hardware and does not ship hmi-reset. MOD-UI runs
# hmi-reset before its reboot command; without it the POST returns HTTP 500 and
# never schedules the reboot. The shim queues the reboot with sudo, since
# /sbin/reboot is systemctl and mod-ui runs as the unprivileged pistomp user.
if [ -e /usr/bin/hmi-reset ]; then
    echo "hmi-reset already exists: $(sha256sum /usr/bin/hmi-reset)"
else
    cat > /usr/bin/hmi-reset <<'SHIM'
#!/bin/sh
# MOD-UI calls hmi-reset before rebooting; this Pi-Stomp has no HMI processor,
# so use the call to queue the reboot with the privileges MOD-UI lacks.
exec sudo -n systemctl reboot --no-block
SHIM
    chmod 755 /usr/bin/hmi-reset
    echo "installed hmi-reset shim"
fi
echo "hmi-reset $(sha256sum /usr/bin/hmi-reset)"

# Remove the one-shot installer bundle before mod-ui rescans on restart.
rm -rf "$BUNDLE"
sleep 1

# mod-ui Requires=mod-host, so restarting mod-host also stops mod-ui. Stop
# mod-ui first and start it again only after mod-host is up: restarting
# mod-ui while its ExecStartPost is still waiting for port 80 kills the start
# job and trips OnFailure=pistomp-recovery.
systemctl stop mod-ui.service
systemctl restart mod-host.service
i=0
while [ $i -lt 30 ]; do
    systemctl is-active --quiet mod-host.service && break
    sleep 1
    i=$((i + 1))
done
echo "mod-host $(systemctl is-active mod-host.service 2>&1)"

systemctl start mod-ui.service
echo "mod-ui $(systemctl is-active mod-ui.service 2>&1)"
echo "done $(date -u +%Y-%m-%dT%H:%M:%SZ)"
