# Link flow prototype (v7.7-dev, sandbox-tested only)
Machine -> relay: one outbound HTTPS long-poll (clouddesk_link.py). Secret generated locally on first run (0600, state dir; put it on the USB persistence partition). Relay requests carry an Ed25519 signature (base64) over the UTF-8 bytes of id|ts|tool|canonical-JSON(args) (sorted keys, separators "," and ":", ensure_ascii=false) that must verify against the relay public key pinned in /etc/clouddesk/relay-pubkey (empty = link OFF); the machine secret only authenticates the machine to the relay (Bearer); machine rejects bad signature, stale (>120 s), replay, unknown tool. Tools: clouddesk_admin_tools.TOOLS only (no shell). Risky tools use two-step confirmation; network changes auto-revert. On-screen page: /api/link + panel in index.html (fr/ar RTL), red Stop button creates `link-stop`.
Not done: autostart units, relay URL config on the ISO, persistence partition creation, Wi-Fi picker page, local approve/deny buttons, the real relay (/machine route on the OmdaaChat Worker), OmdaaChat-side identity check for the owner's "yes".
Tests: tests/test_link.py (unit), tests/link_e2e.py + tests/mock_relay.py (manual e2e with fake sudo/nmcli).

## Added in this step (untested in a boot)
- /usr/local/bin/clouddesk-link: starts the link only if /etc/clouddesk/relay.conf holds an https URL (empty in the image = link OFF).
- /etc/systemd/user/clouddesk-link.service enabled for the user session; /etc/xdg/autostart/clouddesk-kiosk.desktop opens the status screen at login.
- Persistence (USB only): live-boot reads a partition labelled `persistence` with persistence.conf containing `/home union`. Creating it must be a deliberate, confirmed step on the stick itself; no script here touches any disk.

## Local console (v7.7-dev)
Panel on the loopback page: tool buttons + package/connection forms -> POST /api/tool (allowlisted scoped tools only, bearer token + same-origin), risky tools show a preview and the person at the keyboard confirms (audit source "local"). Message box -> /api/chat -> chat-outbox.jsonl -> link service POSTs /machine/chat; replies come as signed tool="chat" requests into chat-inbox.jsonl. Outgoing chat is sent after the current poll returns (up to ~20 s delay). Offline: buttons only, no AI on the laptop. Tests: test_link.py (LocalConsoleTests), tests/console_e2e.py.
