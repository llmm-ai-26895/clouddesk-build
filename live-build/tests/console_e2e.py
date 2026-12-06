"""Manual e2e: dashboard + link + mock relay: local tool call with confirm, chat out and in. Needs fake sudo in PATH."""
import json, os, re, subprocess, sys, time, urllib.request, base64
HERE=os.path.dirname(os.path.abspath(__file__)); C=os.path.join(HERE,"..","config/includes.chroot/usr/local/lib/clouddesk"); P=18773; R=f"http://127.0.0.1:{P}"
def rj(url,data=None,h={}):
    r=urllib.request.Request(url,data=json.dumps(data).encode() if data is not None else None,headers=h,method="POST" if data is not None else "GET")
    try: x=urllib.request.urlopen(r); return x.status,x.read().decode()
    except urllib.error.HTTPError as e: return e.code,e.read().decode()
relay=subprocess.Popen([sys.executable,os.path.join(HERE,"mock_relay.py"),str(P)]); time.sleep(1)
pub=json.loads(rj(R+"/owner/pubkey")[1])["pubkey"]
link=subprocess.Popen([sys.executable,os.path.join(C,"clouddesk_link.py"),"--relay",R,"--pubkey",pub,"--wait","2"])
dash=subprocess.Popen([sys.executable,os.path.join(C,"clouddesk_agent.py"),"--serve"]); time.sleep(2)
try:
    D="http://127.0.0.1:8765"; _,page=rj(D+"/"); tok=re.search(r'const token="([^"]+)"',page).group(1)
    H={"Content-Type":"application/json","Authorization":"Bearer "+tok,"Origin":D}
    print("tool no token ->",rj(D+"/api/tool",{"tool":"system_status","args":{}},{"Content-Type":"application/json","Origin":D})[0])
    print("shell tool ->",rj(D+"/api/tool",{"tool":"run_command","args":{"command":"id"}},H))
    print("cross-origin ->",rj(D+"/api/tool",{"tool":"system_status","args":{}},{**H,"Origin":"http://evil.example"})[0])
    c,b=rj(D+"/api/tool",{"tool":"apt_upgrade","args":{}},H); j=json.loads(json.loads(b)["result"]); print("preview ->",j["preview"])
    c,b=rj(D+"/api/tool",{"tool":"apt_upgrade","args":{"confirmation_id":j["confirmation_id"]}},H); print("after local confirm ->",b[:60])
    print("chat send ->",rj(D+"/api/chat",{"text":"bonjour l'équipe"},H))
    for _ in range(20):
        ch=json.loads(rj(R+"/owner/chat")[1])
        if ch: break
        time.sleep(1)
    print("relay got chat ->",ch)
    mid=json.loads(rj(R+"/owner/machines")[1]); mid=next(iter(mid))
    rj(R+"/owner/send",{"machine_id":mid,"tool":"chat","args":{"text":"reçu, on regarde"},"id":"chat1"})
    time.sleep(4); print("panel log ->",rj(D+"/api/chat")[1])
finally:
    for p in (dash,link,relay): p.terminate()
