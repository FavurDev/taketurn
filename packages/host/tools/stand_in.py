"""A stand-in for a coding agent, with no model in it: it writes scripts that were ready before.

It does what an agent does, through the same door: the host's connector, over stdio. It writes a script, starts
attempts in a row, looks at each one that ends, and writes the next script after a loss.

    python -m tools.stand_in first.py second.py
"""

import asyncio
import json
import os
import sys
from pathlib import Path

from mcp import Client, StdioServerParameters

HOST = StdioServerParameters(command=sys.executable, args=["-m", "taketurn_host", "mcp"], env=dict(os.environ))


async def play(scripts: list[Path]) -> dict:
    async with Client(HOST) as host:
        async def use(tool: str, **args):
            answer = await host.call_tool(tool, args)
            said = answer.content[0].text if answer.content else ""
            if answer.is_error:
                raise SystemExit(f"{tool}: {said}")
            return said

        async def ended() -> list[dict]:
            return [one for one in json.loads(await use("attempts", last=len(scripts) + 1)) if one["result"] != "running"]

        await use("describe")
        await use("get_state")
        await use("write_script", text=scripts[0].read_text(encoding="utf-8"))
        old = {one["n"] for one in await ended()}
        await use("run", times=len(scripts), live=True, hold_seed=True, seed=1)
        for script in [*scripts[1:], None]:
            while not (new := [one for one in await ended() if one["n"] not in old]):
                await asyncio.sleep(0.05)
            old.add(new[-1]["n"])
            if new[-1]["result"] == "won" or not script:
                break
            await use("write_script", text=script.read_text(encoding="utf-8"))
        await use("stop")
        return {"result": new[-1]["result"], "tries": len(old), "usage": {"input_tokens": 0, "output_tokens": 0}}


if __name__ == "__main__":
    print(json.dumps(asyncio.run(play([Path(name) for name in sys.argv[1:]]))))
