"""The library's own listener, with a small /connect in front. Used by library.test.js.

It answers the first /connect with a wrong token and the second with the right one, then calls the page.
Prints one JSON object a line. It has no window and no session store: that part needs the real host.
"""
import asyncio, json, secrets, sys
from aiohttp import web
from taketurn.instrument.ttic.listener import TticListener
from taketurn.errors import ToolCallFailedError

say = lambda **o: print(json.dumps(o), flush=True)


async def main():
    token, asks, joined = secrets.token_hex(16), [], asyncio.get_running_loop().create_future()

    async def verify(session, given): return secrets.compare_digest(given, token)
    async def registered(session, connection): joined.done() or joined.set_result(connection)
    listener = TticListener(object(), on_registered=registered, token_verifier=verify)
    await listener.start()

    async def connect(request):
        asks.append(dict(request.query))
        return web.json_response({"url": f"ws://127.0.0.1:{listener.port}/ttic/v1", "session": f"ses_{len(asks)}",
                                  "token": token if len(asks) > 1 else "wrong"})
    app = web.Application()
    app.router.add_get("/connect", connect)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    say(port=site._server.sockets[0].getsockname()[1])

    page = await asyncio.wait_for(joined, 15)
    say(tries=[a["try"] for a in asks], pages=len({a["page"] for a in asks}))

    async def call(name, **args):
        try: return await page.request("tools/call", {"name": name, "arguments": args})
        except ToolCallFailedError as error: return {"refused": str(error)}
    say(tools=[t["name"] for t in (await page.request("tools/list"))["tools"]])
    say(state=await call("get_state"))
    say(wrong_name=await call("fly"), wrong_argument=await call("move", x="1", z=0))
    say(big=(await call("big", bytes=950 * 1024))["content"][0]["text"], full=len((await call("big", bytes=900 * 1024))["structuredContent"]["value"]))
    say(after=(await call("taketurn.state"))["structuredContent"]["state"]["step"])
    clock, times = asyncio.get_running_loop().time, []
    for _ in range(500):
        start = clock()
        await call("get_state")
        times.append((clock() - start) * 1000)
    times.sort()
    say(read_ms={"middle": round(times[250], 2), "p95": round(times[474], 2), "max": round(times[-1], 2)})
    await page.close()
    await runner.cleanup()
    await listener.stop()

asyncio.run(main())
