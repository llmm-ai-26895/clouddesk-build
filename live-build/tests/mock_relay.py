"""Mock relay for tests: the real relay is a separate service. Owner-side endpoints are test-only."""
import base64, json, queue, sys, threading, time
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
S={"machines":{},"q":queue.Queue(),"results":{},"posts":[],"fault":{}}
KEY=Ed25519PrivateKey.generate()
PUB=base64.b64encode(KEY.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw)).decode()
def sign(secret,rid,ts,tool,args): return base64.b64encode(KEY.sign(f"{rid}|{ts}|{tool}|{json.dumps(args,sort_keys=True,separators=(',',':'),ensure_ascii=False)}".encode("utf-8"))).decode()
class H(BaseHTTPRequestHandler):
    protocol_version="HTTP/1.1"   # keep-alive, like the real relay
    def log_message(self,*a): pass
    def _j(self,code,obj=None):
        b=json.dumps(obj).encode() if obj is not None else b""; self.send_response(code); self.send_header("Content-Length",str(len(b))); self.end_headers(); self.wfile.write(b)
    def _body(self): return json.loads(self.rfile.read(int(self.headers.get("Content-Length","0")) or 0) or b"{}")
    def do_POST(self):
        p=urlparse(self.path).path; b=self._body()
        if p=="/machine/register":   # same rules as worker v27: a known id keeps its pairing when the secret matches, a revoked one is refused
            ex=S["machines"].get(b["machine_id"])
            if ex:
                if ex["secret"]!=b["secret"]: return self._j(409,{"error":"machine id taken"})
                if ex.get("revoked"): return self._j(403,{"error":"revoked"})
                if ex["bound"]: return self._j(200,{"ok":True,"paired":True,"grant_until":ex.get("grant_until",0)})
            S["machines"][b["machine_id"]]={"secret":b["secret"],"code":b["pair_code"],"bound":False}; return self._j(200,{"ok":True,"paired":False})
        if p=="/owner/revoke": S["machines"][b["machine_id"]]["revoked"]=True; return self._j(200,{})
        if p=="/owner/fault": S["fault"].update(b); return self._j(200,dict(S["fault"]))
        if p=="/machine/chat": S.setdefault("chat",[]).append(b); return self._j(200,{})
        if p=="/machine/result":
            f=S["fault"]
            if f.get("result_500",0)>0: f["result_500"]-=1; return self._j(500,{"error":"injected"})
            S["posts"].append(b["id"]); b["_t"]=time.time(); S["results"][b["id"]]=b   # idempotent by id, like the relay
            if f.get("lose_response",0)>0: f["lose_response"]-=1; self.close_connection=True; return   # stored, but the answer never reaches the link
            return self._j(200,{})
        if p=="/owner/bind":
            for m in S["machines"].values():
                if m["code"]==b["code"]:
                    if not m["bound"]: m["grant_until"]=int((time.time()+43200)*1000)   # fixed deadline from the pairing tap, like the relay
                    m["bound"]=True; return self._j(200,{"bound":True})
            return self._j(404,{"bound":False})
        if p=="/owner/send":  # {machine_id,tool,args,tamper?,ts?,id?}
            m=S["machines"][b["machine_id"]]; ts=b.get("ts",int(time.time())); rid=b["id"]; sig=sign(m["secret"],rid,ts,b["tool"],b.get("args",{}))
            if b.get("tamper"): sig=base64.b64encode(b"\0"*64).decode()
            S["q"].put({"id":rid,"ts":ts,"tool":b["tool"],"args":b.get("args",{}),"sig":sig}); return self._j(200,{})
    def do_GET(self):
        u=urlparse(self.path)
        m0=S["machines"].get(parse_qs(u.query).get("id",[""])[0])
        if u.path in ("/machine/state","/machine/poll") and m0 and m0.get("revoked"): return self._j(410,{"error":"revoked"})
        if u.path=="/machine/poll" and S["fault"].get("drop_poll",0)>0: S["fault"]["drop_poll"]-=1; self.close_connection=True; return
        if u.path=="/machine/state":   # same shape as worker v27: paired once the owner bound the code
            m=S["machines"].get(parse_qs(u.query).get("id",[""])[0])
            if not m: return self._j(401,{"error":"unauthorized"})
            return self._j(200,{"paired":bool(m["bound"]),"revoked":False,"grant_until":m.get("grant_until",0) if m["bound"] else 0})
        if u.path=="/machine/poll":
            w=int(parse_qs(u.query).get("wait",["5"])[0])
            try: return self._j(200,S["q"].get(timeout=w))
            except queue.Empty: return self._j(204)
        if u.path.startswith("/owner/result/"): return self._j(200,S["results"].get(u.path.rsplit("/",1)[1],{"pending":True}))
        if u.path=="/owner/chat": return self._j(200,S.get("chat",[]))
        if u.path=="/owner/pubkey": return self._j(200,{"pubkey":PUB})
        if u.path=="/owner/machines": return self._j(200,{k:{"code":v["code"],"bound":v["bound"]} for k,v in S["machines"].items()})
if __name__=="__main__": ThreadingHTTPServer(("127.0.0.1",int(sys.argv[1])),H).serve_forever()
