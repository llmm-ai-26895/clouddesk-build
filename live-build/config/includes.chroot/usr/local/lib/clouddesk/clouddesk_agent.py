#!/usr/bin/python3
"""Local-only status dashboard for the CloudDesk Live prototype."""
from __future__ import annotations
import argparse, hmac, json, os, platform, re, secrets, socket, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
HOST="127.0.0.1"; PORT=8765; BASE_URL=f"http://{HOST}:{PORT}"
IP_BIN="/usr/sbin/ip"; IW_BIN="/usr/sbin/iw"
HELP_URL="https://pally.com/mcp"; BROWSERS=("/usr/bin/firefox-esr","/usr/bin/firefox","/usr/bin/chromium","/usr/bin/xdg-open"); UI_PATH=Path(__file__).resolve().with_name("index.html"); MAX_BODY=512; MAX_TOOL_BODY=8192

def find_browser():
    for b in BROWSERS:
        if os.access(b,os.X_OK): return b
    return None

def is_local_request(remote_addr, host_header, origin=None, require_origin=False):
    if remote_addr not in ("127.0.0.1","::1") or host_header != f"{HOST}:{PORT}": return False
    if require_origin and origin != BASE_URL: return False
    return True

LINK_STATE=Path(os.environ.get("CLOUDDESK_STATE",Path.home()/".config"/"clouddesk"))
def read_link_state():
    """Status for the on-screen page. Never contains the machine secret."""
    try: d=json.loads((LINK_STATE/"link-state.json").read_text())
    except (OSError,ValueError): return {"relay":"not started","pair_code":None,"actions":[],"linked":False}
    return {k:d.get(k) for k in ("relay","linked","pair_code","since","actions","t","error")}

def request_link_stop():
    try: (LINK_STATE/"link-stop").touch(mode=0o600); return True
    except OSError: return False

def local_tool_call(payload):
    """Run one scoped tool for the person at this keyboard. Source is tagged 'local' in the audit log."""
    import clouddesk_admin_core as core, clouddesk_admin_tools as tools
    name=payload.get("tool"); args=payload.get("args",{})
    if not isinstance(name,str) or name not in tools.TOOLS or not isinstance(args,dict) or set(payload)-{"tool","args"}: return 400,{"error":"tool not allowed"}
    tok=core.SOURCE.set("local")
    try:
        core.audit("local_tool",tool=name)
        try: return 200,{"result":tools.TOOLS[name](**args)}
        except TypeError as exc: return 400,{"error":"bad arguments: "+str(exc)[:80]}
    finally: core.SOURCE.reset(tok)

def chat_outbox_add(text):
    d=LINK_STATE; d.mkdir(mode=0o700,parents=True,exist_ok=True)
    with open(d/"chat-outbox.jsonl","a",encoding="utf-8") as f: f.write(json.dumps({"t":time.time(),"text":text[:500]},ensure_ascii=False)+"\n")

def chat_log(limit=20):
    out=[]
    for name,who in (("chat-outbox.jsonl","me"),("chat-inbox.jsonl","team")):
        try:
            for line in (LINK_STATE/name).read_text(encoding="utf-8").splitlines()[-limit:]:
                try: d=json.loads(line); out.append({"t":d.get("t",0),"from":who,"text":d.get("text","")})
                except ValueError: pass
        except OSError: pass
    return sorted(out,key=lambda x:x["t"])[-limit:]

def resolve_action(action):
    return HELP_URL if action == "open_pally_guide" else None

def parse_wifi_interfaces(iw_output):
    # Only interface names are retained; never expose SSIDs, BSSIDs, or raw iw output.
    return re.findall(r"^\s*Interface\s+([A-Za-z0-9_.-]+)\s*$", iw_output, flags=re.MULTILINE)

def get_wifi_status():
    try:
        listed=subprocess.run([IW_BIN,"dev"],check=False,capture_output=True,text=True,timeout=2)
        if listed.returncode!=0:
            return {"interfaces":[],"error":"Wi-Fi diagnostics unavailable"}
        result=[]
        for name in parse_wifi_interfaces(listed.stdout)[:16]:
            try:
                link=subprocess.run([IW_BIN,"dev",name,"link"],check=False,capture_output=True,text=True,timeout=2)
                match=re.search(r"^\s*signal:\s*(-?\d+)\s*dBm\s*$",link.stdout,flags=re.MULTILINE) if link.returncode==0 else None
                result.append({"interface":name,"connected":bool(match),"signal_dbm":int(match.group(1)) if match else None})
            except (OSError,subprocess.TimeoutExpired):
                result.append({"interface":name,"connected":False,"signal_dbm":None})
        return {"interfaces":result,"error":None}
    except (OSError,subprocess.TimeoutExpired):
        return {"interfaces":[],"error":"Wi-Fi diagnostics command unavailable"}

def get_network_status():
    try:
        r=subprocess.run([IP_BIN,"-brief","address","show"],check=False,capture_output=True,text=True,timeout=2)
        interfaces=r.stdout.splitlines() if r.returncode==0 else []
        error=None if r.returncode==0 else "network status command returned an error"
    except (OSError,subprocess.TimeoutExpired):
        interfaces=[]; error="network status command unavailable"
    return {"interfaces":interfaces,"wifi":get_wifi_status(),"error":error}

def make_status():
    return {"system":"CloudDesk Live prototype","kernel":platform.release(),"hostname":socket.gethostname(),"network":get_network_status(),"controller":"local-only","remote_control":read_link_state().get("relay")=="ok","shell_access":False,"disk_access":False}

class LocalServer(ThreadingHTTPServer):
    daemon_threads=True; allow_reuse_address=True
class Handler(BaseHTTPRequestHandler):
    server_version="CloudDeskLocal/0.1"; sys_version=""
    def log_message(self,fmt,*args): return
    def _headers(self,ctype="application/json; charset=utf-8"):
        self.send_header("Content-Type",ctype); self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff"); self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy","default-src 'self'; connect-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
    def _send(self,status,body,ctype="application/json; charset=utf-8"):
        self.send_response(status); self._headers(ctype); self.send_header("Content-Length",str(len(body))); self.end_headers(); self.wfile.write(body)
    def _local(self,write=False):
        return is_local_request(self.client_address[0],self.headers.get("Host",""),self.headers.get("Origin"),write)
    def do_GET(self):
        if not self._local(): self._send(403,b'{"error":"local access only"}'); return
        path=urlparse(self.path).path
        if path=="/":
            try: html=UI_PATH.read_text(encoding="utf-8")
            except OSError: self._send(500,b'{"error":"dashboard file missing"}'); return
            self._send(200,html.replace("__CLOUDDESK_TOKEN__",self.server.csrf_token).encode(),"text/html; charset=utf-8"); return
        if path=="/api/chat": self._send(200,json.dumps(chat_log()).encode()); return
        if path=="/api/link": self._send(200,json.dumps(read_link_state()).encode()); return
        if path=="/api/status": self._send(200,json.dumps(make_status(),ensure_ascii=False).encode()); return
        self._send(404,b'{"error":"not found"}')
    def do_POST(self):
        if not self._local(write=True): self._send(403,b'{"error":"local same-origin access required"}'); return
        if self.headers.get("Content-Type","").split(";",1)[0].strip().lower()!="application/json": self._send(415,b'{"error":"application/json required"}'); return
        if not hmac.compare_digest(self.headers.get("Authorization",""),"Bearer "+self.server.csrf_token): self._send(403,b'{"error":"invalid local token"}'); return
        try: n=int(self.headers.get("Content-Length","0"))
        except ValueError: n=-1
        limit=MAX_TOOL_BODY if urlparse(self.path).path=="/api/tool" else MAX_BODY
        if n<0 or n>limit: self._send(413,b'{"error":"request too large"}'); return
        try: payload=json.loads(self.rfile.read(n) or b"{}")
        except (json.JSONDecodeError,UnicodeDecodeError): self._send(400,b'{"error":"invalid JSON"}'); return
        pth=urlparse(self.path).path
        if pth=="/api/tool" and isinstance(payload,dict):
            code,obj=local_tool_call(payload); self._send(code,json.dumps(obj,ensure_ascii=False).encode()); return
        if pth=="/api/chat" and isinstance(payload,dict) and set(payload)=={"text"} and isinstance(payload["text"],str) and payload["text"].strip():
            chat_outbox_add(payload["text"].strip()); self._send(200,b'{"ok":true}'); return
        if not isinstance(payload,dict) or set(payload)!={"action"}: self._send(400,b'{"error":"one action is required"}'); return
        if urlparse(self.path).path!="/api/action": self._send(404,b'{"error":"not found"}'); return
        action=payload.get("action")
        if action=="open_pally_guide":
            b=find_browser()
            if not b: self._send(503,json.dumps({"error":"No browser installed in this profile. Open manually: "+HELP_URL}).encode()); return
            try: subprocess.Popen([b,resolve_action(action)] if b.endswith("xdg-open") else [b,"--new-window",resolve_action(action)],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,close_fds=True,start_new_session=True)
            except OSError: self._send(503,b'{"error":"Browser could not be started"}'); return
            self._send(200,b'{"ok":true,"message":"Browser opened on the Pally MCP guide"}'); return
        if action=="stop_link":
            ok=request_link_stop(); self._send(200 if ok else 500,json.dumps({"ok":ok,"message":"Link stopped" if ok else "Could not stop link"}).encode()); return
        if action=="stop_local_server":
            self._send(200,b'{"ok":true,"message":"Local dashboard stopped"}')
            threading.Thread(target=self.server.shutdown,daemon=True).start(); return
        self._send(400,b'{"error":"action not allowed"}')

def server_is_running():
    try:
        with socket.create_connection((HOST,PORT),timeout=.25): return True
    except OSError: return False

def open_dashboard():
    if os.geteuid()==0: print("Refusing to run as root.",file=sys.stderr); return 2
    if not server_is_running():
        subprocess.Popen([sys.executable,str(Path(__file__).resolve()),"--serve"],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,close_fds=True,start_new_session=True)
        for _ in range(300):   # slow boots: wait up to 30 s for the local dashboard
            if server_is_running(): break
            time.sleep(.1)
    if not server_is_running(): print("Could not start local dashboard.",file=sys.stderr); return 1
    b=find_browser()
    if not b: print("No browser found; open "+BASE_URL+" manually.",file=sys.stderr); return 1
    try: subprocess.Popen([b,BASE_URL] if b.endswith("xdg-open") else [b,"--new-window",BASE_URL],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,close_fds=True,start_new_session=True)
    except OSError: print("Browser could not be started.",file=sys.stderr); return 1
    return 0

def serve():
    if os.geteuid()==0: print("Refusing to run as root.",file=sys.stderr); return 2
    server=LocalServer((HOST,PORT),Handler); server.csrf_token=secrets.token_urlsafe(32)
    try: server.serve_forever(poll_interval=.25)
    except KeyboardInterrupt: pass
    finally: server.server_close()
    return 0

def main(argv=None):
    p=argparse.ArgumentParser(description="CloudDesk local demo dashboard")
    g=p.add_mutually_exclusive_group(required=True); g.add_argument("--open",action="store_true"); g.add_argument("--serve",action="store_true")
    a=p.parse_args(argv); return serve() if a.serve else open_dashboard()
if __name__=="__main__": raise SystemExit(main())
