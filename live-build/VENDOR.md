# Vendored components (reviewed copies, pinned by hash)

## qrcode 8.2 (pure Python, MIT) -> config/includes.chroot/usr/lib/python3/dist-packages/qrcode/
- Why: the panel phone-pairing QR needs it; the Debian package set is not pinned, so the reviewed code is vendored instead (cyber build-2 condition).
- Source: PyPI wheel qrcode-8.2-py3-none-any.whl
- Wheel sha256 (verified against the PyPI JSON API at vendor time): 16e64e0716c14960108e85d853062c9e8bba5ca8252c0b4d0231b9df4060ff4f
- Per-file hashes: vendor-qrcode.sha256 (paths relative to dist-packages/). build-iso.sh re-verifies this manifest and fails the build on any drift.
- Upgrade: download the new wheel, check its hash against PyPI, review the diff, refresh the manifest, state the review in the commit message.
