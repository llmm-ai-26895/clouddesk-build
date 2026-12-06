import asyncio, json, sys
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
async def main():
    p=StdioServerParameters(command=sys.executable,args=["clouddesk_mcp_stdio.py"],env={"HOME":"/tmp/cdhome","PATH":"/usr/bin:/bin","PYTHONPATH":"/home/sandbox/.local/lib/python3.10/site-packages"})
    async with stdio_client(p) as (r,w):
        async with ClientSession(r,w) as s:
            await s.initialize()
            print([t.name for t in (await s.list_tools()).tools])
            for n,a in [("device_status",{}),("wifi_status",{}),("workspace_write_file",{"path":"a.txt","content":"hi"}),("workspace_list",{}),("workspace_read_file",{"path":"a.txt"}),("workspace_read_file",{"path":"../../etc/passwd"})]:
                res=await s.call_tool(n,a); print(n,res.is_error,[c.text for c in res.content])
asyncio.run(main())
