#!/bin/sh
set -eu
# Build an ISO only. This script never writes to removable media or a laptop disk.
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PROFILE=${PROFILE:-standard}
case "$PROFILE" in standard|lean) ;; *) echo "PROFILE must be standard or lean." >&2; exit 2 ;; esac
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
mkdir -p "$WORK/config/package-lists"
find "$WORK/config/package-lists" -type f -name '*.list.chroot' -delete
cp "$ROOT/profiles/$PROFILE.list.chroot" "$WORK/config/package-lists/clouddesk.list.chroot"
# Zip/CI copies can drop exec bits: restore them for hooks and the launcher.
find "$WORK/config/hooks" -type f -exec chmod +x {} + 2>/dev/null || true
chmod +x "$WORK/config/includes.chroot/usr/local/bin/clouddesk-agent" 2>/dev/null || true
cd "$WORK"
# Flags below were needed on a stock Ubuntu runner (observed CI failures, 6 Dec 2026):
#  --mode debian + deb.debian.org mirrors (Ubuntu host defaults to Ubuntu mirrors);
#  --security false (legacy "trixie/updates" suite returns 404);
#  --initsystem systemd (host live-build picked live-config-sysvinit, conflicts with systemd-sysv);
#  --firmware-chroot false (Contents-amd64.gz 404; firmware-* packages come from the package lists).
DEB_MIRROR=${DEB_MIRROR:-http://deb.debian.org/debian/}
lb config --mode debian --initsystem systemd --parent-mirror-bootstrap "$DEB_MIRROR" --mirror-bootstrap "$DEB_MIRROR" --parent-mirror-chroot "$DEB_MIRROR" --mirror-chroot "$DEB_MIRROR" --parent-mirror-binary "$DEB_MIRROR" --mirror-binary "$DEB_MIRROR" --security false --firmware-chroot false --distribution trixie --architectures amd64 --archive-areas "main contrib non-free non-free-firmware" --bootappend-live "boot=live components quiet username=user hostname=clouddesk locales=${CLOUDDESK_LOCALE:-ar_SA.UTF-8} keyboard-layouts=${CLOUDDESK_KEYMAPS:-us,ca,fr,ara} keyboard-options=grp:alt_shift_toggle"
lb build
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
