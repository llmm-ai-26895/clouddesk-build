#!/bin/sh
# Post-build check of the finished image: the live user must be creatable and logged in automatically.
# usage: verify-image.sh <package-list-file> <rootfs-dir>   (CI: /tmp/fs.packages and live-build/chroot)
# Regression for the slim image that booted to the login screen: user-setup and sudo were not installed (apt Recommends off).
set -eu
PK=${1:?package list}; R=${2:?rootfs dir}; HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
fail() { echo "verify-image: FAIL: $*" >&2; exit 1; }
for p in user-setup sudo live-config live-boot lightdm lightdm-gtk-greeter xfce4-session xfce4-terminal task-xfce-desktop network-manager wpasupplicant firefox-esr ntfs-3g xdg-utils sensible-utils python3-cryptography; do
    awk -v p="$p" '{ if ($1 == p) f = 1 } END { exit !f }' "$PK" || fail "package $p is not in the image"
done
USER=$(sed -n 's/.*bootappend-live "[^"]*username=\([A-Za-z0-9_-]*\).*/\1/p' "$HERE/build-iso.sh" | head -n1)
[ -n "$USER" ] || fail "no username= on the boot command line in build-iso.sh"
C="$R/etc/lightdm/lightdm.conf.d/50-clouddesk-autologin.conf"
[ -f "$C" ] || fail "autologin drop-in missing"
grep -qx "autologin-user=$USER" "$C" || fail "autologin-user is not $USER"
grep -qx "autologin-user-timeout=0" "$C" || fail "autologin timeout is not 0"
S=$(sed -n 's/^autologin-session=//p' "$C" | head -n1)
[ -n "$S" ] && [ -f "$R/usr/share/xsessions/$S.desktop" ] || fail "autologin session $S has no xsessions file"
[ -f "$R/usr/lib/user-setup/user-setup-apply" ] || fail "user-setup-apply missing"
[ -f "$R/usr/lib/live/config/0030-user-setup" ] || fail "live-config user hook missing"
[ -f "$R/etc/sudoers" ] || fail "sudo is not installed (no /etc/sudoers)"
grep -q "NOPASSWD" "$R/usr/lib/live/config/0040-sudo" || fail "live-config sudo hook missing"
echo "verify-image: OK (user $USER, autologin session $S, user-setup and sudo present)"
