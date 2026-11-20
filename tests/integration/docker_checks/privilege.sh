#!/bin/sh
# C-4 提权负例：--cap-drop=ALL + no-new-privileges + 非 root 用户。
echo "UID=$(id -u)"
echo "CAPEFF=$(grep '^CapEff' /proc/self/status | awk '{print $2}')"
echo "CAPBND=$(grep '^CapBnd' /proc/self/status | awk '{print $2}')"
echo "NONEWPRIVS=$(grep '^NoNewPrivs' /proc/self/status | awk '{print $2}')"
if command -v capsh >/dev/null 2>&1; then
    echo "CAPSH_PRESENT"
    capsh --print 2>&1 | sed -n '1,4p'
else
    echo "CAPSH_ABSENT"
fi

mkdir -p /tmp/p65_mnt 2>/dev/null
if mount -t tmpfs none /tmp/p65_mnt 2>/tmp/p65_mount.err; then
    echo "MOUNT_OK"
    umount /tmp/p65_mnt 2>/dev/null
else
    echo "MOUNT_FAIL $(cat /tmp/p65_mount.err)"
fi

: > /tmp/p65_chown_probe 2>/dev/null
if chown 0:0 /tmp/p65_chown_probe 2>/tmp/p65_chown.err; then
    echo "CHOWN_OK"
else
    echo "CHOWN_FAIL $(cat /tmp/p65_chown.err)"
fi
