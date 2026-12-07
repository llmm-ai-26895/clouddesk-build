# Signed relay directory (how the image finds the team relay)

The public image holds no relay address. "Activer" reads a signed file and checks the relay itself before anything else happens.

## Chain of trust
1. ROOT key (Ed25519, offline). Only its PUBLIC half is in the image (`/etc/clouddesk/directory-root`, copied from `live-build/directory-root` at build). The private half never touches CI, the repo, chat or this machine's disk outside the ceremony; it lives in the vault only.
2. SIGNING key (Ed25519, short-lived, at most 90 days). The root signs a certificate for it (`directory_sign.py cert`).
3. DIRECTORY file (`directory.json` in the public repo, raw HTTPS): payload `{v, relay_url, seq, issued_at, expires_at, min_client_version}` signed by the signing key, together with the certificate.
4. The client (`clouddesk_directory.py`) checks both signatures, a lifetime of at most 48 h, a clock not before the image build date (`/etc/clouddesk/build-epoch`), a seq that never goes backwards, a strict https URL, and the version floor. No redirects, size cap, one pinned URL.
5. The relay then proves it holds the pinned relay key by signing a random nonce (`/machine/hello`) BEFORE the machine sends anything. Only then is `relay.conf` written (URL only, 0600).

## Operations
- The file must be re-signed at least every 48 h (24 h recommended). Someone or something must hold the SIGNING key online for that: either the person re-signs by hand, or a scheduled job holds the short-lived signing key as a secret. The ROOT key is never that secret. This is a decision for the owner and cyber; nothing is automated yet.
- Rotation: create a new signing key, certify it with the root, publish the next directory with the new cert. Old images accept it because they pin only the root. Retire the old signing key by letting its `not_after` pass.
- Leak of a signing key: stop signing with it, certify a new one, and publish a directory with a higher seq. Clients keep working. A leaked signing key cannot move a machine to an attacker relay for long (cert expiry, 48 h file) and such a relay would fail the hello check anyway.
- Loss or leak of the ROOT key: needs a new image (new pinned root). This is why the ceremony is offline and needs cyber's sign-off before it is scheduled.
- `min_client_version` is the kill-switch for old clients; `seq` rollbacks are refused.

## Commands (offline machine)
    python3 live-build/tools/directory_sign.py gen-key --out root.key        # prints the root PUBLIC key; put it in live-build/directory-root
    python3 live-build/tools/directory_sign.py gen-key --out signer.key
    python3 live-build/tools/directory_sign.py cert --root root.key --signer-pub <pub> --kid k1 --days 30 --out cert.json
    python3 live-build/tools/directory_sign.py sign --signer signer.key --cert cert.json --root-pub <rootpub> --relay-url https://... --seq N --hours 24 --out directory.json
Key files must be 0600, are never overwritten, and are never printed. `sign` verifies its own output with the client code before writing it.

## Daily re-sign (from the team sandbox, `live-build/tools/resign_from_sandbox.sh`)
- There is NO CI job and NO CI secret for signing (the workflow was removed 2026-12-08). The short-lived SIGNING key lives in the team vault; once a day the sandbox copies it to a 0600 file, the script copies it to tmpfs (/dev/shm), signs (`--seq auto --hours 47`), verifies the result exactly as a client would BEFORE committing, pushes `directory.json` with the repo token, and shreds the key on any exit. It fails closed: any error means nothing is pushed.
- The 30-day certificate is public (`live-build/directory-cert.json`). The ROOT key is never in the sandbox: renewing the certificate (about 2027-01-06) needs the root key and the owner.
- Client side: a directory is valid 47 h; a client keeps its last good one until it expires; after that Activer fails closed. An activated machine keeps its relay.conf.
- Blast radius if the signing key leaks: an attacker can sign a directory pointing to THEIR URL until the cert expires or a higher seq is published; such a relay cannot pass the hello check (no pinned relay key).
