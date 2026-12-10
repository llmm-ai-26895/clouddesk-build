#!/bin/sh
set -eu
# Build an ISO only. This script never writes to removable media or a laptop disk.
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PROFILE=${PROFILE:-standard}
case "$PROFILE" in standard|lean|slim) ;; *) echo "PROFILE must be standard, lean or slim." >&2; exit 2 ;; esac
if [ "$(id -u)" -ne 0 ]; then echo "Run as root on a Debian-compatible build host." >&2; exit 2; fi
if ! command -v lb >/dev/null 2>&1; then echo "live-build (lb) is not installed." >&2; exit 2; fi
if ! command -v sha256sum >/dev/null 2>&1; then echo "sha256sum is required." >&2; exit 2; fi
WORK=$(mktemp -d "${TMPDIR:-/tmp}/clouddesk-live-${PROFILE}.XXXXXX")
cleanup() { rm -rf -- "$WORK"; }
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
cp -a "$ROOT/config" "$WORK/config"
# Vendored qrcode is pinned by hash (see VENDOR.md): any drift fails the build here.
( cd "$WORK/config/includes.chroot/usr/lib/python3/dist-packages" && sha256sum -c "$ROOT/vendor-qrcode.sha256" >/dev/null )
# Signed relay directory (public values only): the build date is the clock floor (a session clock before it is refused), directory-url and the offline ROOT PUBLIC key
# are copied when present. No private key is ever read here; without directory-root the "Activer" button reports "not configured" and does nothing.
CD="$WORK/config/includes.chroot/etc/clouddesk"; mkdir -p "$CD"
date -u +%s > "$CD/build-epoch"
for f in directory-url directory-root; do [ -s "$ROOT/$f" ] && cp "$ROOT/$f" "$CD/$f"; done
mkdir -p "$WORK/config/package-lists"
find "$WORK/config/package-lists" -type f -name '*.list.chroot' -delete
cp "$ROOT/profiles/$PROFILE.list.chroot" "$WORK/config/package-lists/clouddesk.list.chroot"
# Zip/CI copies can drop exec bits: restore them for hooks and the launcher.
find "$WORK/config/hooks" -type f -exec chmod +x {} + 2>/dev/null || true
chmod +x "$WORK"/config/includes.chroot/usr/local/bin/* 2>/dev/null || true
chmod +x "$WORK"/config/includes.chroot/usr/local/lib/clouddesk/clouddesk_*.py 2>/dev/null || true
# zip drops symlinks: recreate the enabled link unit as a real symlink
UW="$WORK/config/includes.chroot/etc/systemd/user/default.target.wants"
SW="$WORK/config/includes.chroot/etc/systemd/system/multi-user.target.wants"; mkdir -p "$SW"; rm -f "$SW/clouddesk-link.service"; ln -s ../clouddesk-link.service "$SW/clouddesk-link.service"
rm -f "$SW/clouddesk-session-guard.service"; ln -s ../clouddesk-session-guard.service "$SW/clouddesk-session-guard.service"
rm -f "$SW/clouddesk-powerkey.service"; ln -s ../clouddesk-powerkey.service "$SW/clouddesk-powerkey.service"
rm -f "$SW/clouddesk-update-boot.service"; ln -s ../clouddesk-update-boot.service "$SW/clouddesk-update-boot.service"
rm -f "$SW/clouddesk-changeset-boot.service"; ln -s ../clouddesk-changeset-boot.service "$SW/clouddesk-changeset-boot.service"
rm -f "$SW/clouddesk-netwatch.service"; ln -s ../clouddesk-netwatch.service "$SW/clouddesk-netwatch.service"
rm -f "$SW/clouddesk-media-init.service"; ln -s ../clouddesk-media-init.service "$SW/clouddesk-media-init.service"
rm -f "$SW/clouddesk-autoactivate.service"; ln -s ../clouddesk-autoactivate.service "$SW/clouddesk-autoactivate.service"
rm -f "$SW/clouddesk-linkwatch.service"; ln -s ../clouddesk-linkwatch.service "$SW/clouddesk-linkwatch.service"
rm -f "$SW/clouddesk-sharemount.service"; ln -s ../clouddesk-sharemount.service "$SW/clouddesk-sharemount.service"
rm -f "$SW/clouddesk-rescue.service"; ln -s ../clouddesk-rescue.service "$SW/clouddesk-rescue.service"
mkdir -p "$UW"
if [ -f "$WORK/config/includes.chroot/etc/systemd/user/clouddesk-nolock.service" ]; then rm -f "$UW/clouddesk-nolock.service"; ln -s ../clouddesk-nolock.service "$UW/clouddesk-nolock.service"; fi
cd "$WORK"
# Build target: a Debian trixie host/container (CI uses debian:trixie), where security repo and firmware detection work.
# On a stock Ubuntu host set LEGACY_HOST_FLAGS="--security false --firmware-chroot false"
# (legacy "trixie/updates" suite and Contents-amd64.gz return 404 there; firmware-* come from the package lists).
LEGACY_HOST_FLAGS=${LEGACY_HOST_FLAGS:-}
# slim = same desktop without apt Recommends (they pull ~2.3 GB) and without live-build auto firmware (it installs firmware-linux = 854 MB incl. server/GPU blobs); Wi-Fi/BT firmware is listed explicitly in profiles/slim.list.chroot.
if [ "$PROFILE" = slim ]; then LEGACY_HOST_FLAGS="$LEGACY_HOST_FLAGS --apt-recommends false --firmware-chroot false"; fi
DEB_MIRROR=${DEB_MIRROR:-http://deb.debian.org/debian/}
lb config --mode debian --mirror-bootstrap "$DEB_MIRROR" --mirror-chroot "$DEB_MIRROR" --mirror-binary "$DEB_MIRROR" $LEGACY_HOST_FLAGS --initsystem systemd --distribution trixie --architectures amd64 --archive-areas "main contrib non-free non-free-firmware" --bootappend-live "boot=live components persistence quiet username=user hostname=clouddesk locales=${CLOUDDESK_LOCALE:-fr_CA.UTF-8} keyboard-layouts=${CLOUDDESK_KEYMAPS:-us,ca,fr,ara} keyboard-options=grp:alt_shift_toggle"
lb build
# post-build proof inside the chroot (printed in the CI log)
echo "== chroot check"; ls -l chroot/etc/systemd/user/default.target.wants/ chroot/usr/local/bin/clouddesk-link chroot/usr/local/bin/clouddesk-agent chroot/usr/local/lib/clouddesk/ 2>&1 | head -30
test -L chroot/etc/systemd/system/multi-user.target.wants/clouddesk-link.service || { echo "link service symlink missing" >&2; exit 1; }
test -L chroot/etc/systemd/system/multi-user.target.wants/clouddesk-session-guard.service || { echo "session guard symlink missing" >&2; exit 1; }
test -L chroot/etc/systemd/system/multi-user.target.wants/clouddesk-powerkey.service || { echo "powerkey service symlink missing" >&2; exit 1; }
test -L chroot/etc/systemd/system/multi-user.target.wants/clouddesk-update-boot.service || { echo "update-boot service symlink missing" >&2; exit 1; }
test -L chroot/etc/systemd/user/default.target.wants/clouddesk-nolock.service || { echo "nolock service symlink missing" >&2; exit 1; }
test -x chroot/usr/local/bin/clouddesk-link || { echo "clouddesk-link not executable" >&2; exit 1; }
test -L chroot/etc/systemd/system/multi-user.target.wants/clouddesk-linkwatch.service || { echo "linkwatch symlink missing" >&2; exit 1; }
test -x chroot/usr/local/bin/clouddesk-linkwatch || { echo "clouddesk-linkwatch not executable" >&2; exit 1; }
test -L chroot/etc/systemd/system/multi-user.target.wants/clouddesk-sharemount.service || { echo "sharemount symlink missing" >&2; exit 1; }
test -x chroot/usr/local/bin/clouddesk-sharemount || { echo "clouddesk-sharemount not executable" >&2; exit 1; }
test -L chroot/etc/systemd/system/multi-user.target.wants/clouddesk-rescue.service || { echo "rescue symlink missing" >&2; exit 1; }
test -f chroot/usr/local/lib/clouddesk/clouddesk_rescue.py || { echo "clouddesk_rescue.py missing" >&2; exit 1; }
test -x chroot/usr/sbin/mkfs.exfat -o -x chroot/sbin/mkfs.exfat || { echo "mkfs.exfat missing from chroot (exfatprogs)" >&2; exit 1; }
ISO="$WORK/live-image-amd64.hybrid.iso"
if [ ! -s "$ISO" ]; then echo "Expected ISO not found; inspect live-build output." >&2; exit 1; fi
OUT="$ROOT/live-image-amd64-${PROFILE}.hybrid.iso"
cp -- "$ISO" "$OUT"
(
    cd "$ROOT"
    ISO_NAME=$(basename -- "$OUT")
    sha256sum "$ISO_NAME" > "$ISO_NAME.sha256"
)
echo "ISO built: $OUT"
