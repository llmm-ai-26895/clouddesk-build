"""Manual e2e: mock relay + link service. Needs fake sudo/nmcli first in PATH and CLOUDDESK_STATE set."""
import json, os, subprocess, sys, time, urllib.request
P=int(os.environ.get("RELAY_PORT","18770")); B=f"http://127.0.0.1:{P}"; HERE=os.path.dirname(os.path.abspath(__file__))
C=os.path.join(HERE,"..","config/includes.chroot/usr/local/lib/clouddesk"); ST=os.environ["CLOUDDESK_STATE"]
def post(path,obj): 
    r=urllib.request.Request(B+path,data=json.dumps(obj).encode(),method="POST"); return json.loads(urllib.request.urlopen(r).read() or b"{}")
def get(path): return json.loads(urllib.request.urlopen(B+path).read() or b"{}")
relay=subprocess.Popen([sys.executable,os.path.join(HERE,"mock_relay.py"),str(P)]); time.sleep(1)
time.sleep(0.5); pub=get("/owner/pubkey")["pubkey"]
link=subprocess.Popen([sys.executable,os.path.join(C,"clouddesk_link.py"),"--relay",B,"--pubkey",pub,"--wait","3"])
try:
    for _ in range(20):
        m=get("/owner/machines")
        if m: break
        time.sleep(0.5)
    mid,info=next(iter(m.items())); print("registered:",mid,"pair code len",len(info["code"]),"bound",info["bound"])
    print("bind:",post("/owner/bind",{"code":info["code"]}))
    n=[0]
    def call(tool,args=None,**kw):
        n[0]+=1; rid=f"r{n[0]}-{int(time.time()*1000)}"; kw.setdefault("id",rid)
        post("/owner/send",{"machine_id":mid,"tool":tool,"args":args or {},**kw})
        for _ in range(30):
            r=get("/owner/result/"+kw["id"])
            if not r.get("pending"): return r
            time.sleep(0.4)
        return {"timeout":True}
    print("system_status ->",str(call("system_status").get("result"))[:70])
    print("tampered sig ->",call("system_status",tamper=True))
    print("stale ts ->",call("system_status",ts=int(time.time())-600))
    print("unknown tool (shell) ->",call("run_command",{"command":"id"}))
    r1=call("system_status",id="dup1"); r2=call("system_status",id="dup1"); print("replay ->",r2 if r2.get("error") else "second result overwritten? "+str(r2)[:60])
    p=json.loads(call("apt_install",{"packages":["vim"]})["result"]); print("preview ->",p["preview"])
    print("exec w/o confirm id ->",call("apt_install",{"packages":["vim"],"confirmation_id":"nope"}).get("result"))
    p=json.loads(call("apt_install",{"packages":["vim"]})["result"])
    print("confirmed ->",str(call("apt_install",{"packages":["vim"],"confirmation_id":p["confirmation_id"]}).get("result"))[:50])
    print("status file ->",json.load(open(ST+"/link-state.json")))
    open(ST+"/link-stop","w").close(); link.wait(timeout=15); print("link exited after stop file, rc",link.returncode)
finally:
    link.terminate(); relay.terminate()
