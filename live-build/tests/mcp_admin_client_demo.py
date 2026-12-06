"""Manual e2e: real MCP client against the admin server. Needs CLOUDDESK_STATE with a token file and server on :8766."""
import asyncio, json, os, httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
tok=open(os.environ["CLOUDDESK_STATE"]+"/admin-token").read().strip()
async def call(s,n,a): x=await s.call_tool(n,a); return x.content[0].text
async def go(headers):
    async with httpx.AsyncClient(headers=headers) as hc:
        async with streamable_http_client("http://127.0.0.1:8766/mcp",http_client=hc) as (r,w):
            async with ClientSession(r,w) as s:
                await s.initialize(); print("tools:",[t.name for t in (await s.list_tools()).tools])
                print("bad pkg ->",await call(s,"apt_install",{"packages":["x; rm -rf /"]}))
                p=json.loads(await call(s,"apt_install",{"packages":["vim"]})); print("preview ->",p["preview"])
                print("wrong args with id ->",await call(s,"apt_install",{"packages":["emacs"],"confirmation_id":p["confirmation_id"]}))
                p=json.loads(await call(s,"apt_install",{"packages":["vim"]}))
                print("confirmed ->",(await call(s,"apt_install",{"packages":["vim"],"confirmation_id":p["confirmation_id"]}))[:60])
                print("service not allowed ->",await call(s,"service_status",{"name":"sshd; id"}))
                p=json.loads(await call(s,"network_change",{"connection":"Home WiFi","action":"down"}))
                print("net preview ->",p["preview"])
                await call(s,"network_change",{"connection":"Home WiFi","action":"down","confirmation_id":p["confirmation_id"]})
                await asyncio.sleep(2); print("health ->",await call(s,"network_confirm_health",{}))
async def main():
    try: await go({}); print("UNEXPECTED: no-token succeeded")
    except BaseException as e: print("no token -> rejected:",type(e).__name__)
    await go({"Authorization":"Bearer "+tok})
asyncio.run(main())
