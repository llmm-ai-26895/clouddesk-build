#!/usr/bin/python3
"""OPT-IN admin MCP (Streamable HTTP, loopback only, bearer token). OFF unless --enable + token file.

Scoped tools only: no arbitrary shell, no root process. Privileged steps go through `sudo -n` and the
owner's sudoers policy. Risky tools (upgrade, install, network change) need a two-step confirmation.
Network changes auto-revert unless network_confirm_health is called. All calls are audited
(file + journald). The tunnel (cloudflared) is NOT started by this program.
"""
from __future__ import annotations
import argparse, hmac, json, os, secrets, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import clouddesk_admin_core as core
from clouddesk_admin_core import audit
import clouddesk_admin_tools as tools

TOKEN_FILE = lambda: core.STATE / "admin-token"

def build_server():
    from mcp.server import MCPServer
    mcp = MCPServer("CloudDesk admin")
    for n, fn in tools.TOOLS.items():
        if n not in tools.LOCAL_ONLY: mcp.tool()(fn)
    return mcp
class BearerGate:
    def __init__(self, app, token: str): self.app, self.token = app, token
    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            got = dict(scope["headers"]).get(b"authorization", b"").decode()
            if not hmac.compare_digest(got, "Bearer " + self.token):
                audit("denied", client=(scope.get("client") or ["?"])[0], path=scope.get("path"))
                await send({"type": "http.response.start", "status": 401, "headers": [(b"content-type", b"text/plain")]})
                await send({"type": "http.response.body", "body": b"unauthorized"}); return
        await self.app(scope, receive, send)

def main(argv=None) -> int:
    p = argparse.ArgumentParser(); p.add_argument("--enable", action="store_true")
    p.add_argument("--init-token", action="store_true"); p.add_argument("--revoke", action="store_true")
    p.add_argument("--port", type=int, default=8766); a = p.parse_args(argv)
    if os.geteuid() == 0: print("Refusing to run as root.", file=sys.stderr); return 2
    core.STATE.mkdir(mode=0o700, parents=True, exist_ok=True); tf = TOKEN_FILE()
    if a.revoke:
        tf.unlink(missing_ok=True); audit("token_revoked"); print("Token revoked."); return 0
    if a.init_token:
        tf.write_text(secrets.token_urlsafe(32)); os.chmod(tf, 0o600); audit("token_created")
        print(f"Token written to {tf} (not printed)."); return 0
    if not a.enable or not tf.exists(): print("Disabled: need --enable and a token file.", file=sys.stderr); return 2
    import uvicorn
    audit("start", port=a.port)
    uvicorn.run(BearerGate(build_server().streamable_http_app(), tf.read_text().strip()), host="127.0.0.1", port=a.port, log_level="warning")
    return 0
if __name__ == "__main__": raise SystemExit(main())
