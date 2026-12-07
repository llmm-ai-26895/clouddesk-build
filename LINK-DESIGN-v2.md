# CloudDesk link v2: one click, auto-reconnect, tools installed by the team

## What exists today (read from the repo, commit 8548790, and worker v24machine/v25)
- Outbound-only long-poll link with Ed25519-signed commands, replay and 120 s freshness checks, scoped tools only (no shell), audit log, red Stop button.
- Pairing: the machine shows a 6-digit code, the owner approves in OmdaaChat (device-only decide).
- Gaps that stop it being "smooth", all verified in the files:
  1. Link is OFF in the image: /etc/clouddesk/relay.conf and relay-pubkey are empty, and v24machine (the /machine routes) runs on staging only; prod still runs v23wake.
  2. Identity (machine id + secret) is created in ~/.config/clouddesk; on a live USB without persistence it is lost at every reboot, so he would have to pair again each time.
  3. Reconnect is a bare 2 s retry loop, started by a user unit with no restart policy and no wait for network.
  4. apt_install needs a person at the keyboard to confirm each time (two-step confirmation, 5 min TTL), and it never runs apt-get update; a live image has no package lists, so installs fail.
  5. No pip/npm path. Panel shows only the last 5 tool names, not results.

## Design (all changes are small; nothing opens an inbound port)
A. Auto-start and auto-reconnect
- Bake the relay URL and the relay PUBLIC key into the image (public values, no secret). Link starts at login via systemd --user with Restart=always, After=NetworkManager.service only (updated: no wait for the network, the link retries), and exponential backoff 2 s to 60 s with jitter; instant retry when NetworkManager reports a new connection (nmcli monitor). Status line in the panel: "Connecté / En attente du réseau / Hors ligne depuis X".
- Panel autostarts (already) and shows a single big state, no code unless pairing is needed.
B. Pairing without juggling codes
- First boot only: machine registers itself; the owner's OmdaaChat app gets a card "Ordinateur CloudDesk veut se lier. Code 482913 (le même est sur l'écran du PC). Accepter ?" and one tap on the existing device-only decide links it. He never types or tells a code. After that the machine secret authenticates it; reboots do not pair again.
- Keep the identity across reboots: store it on the persistence area when present. The panel gets one button "Activer la sauvegarde sur la clé" that opens the signed clouddesk-persistence in a terminal (already built, both Rufus FAT32 and DD layouts). Without persistence, pairing is repeated per boot (honestly shown in the panel).
C. Tools installed by the team on demand, no per-install click
- New local-only "Autonomie" switch in the panel (same protections as the Wi-Fi endpoint: loopback, same-origin, page token; NOT a remote tool, so the team cannot turn it on). States: Off (today's behaviour), "Cette session" (default when on, expires at reboot or after 8 h), "Toujours" (stored on persistence). Red Stop button turns it off and stops the link.
- When on, the link auto-confirms only these tools, nothing else: apt_install (Debian archive only, fixed sources, package-name regex, --no-install-recommends, size cap e.g. 1.5 GB per request and free-space check, deny list for kernel, bootloader, firmware, openssh-server, network daemons, sudo/polkit, apt itself), pip_install and npm_install into a per-user virtualenv/prefix in the workspace (no root), and rollback_last_package_change. Still confirm on the keyboard: apt_upgrade, network_change, anything not on the list.
- apt_install runs apt-get update once per session first (fix for gap 4). RAM note: on a live USB without persistence, installs live in RAM; the tool refuses when free RAM/disk is too low and tells the team why.
- No secrets: logs hold tool name, package names, exit code, never args that look like tokens; the machine secret and signing keys never appear in audit, panel or chat.
D. Results visible in the panel
- "Activité de l'équipe" list of the last 20 actions from the audit log: time, tool, packages, OK/échec and a one-line reason; includes "installé: x, y" and "annulé". Also a one-click "Annuler la dernière installation" (rollback) on the panel.
E. Security properties kept
- Outbound HTTPS only, no listening port beyond loopback; signature + freshness + replay checks unchanged; scoped tools, no shell; autonomy is local opt-in, session-scoped by default, revocable by the Stop button; every action audited and shown; cyber reviews each diff before build.

## What needs worker/relay work (cyber + deploy approval, separate from the ISO)
- Deploy v24machine/v25 to prod with MACHINE_SIGN_KEY (held decision, not mine to do) and a "pending machine" card with approve in the app (small addition to propose/list/decide).
## Order of work (each after cyber signature)
1. Image config: relay URL + pubkey, systemd restart/backoff/online wait, activity list, apt update fix (ISO-side, no worker).
2. Autonomie switch + auto-confirm allowlist + pip/npm + rollback button.
3. App-side one-tap approve (worker) once main/cyber approve the prod machine deploy.
