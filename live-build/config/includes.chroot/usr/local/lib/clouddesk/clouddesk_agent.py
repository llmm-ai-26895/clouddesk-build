#!/usr/bin/python3
"""Local-only status dashboard for the CloudDesk Live prototype."""
from __future__ import annotations
import argparse, hmac, json, os, platform, re, secrets, socket, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
HOST="127.0.0.1"; PORT=8765; BASE_URL=f"http://{HOST}:{PORT}"
IP_BIN="/usr/sbin/ip"; IW_BIN="/usr/sbin/iw"; NMCLI="/usr/bin/nmcli"; RFKILL="/usr/sbin/rfkill"; NMEDIT="/usr/bin/nm-connection-editor"
BROWSERS=("/usr/bin/firefox-esr","/usr/bin/firefox","/usr/bin/chromium","/usr/bin/xdg-open"); UI_PATH=Path(__file__).resolve().with_name("index.html"); MAX_BODY=768; MAX_TOOL_BODY=8192

OPENERS=("/usr/bin/xdg-open","/usr/bin/exo-open")  # xdg-utils is a Recommends only (missing in slim before this fix): fall back to exo-open (exo-utils is always present)
def find_opener():
    for o in OPENERS:
        if os.access(o,os.X_OK): return o
    return None
def preview_commands(url):
    """Commands to try, in order, to show the preview. The browser is started directly: exo-open/xdg-open need a configured
    default browser (the ISO has none: exo-open then shows a 'choose a favourite application' dialog). The opener is the last resort."""
    out=[]
    for b in BROWSERS[:3]:
        if os.access(b,os.X_OK): out.append([b,"--new-window",url]); break
    o=find_opener()
    if o: out.append([o,url])
    return out
def find_browser():
    for b in BROWSERS:
        if os.access(b,os.X_OK): return b
    return None

def is_local_request(remote_addr, host_header, origin=None, require_origin=False):
    if remote_addr not in ("127.0.0.1","::1") or host_header != f"{HOST}:{PORT}": return False
    if require_origin and origin != BASE_URL: return False
    return True

LINK_STATE=Path(os.environ.get("CLOUDDESK_STATE",Path.home()/".config"/"clouddesk"))
def relay_source():
    """(host, source) of the relay address the link will use, same order as clouddesk-link: "usb" (stick root), "image" (/etc/clouddesk), "local" (this computer's state, written by Activer). Host only: never a path, secret or full URL."""
    med=os.environ.get("CLOUDDESK_MEDIUM_DIR","/run/live/medium")
    for f,src in ((Path(med)/"clouddesk-relay.conf","usb"),(Path(os.environ.get("CLOUDDESK_RELAY_CONF","/etc/clouddesk/relay.conf")),"image"),(LINK_STATE/"relay.conf","local")):
        try:
            for ln in f.read_text().splitlines():
                ln=ln.strip()
                if ln and not ln.startswith("#"):
                    from urllib.parse import urlsplit
                    try: h=urlsplit(ln).hostname or ""
                    except ValueError: h=""
                    return (h[:80] or "?"),src
        except OSError: pass
    return None

def relay_configured():
    """Same lookup as clouddesk-link: stick root, /etc/clouddesk/relay.conf, then the local state. True when a URL is set."""
    return relay_source() is not None

def take_end_request():
    """The logout wrapper leaves the wanted kind in a file; the docked panel page picks it up (once) and opens the end window itself,
    inside the browser that is already running (a second browser start takes 20-40 s on one CPU). Only the closed set of kinds is returned."""
    f=Path(os.environ.get("CLOUDDESK_PANEL_DIR",str(Path.home()/".cache"/"clouddesk-panel")))/"end-request"
    try:
        if f.is_symlink() or time.time()-f.stat().st_mtime>30: f.unlink(missing_ok=True); return None
        k=f.read_text().strip(); f.unlink(missing_ok=True)
    except OSError: return None
    return k if k in ("halt","reboot","logout","menu") else None

def read_link_state():
    """Status for the on-screen page. Never contains the machine secret."""
    try: d=json.loads((LINK_STATE/"link-state.json").read_text())
    except (OSError,ValueError):
        rs=relay_source(); return {"relay":"not started" if rs else "off","pair_code":None,"actions":[],"linked":False,"paused":(LINK_STATE/"link-pause").exists(),"relay_host":rs[0] if rs else None,"relay_source":rs[1] if rs else None}
    o={k:d.get(k) for k in ("relay","linked","pair_code","since","actions","t","error","queued","running","pending_until")}; o["paused"]=(LINK_STATE/"link-pause").exists(); rs=relay_source(); o["relay_host"],o["relay_source"]=(rs if rs else (None,None)); return o

def request_link_stop():
    try:
        import clouddesk_person as _pn; _pn.cancel("stop_button")
    except Exception: pass
    try:
        import clouddesk_preview as _pv; _pv.stop("stop_button")
    except Exception: pass
    try:
        (LINK_STATE/"link-stop").touch(mode=0o600)
        try:
            import clouddesk_autonomy as _au; _au.set_off()   # Stop also ends the team's install autonomy
        except Exception: pass
        return True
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

VOICE_MAX=300*1024
def voice_enabled(features_path: str = "/etc/clouddesk/features"):
    """True only on a voice=1 token on a NON-COMMENT line. The shipped features file documents the flag in
    its comment, so a naive whole-file token search would turn voice on when it is off."""
    try: lines = Path(features_path).read_text().splitlines()
    except OSError: return False
    return any("voice=1" in l.split() for l in (l.strip() for l in lines) if l and not l.startswith("#"))
def chat_outbox_add_voice(b64,mime):
    import base64,binascii
    if not voice_enabled(): return 503,{"ok":False,"error":"voice off"}
    if mime not in ("audio/webm","audio/ogg","audio/mp4") or not isinstance(b64,str): return 400,{"ok":False,"error":"bad audio"}
    try: raw=base64.b64decode(b64,validate=True)
    except (binascii.Error,ValueError): return 400,{"ok":False,"error":"bad audio"}
    if not 200<len(raw)<=VOICE_MAX: return 413,{"ok":False,"error":"audio size"}
    d=LINK_STATE; d.mkdir(mode=0o700,parents=True,exist_ok=True)
    with open(d/"chat-outbox.jsonl","a",encoding="utf-8") as f: f.write(json.dumps({"t":time.time(),"text":"\U0001F3A4","audio_b64":b64,"mime":mime})+"\n")
    return 200,{"ok":True}

def chat_log(limit=20):
    out=[]
    for name,who in (("chat-outbox.jsonl","me"),("chat-inbox.jsonl","team")):
        try:
            for line in (LINK_STATE/name).read_text(encoding="utf-8").splitlines()[-limit:]:
                try: d=json.loads(line); out.append({"t":d.get("t",0),"from":who,"text":d.get("text","")})
                except ValueError: pass
        except OSError: pass
    return sorted(out,key=lambda x:x["t"])[-limit:]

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

# --- Local Wi-Fi chooser: used only from the on-screen panel (same-origin, token). Never reachable from the remote link or MCP tools.
def _run(cmd,timeout=20,inp=None):
    try:
        r=subprocess.run(cmd,input=inp,check=False,capture_output=True,text=True,timeout=timeout)
        return r.returncode,(r.stdout or "")
    except (OSError,subprocess.TimeoutExpired): return 127,""

def _nm_split(line):
    parts=[];cur="";i=0
    while i<len(line):
        c=line[i]
        if c=="\\" and i+1<len(line): cur+=line[i+1]; i+=2; continue
        if c==":": parts.append(cur); cur=""
        else: cur+=c
        i+=1
    parts.append(cur); return parts

def wifi_scan():
    _run([RFKILL,"unblock","wifi"],5); _run([NMCLI,"radio","wifi","on"],5)
    rc,out=_run([NMCLI,"-t","-f","IN-USE,SSID,SIGNAL,SECURITY","dev","wifi","list","--rescan","yes"],25)
    if rc!=0: return {"ok":False,"error":"Wi-Fi scan failed (no Wi-Fi adapter or driver?)","networks":[]}
    seen={}
    for line in out.splitlines():
        f=_nm_split(line)
        if len(f)<4 or not f[1]: continue
        try: sig=int(f[2])
        except ValueError: sig=0
        if f[1] not in seen or sig>seen[f[1]]["signal"]: seen[f[1]]={"ssid":f[1],"signal":sig,"security":(f[3] if f[3] not in ("","--") else "open"),"active":f[0]=="*"}
    return {"ok":True,"networks":sorted(seen.values(),key=lambda x:-x["signal"])[:40]}

def wifi_connect(ssid,password):
    if not isinstance(ssid,str) or not 1<=len(ssid.encode())<=32 or "\n" in ssid or "\x00" in ssid: return {"ok":False,"error":"Invalid network name"}
    if not isinstance(password,str) or len(password)>63 or "\n" in password or "\x00" in password: return {"ok":False,"error":"Invalid password (max 63 characters)"}
    cmd=[NMCLI,"--wait","40","dev","wifi","connect",ssid]
    if password:
        if len(password)<8: return {"ok":False,"error":"Password too short (8 to 63 characters)"}
        cmd=[NMCLI,"--ask","--wait","40","dev","wifi","connect",ssid]
    rc,out=_run(cmd,60,(password+"\n") if password else None)
    return {"ok":rc==0,"message":"Connected" if rc==0 else "Connection failed (wrong password or weak signal)"}


RESULTS_DIR="Résultats-équipe"
OPEN_OK=frozenset(".txt .md .log .csv .json .pdf .png .jpg .jpeg .gif .webp .mp3 .wav .ogg .flac .mp4 .webm .mkv .odt .ods .odp .docx .xlsx .pptx".split())
def results_root():
    r=Path.home()/"CloudDeskWorkspace"/RESULTS_DIR
    return r if r.is_dir() and not r.is_symlink() else None
def results_list():
    r=results_root(); out=[]
    if not r: return out
    try:
        for e in sorted(r.iterdir(),key=lambda x:-x.stat().st_mtime)[:50]:
            if e.name.startswith(".") or e.is_symlink() or not e.is_file(): continue
            out.append({"name":e.name,"size":e.stat().st_size,"mtime":int(e.stat().st_mtime)})
    except OSError: pass
    return out
BROWSER_OK=frozenset(".txt .log .json .pdf .png .jpg .jpeg .gif .webp .mp3 .wav .ogg .flac .mp4 .webm".split())  # Firefox shows these itself; csv/md/office/mkv would only start a download there
def file_commands(f):
    """Commands to open one results file. Browser-viewable types go to Firefox directly (the ISO has no default application for exo-open/xdg-open, which then ask the person to pick one); other types use the opener."""
    out=[]
    if f.suffix.lower() in BROWSER_OK:
        for b in BROWSERS[:3]:
            if os.access(b,os.X_OK): out.append([b,"--new-window",f.as_uri()]); break
    o=find_opener()
    if o: out.append([o,str(f)])
    return out
def results_open(name):
    """Open one regular file of the results folder in the user's session (the panel asks the person first)."""
    r=results_root()
    if not r or not isinstance(name,str) or not name or "/" in name or "\\" in name or "\x00" in name or name.startswith("."): return 400,{"ok":False,"error":"Invalid file name"}
    f=r/name
    if f.is_symlink() or not f.is_file(): return 404,{"ok":False,"error":"File not found"}
    if f.suffix.lower() not in OPEN_OK: return 415,{"ok":False,"error":"Fichier non ouvrable ici (documents, images, texte, audio, vidéo, PDF seulement) / لا يمكن فتح هذا النوع هنا"}
    if f.stat().st_mode&0o111: return 415,{"ok":False,"error":"Fichier exécutable refusé / ملف تنفيذي مرفوض"}
    cmds=file_commands(f)
    if not cmds: return 503,{"ok":False,"error":"No opener installed"}
    started=False
    for cmd in cmds:
        try: subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,close_fds=True,start_new_session=True); started=True; break
        except OSError: continue
    if not started: return 503,{"ok":False,"error":"Could not open the file"}
    import clouddesk_admin_core as core; core.audit("local_open_result",name=name[:80])
    return 200,{"ok":True}

def wifi_diag():
    """Local-screen help for 'no Wi-Fi': adapters, rfkill, firmware messages. Shown only on this screen."""
    out={}
    rc,o=_run([RFKILL,"list"],5); out["rfkill"]=o.strip()[:600] if rc==0 else "unavailable"
    rc,o=_run(["/usr/bin/lspci","-nnk"],8); pci=[]
    if rc==0:
        blocks=re.split(r"\n(?=\S)",o)
        for b in blocks:
            if re.search(r"network|ethernet|wireless|802\.11",b.splitlines()[0] if b.splitlines() else "",re.I):
                pci.append(" | ".join(x.strip() for x in b.splitlines() if x.strip() and not x.strip().startswith("Subsystem"))[:300])
    rc,o=_run(["/usr/bin/lsusb"],5); usb=[l for l in o.splitlines() if re.search(r"wireless|wlan|802\.11|wi-?fi|bluetooth",l,re.I)] if rc==0 else []
    out["adapters"]=(pci+usb)[:10]
    rc,o=_run(["/usr/bin/nmcli","-t","-f","DEVICE,TYPE,STATE","dev"],5); out["nm_devices"]=o.strip()[:600] if rc==0 else "NetworkManager unavailable"
    rc,o=_run(["/usr/bin/journalctl","-k","-b","--no-pager","-q"],8)
    if rc!=0 or not o.strip(): rc,o=_run(["/usr/bin/dmesg"],8)
    out["firmware_msgs"]=[l[-200:] for l in o.splitlines() if re.search(r"firmware|iwlwifi|rtw8|rtl8|ath1|brcm|mt79",l,re.I) and re.search(r"fail|error|missing|direct firmware load|not found|unsupported",l,re.I)][-12:] if rc==0 else []
    return out

def wifi_editor():
    if not os.access(NMEDIT,os.X_OK): return {"ok":False,"error":"nm-connection-editor not installed"}
    try: subprocess.Popen([NMEDIT],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,close_fds=True,start_new_session=True)
    except OSError: return {"ok":False,"error":"Could not start the network editor"}
    return {"ok":True,"message":"Network editor opened"}

def local_wifi(payload):
    op=payload.get("op")
    if op=="scan" and set(payload)=={"op"}: return 200,wifi_scan()
    if op=="diag" and set(payload)=={"op"}: return 200,{"ok":True,**wifi_diag()}
    if op=="hwreport" and set(payload)=={"op"}:
        import clouddesk_repair as rp
        return 200,rp.hardware_report(os.path.expanduser("~/CloudDeskWorkspace/rapport-materiel.txt"))
    if op=="editor" and set(payload)=={"op"}: return 200,wifi_editor()
    if op=="connect" and set(payload)=={"op","ssid","password"}:
        r=wifi_connect(payload["ssid"],payload["password"]); return (200 if r.get("ok") else 400),r
    return 400,{"error":"invalid Wi-Fi request"}

def get_network_status():
    try:
        r=subprocess.run([IP_BIN,"-brief","address","show"],check=False,capture_output=True,text=True,timeout=2)
        interfaces=r.stdout.splitlines() if r.returncode==0 else []
        error=None if r.returncode==0 else "network status command returned an error"
    except (OSError,subprocess.TimeoutExpired):
        interfaces=[]; error="network status command unavailable"
    return {"interfaces":interfaces,"wifi":get_wifi_status(),"error":error}

USB_NAME="Espace USB"
THUNAR="/usr/bin/thunar"
def usb_dir():
    """The team's shared folder on the persistent /home (survives reboots on the stick). Created on demand, never a symlink."""
    return Path.home()/USB_NAME
def usb_ensure():
    d=usb_dir()
    if d.is_symlink(): return None
    try: d.mkdir(mode=0o755,parents=True,exist_ok=True)
    except OSError: return None
    try:   # sidebar entry in Thunar/GTK file dialogs
        b=Path.home()/".config"/"gtk-3.0"/"bookmarks"; line="file://"+str(d).replace(" ","%20")+" "+USB_NAME
        b.parent.mkdir(parents=True,exist_ok=True)
        cur=b.read_text(encoding="utf-8") if b.exists() else ""
        if line not in cur.splitlines(): b.write_text(cur+("" if cur.endswith("\n") or not cur else "\n")+line+"\n",encoding="utf-8")
    except OSError: pass
    return d
def usb_info():
    d=usb_ensure()
    if d is None: return {"ok":False,"error":"Dossier indisponible / المجلد غير متاح"}
    try:
        st=os.statvfs(str(d)); free=st.f_bavail*st.f_frsize; total=st.f_blocks*st.f_frsize
    except OSError: free=total=None
    n=0
    try: n=sum(1 for e in d.iterdir() if not e.name.startswith("."))
    except OSError: pass
    return {"ok":True,"path":str(d),"free":free,"total":total,"files":n,"persistent":persist_on()}
def _spawn(cmd):
    try: subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,close_fds=True,start_new_session=True); return True
    except OSError: return False
def usb_open():
    """Open the shared folder in a file window, instantly, on this machine (no relay)."""
    d=usb_ensure()
    if d is None: return 503,{"ok":False,"error":"Dossier indisponible / المجلد غير متاح"}
    cmds=[]
    if os.access(THUNAR,os.X_OK): cmds.append([THUNAR,str(d)])
    o=find_opener()
    if o: cmds.append([o,str(d)])
    if not any(_spawn(c) for c in cmds): return 503,{"ok":False,"error":"Aucun gestionnaire de fichiers / لا يوجد مدير ملفات"}
    import clouddesk_admin_core as core; core.audit("local_open_usb")
    return 200,{"ok":True,**usb_info()}
APK_DIR=Path(os.environ.get("CLOUDDESK_SHARE","/usr/local/share/clouddesk")); APK_NAME="OmdaaChat.apk"
def apk_info():
    """The controller app for the phone, shipped in the image. Its sha256 is checked against the pinned value before it is offered."""
    f=APK_DIR/APK_NAME
    try:
        want=(APK_DIR/(APK_NAME+".sha256")).read_text().split()[0]; import hashlib; got=hashlib.sha256(f.read_bytes()).hexdigest()
    except (OSError,IndexError): return {"present":False,"ok":False}
    return {"present":True,"ok":got==want,"sha256":got,"size":f.stat().st_size}
def apk_save():
    """Copy the verified app to Espace USB (works offline) and open that folder; the phone user installs it from there or by the relay QR."""
    i=apk_info()
    if not i.get("ok"): return 503,{"ok":False,"error":"Application absente ou altérée / التطبيق غير موجود أو معدل"}
    d=usb_ensure()
    if d is None: return 503,{"ok":False,"error":"Dossier indisponible / المجلد غير متاح"}
    import shutil; tmp=d/(".tmp-"+APK_NAME); shutil.copyfile(APK_DIR/APK_NAME,tmp); os.replace(tmp,d/APK_NAME)
    import clouddesk_admin_core as core; core.audit("local_save_apk")
    code,obj=usb_open(); return 200,{"ok":True,"file":str(d/APK_NAME),**{k:i[k] for k in ("sha256","size")}}
CAPTIVE_URL="http://neverssl.com"
def captive_open():
    """A network that says 'connected' but has no Internet is often a hotel/school login page: open a plain-HTTP page so the portal can show itself."""
    b=find_browser()
    if not b: return 503,{"ok":False,"error":"Pas de navigateur / لا يوجد متصفح"}
    cmd=[b,"--new-window",CAPTIVE_URL] if os.path.basename(b).startswith(("firefox","chromium")) else [b,CAPTIVE_URL]
    if not _spawn(cmd): return 503,{"ok":False,"error":"Impossible d'ouvrir / تعذر الفتح"}
    return 200,{"ok":True}
def pair_api(payload):
    import clouddesk_pair as pr
    op=payload.get("op") if isinstance(payload,dict) and set(payload)=={"op"} else None
    if op not in ("new","revoke"): return 400,{"ok":False,"error":"bad request"}
    return (200,{"ok":True}) if pr.request(op) else (503,{"ok":False,"error":"state dir not writable"})
def sysupdate_view():
    """State of the signed self-update for the panel (never anything secret)."""
    import clouddesk_selfupdate as su
    try: d=json.loads((LINK_STATE/"update-state.json").read_text())
    except (OSError,ValueError): d={}
    root=su.images_root(); out={"state":d.get("state"),"seq":d.get("seq"),"version":d.get("version"),"fr":d.get("fr"),"ar":d.get("ar"),"persist":root is not None,"running":su.running_seq()}
    if root is not None:
        st=su.state(root); out.update({"staged":st.get("staged"),"default":st.get("default")})
    return out
def sysupdate_api(payload):
    op=payload.get("op") if isinstance(payload,dict) and set(payload)=={"op"} else None
    if op=="check":
        try: LINK_STATE.mkdir(mode=0o700,parents=True,exist_ok=True); (LINK_STATE/"update-check").touch(mode=0o600); return 200,{"ok":True}
        except OSError: return 503,{"ok":False}
    if op=="rollback":
        import clouddesk_selfupdate as su
        root=su.images_root()
        if root is None: return 409,{"ok":False,"error":"no persistence"}
        su.rollback(root); import clouddesk_admin_core as core; core.audit("selfupdate_rollback"); return 200,{"ok":True}
    return 400,{"ok":False,"error":"bad request"}
def make_status():
    return {"system":"CloudDesk Live prototype","kernel":platform.release(),"hostname":socket.gethostname(),"network":get_network_status(),"controller":"local-only","remote_control":read_link_state().get("relay")=="ok","shell_access":False,"disk_access":False}

_PERSIST={"state":"idle","msg":""}
def persist_on():
    try: return os.path.isdir("/run/live/persistence") and bool(os.listdir("/run/live/persistence"))
    except OSError: return False
def persist_plan():
    try: r=subprocess.run(["sudo","-n","/usr/local/bin/clouddesk-persistence","--plan"],capture_output=True,text=True,timeout=40,stdin=subprocess.DEVNULL)
    except (OSError,subprocess.TimeoutExpired): return {"ok":False,"error":"plan failed"}
    m=re.search(r"^PLAN-ONLY disk=(/dev/[a-z0-9]+) method=(partition|file) size_mb=(\d+)(?: share_mb=(\d+))? free_mib=(\d*)",r.stdout,re.M)
    if "NEEDS-PARTITION" in r.stdout+r.stderr:
        o=r.stdout; fm=re.search(r"free space after the last (?:one|partition)[^0-9]*(\d+) ?MiB",o)
        why="four" if "already has 4 primary" in o else "notable" if ("No readable partition table" in o or "could not be read" in o) else "space"
        return {"ok":False,"code":"needs_partition","why":why,"free_mib":int(fm.group(1)) if fm else None,"error":""}
    if r.returncode!=0 or not m: return {"ok":False,"error":(r.stdout+r.stderr).strip()[-300:] or "no plan"}
    return {"ok":True,"disk":m.group(1),"method":m.group(2),"size_mb":int(m.group(3)),"share_mb":int(m.group(4) or 0),"text":r.stdout.strip()}
def persist_apply(disk):
    def run():
        _PERSIST.update(state="running",msg="")
        try: r=subprocess.run(["sudo","-n","/usr/local/bin/clouddesk-persistence","--confirm-disk",disk],capture_output=True,text=True,timeout=1800,stdin=subprocess.DEVNULL); _PERSIST.update(state="done" if r.returncode==0 else "error",msg=(r.stdout+r.stderr).strip()[-300:])
        except (OSError,subprocess.TimeoutExpired): _PERSIST.update(state="error",msg="failed")
    if _PERSIST["state"]=="running": return
    threading.Thread(target=run,daemon=True).start()

class LocalServer(ThreadingHTTPServer):
    daemon_threads=True; allow_reuse_address=True
CLOCK_STILL_WRONG="L'heure de l'ordinateur est toujours fausse. Règle-la à la main (Régler l'heure) ou essaie un autre Wi-Fi, puis réessaie. / ساعة الحاسوب ما زالت غير صحيحة. اضبطها يدويا (ضبط الوقت) أو جرب شبكة أخرى ثم أعد المحاولة."
CLOCK_BAD_INPUT="Date ou heure invalide. / تاريخ أو وقت غير صالح."
def _set_clock(epoch):
    """Set the system clock (root through sudo, fixed arguments, integer only). True when the command succeeded."""
    try:
        r=subprocess.run(["sudo","-n","/usr/bin/date","-u","-s","@%d"%int(epoch)],capture_output=True,timeout=10,stdin=subprocess.DEVNULL)
        return r.returncode==0
    except Exception: return False
def _fix_clock(wait=15):
    """1) Date header of the pinned HTTPS directory host (no NTP needed, only port 443), accepted when not before the image build date.
    2) restart the time service and wait up to `wait` s. Never raises."""
    try:
        import clouddesk_directory as _dr
        url,_root,be=_dr.load_config()
        t=_dr.server_time(url)
        if t>=be and t>=1.7e9 and abs(t-time.time())>_dr.SKEW:
            if _set_clock(t): return True
    except Exception: pass
    try:
        subprocess.run(["sudo","-n","/usr/bin/systemctl","restart","systemd-timesyncd"],capture_output=True,timeout=20,stdin=subprocess.DEVNULL)
        end=time.time()+wait
        while time.time()<end:
            r=subprocess.run(["/usr/bin/timedatectl","show","-p","NTPSynchronized","--value"],capture_output=True,text=True,timeout=5,stdin=subprocess.DEVNULL)
            if r.stdout.strip()=="yes": return True
            time.sleep(1)
    except Exception: pass
    return False
def manual_clock_epoch(text,tz=None):
    """'YYYY-MM-DD HH:MM' -> epoch, or None. tz = minutes east of UTC the person typed it in (a multiple of 15, -720..840); None = the computer's own zone. Not before the image build date (minus one day for zones)."""
    import re as _re, datetime as _dt
    if not isinstance(text,str) or not _re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}",text): return None
    try:
        d=_dt.datetime.strptime(text,"%Y-%m-%d %H:%M")
        if tz is None: e=time.mktime(d.timetuple())
        elif type(tz) is int and -720<=tz<=840 and tz%15==0: e=float(__import__("calendar").timegm(d.timetuple())-tz*60)
        else: return None
        import clouddesk_directory as _dr
        be=_dr.load_config()[2]
    except Exception: return None
    return e if (e>=be-86400 and e>=1.7e9 and e<4.1e9) else None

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
        if path=="/end.html":
            try: html=UI_PATH.with_name("end.html").read_text(encoding="utf-8")
            except OSError: self._send(500,b'{"error":"page missing"}'); return
            self._send(200,html.replace("__CLOUDDESK_TOKEN__",self.server.csrf_token).encode(),"text/html; charset=utf-8"); return
        if path=="/api/end":
            import clouddesk_session_end as se; self._send(200,json.dumps(se.state(),ensure_ascii=False).encode()); return
        if path=="/api/chat": self._send(200,json.dumps(chat_log()).encode()); return
        if path=="/api/activity":
            import clouddesk_steps as stp; self._send(200,json.dumps(stp.view(20),ensure_ascii=False).encode()); return
        if path=="/api/results": self._send(200,json.dumps(results_list(),ensure_ascii=False).encode()); return
        if path=="/api/persist": self._send(200,json.dumps({"on":persist_on(),**_PERSIST}).encode()); return
        if path=="/api/autonomy":
            import clouddesk_autonomy as au; self._send(200,json.dumps(au.status()).encode()); return
        if path=="/api/end-pending": self._send(200,json.dumps({"kind":take_end_request()}).encode()); return
        if path=="/api/pair":
            import clouddesk_pair as pr; self._send(200,json.dumps(pr.panel_view(),ensure_ascii=False).encode()); return
        if path=="/api/sysupdate": self._send(200,json.dumps(sysupdate_view(),ensure_ascii=False).encode()); return
        if path=="/api/voice": self._send(200,json.dumps({"on":voice_enabled()}).encode()); return
        if path=="/api/apk": self._send(200,json.dumps(apk_info()).encode()); return
        if path=="/api/usb": self._send(200,json.dumps(usb_info(),ensure_ascii=False).encode()); return
        if path=="/api/link": self._send(200,json.dumps(read_link_state()).encode()); return
        if path=="/api/status": self._send(200,json.dumps(make_status(),ensure_ascii=False).encode()); return
        if path=="/api/selftest":
            import clouddesk_selftest as stt; self._send(200,json.dumps(stt.run(read_link_state()),ensure_ascii=False).encode()); return
        if path=="/api/lan":
            import clouddesk_lan as ln; self._send(200,json.dumps(ln._snapshot(),ensure_ascii=False).encode()); return
        if path=="/api/person":
            import clouddesk_person as pn; self._send(200,json.dumps(pn.panel_view(),ensure_ascii=False).encode()); return
        if path=="/api/preview":
            import clouddesk_preview as pv; self._send(200,json.dumps(pv.status(),ensure_ascii=False).encode()); return
        if path=="/api/net":
            import clouddesk_net as nt; self._send(200,json.dumps(nt.health(),ensure_ascii=False).encode()); return
        if path=="/api/devices":
            import clouddesk_devices as dv; self._send(200,json.dumps(dv.detect(),ensure_ascii=False).encode()); return
        self._send(404,b'{"error":"not found"}')
    def do_POST(self):
        if not self._local(write=True): self._send(403,b'{"error":"local same-origin access required"}'); return
        if self.headers.get("Content-Type","").split(";",1)[0].strip().lower()!="application/json": self._send(415,b'{"error":"application/json required"}'); return
        if not hmac.compare_digest(self.headers.get("Authorization",""),"Bearer "+self.server.csrf_token): self._send(403,b'{"error":"invalid local token"}'); return
        try: n=int(self.headers.get("Content-Length","0"))
        except ValueError: n=-1
        _pp=urlparse(self.path).path; limit=MAX_TOOL_BODY if _pp=="/api/tool" else (VOICE_MAX*4//3+200 if _pp=="/api/voice" else MAX_BODY)
        if n<0 or n>limit: self._send(413,b'{"error":"request too large"}'); return
        try: payload=json.loads(self.rfile.read(n) or b"{}")
        except (json.JSONDecodeError,UnicodeDecodeError): self._send(400,b'{"error":"invalid JSON"}'); return
        pth=urlparse(self.path).path
        if pth=="/api/tool" and isinstance(payload,dict):
            code,obj=local_tool_call(payload); self._send(code,json.dumps(obj,ensure_ascii=False).encode()); return
        if pth=="/api/autonomy" and isinstance(payload,dict) and set(payload)=={"autonomy"} and payload["autonomy"] in ("on","off"):
            import clouddesk_autonomy as au
            (au.set_on if payload["autonomy"]=="on" else au.set_off)(); self._send(200,json.dumps(au.status()).encode()); return
        if pth=="/api/end":
            import clouddesk_session_end as se
            code,obj=se.handle(payload); self._send(code,json.dumps(obj,ensure_ascii=False).encode()); return
        if pth=="/api/persist" and isinstance(payload,dict):
            if payload.get("op")=="plan": self._send(200,json.dumps(persist_plan(),ensure_ascii=False).encode()); return
            if payload.get("op")=="apply" and isinstance(payload.get("disk"),str) and re.fullmatch(r"/dev/[a-z0-9]+",payload["disk"]):
                pl=persist_plan()
                if not pl.get("ok") or pl["disk"]!=payload["disk"]: self._send(409,b'{"error":"plan changed"}'); return
                persist_apply(payload["disk"]); self._send(200,b'{"ok":true}'); return
            self._send(400,b'{"error":"bad request"}'); return
        if pth=="/api/repair" and isinstance(payload,dict) and set(payload)<={"lang"} and payload.get("lang","fr") in ("fr","ar"):
            import clouddesk_repair as rp
            self._send(200,json.dumps(rp.run_playbook(payload.get("lang","fr")),ensure_ascii=False).encode()); return
        if pth=="/api/open" and isinstance(payload,dict) and set(payload)=={"name"}:
            code,obj=results_open(payload["name"]); self._send(code,json.dumps(obj,ensure_ascii=False).encode()); return
        if pth=="/api/sysupdate": code,obj=sysupdate_api(payload); self._send(code,json.dumps(obj).encode()); return
        if pth=="/api/pair": code,obj=pair_api(payload); self._send(code,json.dumps(obj).encode()); return
        if pth=="/api/apk" and payload=={"op":"save"}: code,obj=apk_save(); self._send(code,json.dumps(obj,ensure_ascii=False).encode()); return
        if pth=="/api/usb" and payload=={"op":"open"}: code,obj=usb_open(); self._send(code,json.dumps(obj,ensure_ascii=False).encode()); return
        if pth=="/api/captive" and payload=={"op":"open"}: code,obj=captive_open(); self._send(code,json.dumps(obj,ensure_ascii=False).encode()); return
        if pth=="/api/settings" and payload=={"op":"save"}:
            import clouddesk_settings as sg; self._send(200,json.dumps(sg.save(read_link_state()),ensure_ascii=False).encode()); return
        if pth=="/api/devlog" and payload=={"op":"save"}:
            import clouddesk_devlog as dl; self._send(200,json.dumps(dl.save(read_link_state()),ensure_ascii=False).encode()); return
        if pth=="/api/person":
            import clouddesk_person as pn; code,obj=pn.person_api(payload); self._send(code,json.dumps(obj,ensure_ascii=False).encode()); return
        if pth=="/api/preview":
            import clouddesk_preview as pv; code,obj=pv.preview_api(payload)
            if obj.pop("open",False):
                ok=False
                for cmd in preview_commands(pv.BASE_URL):
                    try: subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,close_fds=True,start_new_session=True); ok=True; break
                    except OSError: continue
                if not ok: obj["open_failed"]=True; obj["url"]=pv.BASE_URL
            self._send(code,json.dumps(obj,ensure_ascii=False).encode()); return
        if pth=="/api/lan" and isinstance(payload,dict):
            import clouddesk_lan as ln; code,obj=ln.lan_api(payload); self._send(code,json.dumps(obj,ensure_ascii=False).encode()); return
        if pth=="/api/device" and isinstance(payload,dict):
            import clouddesk_devices as dv; code,obj=dv.device_api(payload); self._send(code,json.dumps(obj,ensure_ascii=False).encode()); return
        if pth=="/api/wifi" and isinstance(payload,dict):
            code,obj=local_wifi(payload); self._send(code,json.dumps(obj,ensure_ascii=False).encode()); return
        if pth=="/api/voice" and isinstance(payload,dict) and set(payload)=={"audio","mime"}:
            code,obj=chat_outbox_add_voice(payload["audio"],payload["mime"]); self._send(code,json.dumps(obj).encode()); return
        if pth=="/api/chat" and isinstance(payload,dict) and set(payload)=={"text"} and isinstance(payload["text"],str) and payload["text"].strip():
            chat_outbox_add(payload["text"].strip()); self._send(200,b'{"ok":true}'); return
        act_ok=isinstance(payload,dict) and (set(payload)=={"action"} or (set(payload)=={"action","code"} and payload.get("action")=="activate_team" and isinstance(payload.get("code"),str) and len(payload["code"])<=16) or (set(payload)<={"action","time","tz"} and {"action","time"}<=set(payload) and payload.get("action")=="set_time" and isinstance(payload.get("time"),str) and len(payload["time"])<=16 and ("tz" not in payload or (type(payload["tz"]) is int and -720<=payload["tz"]<=840 and payload["tz"]%15==0))))   # only the activation carries one extra field: its one-time code
        if not act_ok: self._send(400,b'{"error":"one action is required"}'); return
        if urlparse(self.path).path!="/api/action": self._send(404,b'{"error":"not found"}'); return
        action=payload.get("action")
        if action=="open_persistence":
            term="/usr/bin/xfce4-terminal"
            if not os.access(term,os.X_OK): self._send(503,b'{"error":"Terminal not installed"}'); return
            try: subprocess.Popen([term,"--hold","-x","sudo","/usr/local/bin/clouddesk-persistence"],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,close_fds=True,start_new_session=True)
            except OSError: self._send(503,b'{"error":"Terminal could not be started"}'); return
            self._send(200,b'{"ok":true,"message":"Persistence tool opened in a terminal: type the disk name to confirm"}'); return
        if action=="stop_link":
            ok=request_link_stop(); self._send(200 if ok else 500,json.dumps({"ok":ok,"message":"Link stopped" if ok else "Could not stop link"}).encode()); return
        if action in ("pause_ai","resume_ai"):   # local only (token + same origin): never a remote tool
            try:
                f=LINK_STATE/"link-pause"
                if action=="pause_ai":
                    LINK_STATE.mkdir(mode=0o700,parents=True,exist_ok=True); f.touch(mode=0o600)
                    try:
                        import clouddesk_person as _pn; _pn.cancel("pause_button")
                    except Exception: pass
                    try:
                        import clouddesk_preview as _pv; _pv.stop("pause_button")
                    except Exception: pass
                else: f.unlink(missing_ok=True)
            except OSError: self._send(500,b'{"error":"Could not change the pause"}'); return
            self._send(200,json.dumps({"ok":True,"paused":action=="pause_ai","message":"AI paused" if action=="pause_ai" else "AI resumed"}).encode()); return
        if action=="set_time":   # local only (token + same origin): manual clock, no network needed
            e=manual_clock_epoch(payload.get("time"),payload.get("tz"))
            if e is None: self._send(200,json.dumps({"ok":False,"message":CLOCK_BAD_INPUT}).encode()); return
            ok=_set_clock(e)
            try:
                import clouddesk_admin_core as _core; _core.audit("set_time",result="ok" if ok else "failed")
            except Exception: pass
            self._send(200,json.dumps({"ok":ok,"message":"Heure réglée. / تم ضبط الوقت." if ok else "Impossible de régler l'heure. / تعذر ضبط الوقت."},ensure_ascii=False).encode()); return
        if action=="activate_team":   # local only (token + same origin): never a remote tool
            import clouddesk_activate as _ac, clouddesk_directory as _dr, clouddesk_admin_core as _core
            try:
                import clouddesk_net as _nt; net_ok=lambda: _nt.health().get("verdict")!="red"
            except Exception: net_ok=lambda: True
            try:
                try:
                    r=_ac.activate(LINK_STATE,net_ok=net_ok,audit=_core.audit,code=str(payload.get("code") or ""))
                except _dr.DirectoryError as e:
                    if getattr(e,"code","")!="clock": raise
                    _fix_clock()   # wrong clock: ask the time service once, then retry once; nothing was sent before the clock check passed
                    try: r=_ac.activate(LINK_STATE,net_ok=net_ok,audit=_core.audit,code=str(payload.get("code") or ""))
                    except _dr.DirectoryError as e2:
                        if getattr(e2,"code","")!="clock": raise
                        self._send(200,json.dumps({"ok":False,"message":CLOCK_STILL_WRONG}).encode()); return
            except (_ac.ActivateError,_dr.DirectoryError) as e:
                self._send(200,json.dumps({"ok":False,"message":e.fr+" / "+e.ar}).encode()); return
            except Exception as e:
                try: _core.audit("activate_error", error=type(e).__name__)   # catch-all must not swallow the cause
                except Exception: pass
                self._send(200,json.dumps({"ok":False,"message":"Activation impossible pour l'instant. / تعذر التفعيل الآن."}).encode()); return
            try: subprocess.Popen(["/usr/bin/sudo","-n","/usr/bin/systemctl","restart","clouddesk-link.service"],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,close_fds=True,start_new_session=True)
            except OSError: pass
            self._send(200,json.dumps({"ok":True,"message":"Équipe activée ✓ / تم تفعيل الفريق"}).encode()); return
        if action in ("update_preview","update_run","update_status"):   # local only (token + same origin): never a team tool, never automatic
            import clouddesk_update as _up
            s=_up.start_preview() if action=="update_preview" else _up.start_upgrade() if action=="update_run" else _up.status()
            self._send(200,json.dumps({"ok":True,"update":s}).encode()); return
        if action=="stop_local_server":
            self._send(200,b'{"ok":true,"message":"Local dashboard stopped"}')
            threading.Thread(target=self.server.shutdown,daemon=True).start(); return
        self._send(400,b'{"error":"action not allowed"}')

def server_is_running():
    try:
        with socket.create_connection((HOST,PORT),timeout=.25): return True
    except OSError: return False

def open_dashboard(browser=True):
    if os.geteuid()==0: print("Refusing to run as root.",file=sys.stderr); return 2
    if not server_is_running():
        subprocess.Popen([sys.executable,str(Path(__file__).resolve()),"--serve"],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,close_fds=True,start_new_session=True)
        for _ in range(300):   # slow boots: wait up to 30 s for the local dashboard
            if server_is_running(): break
            time.sleep(.1)
    if not server_is_running(): print("Could not start local dashboard.",file=sys.stderr); return 1
    if not browser: return 0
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
    g=p.add_mutually_exclusive_group(required=True); g.add_argument("--open",action="store_true"); g.add_argument("--serve",action="store_true"); g.add_argument("--ensure-server",action="store_true")
    a=p.parse_args(argv); return serve() if a.serve else open_dashboard(browser=not a.ensure_server)
if __name__=="__main__": raise SystemExit(main())
