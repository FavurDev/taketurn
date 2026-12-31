// The endpoint against the library's own listener, from the wheel in packages/host. Skipped when that Python is not set up.
import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import { expect, test } from "vitest";
import { connectTakeTurn, openPage } from "./stub.js";
import { TinyGame } from "./tiny-game.js";

const at = (file) => fileURLToPath(new URL(file, import.meta.url));
const python = [at("../../host/.venv/Scripts/python.exe"), at("../../host/.venv/bin/python")].find(existsSync);

test.skipIf(!python)("a wrong token, then the right one, then calls, all through the library's listener", async () => {
  const child = spawn(python, ["-B", at("library_host.py")]);
  let errors = "";
  child.stderr.on("data", (text) => { errors += text; });
  const done = new Promise((go) => child.on("close", go)), heard = {};
  let page, connection;
  for await (const line of createInterface({ input: child.stdout })) {
    const said = JSON.parse(line);
    Object.assign(heard, said);
    if (said.port) {
      page = openPage({ ports: { 47800: { port: said.port } } });
      connection = connectTakeTurn(new TinyGame().options());
    }
  }
  const code = await done;
  page?.close();
  expect(errors.replace(/.*(INFO|WARNING).*\n?/g, "")).toBe("");
  expect(code).toBe(0);
  expect([heard.tries, heard.pages]).toEqual([["1", "2"], 1]);
  expect(heard.tools).toContain("taketurn.reset");
  expect(heard.state.structuredContent).toMatchObject({ step: 0, crash: null });
  expect(heard.wrong_name.refused).toContain("[-32601] Tool not found: fly");
  expect(heard.wrong_argument.refused).toContain("[-32602] Invalid params: 'x' must be of type number");
  expect(heard.big).toBe("big answered 950 KB. The limit is 900 KB");
  expect(heard.full).toBe(900 * 1024 - 12);
  expect(heard.after).toBe(0);
  expect(connection.connected).toBe(false);
  // The page would look for the host for ever. Let it go.
  page.ports[47800] = () => Promise.resolve(Response.json({ error: "replaced" }));
  console.log(`  tries ${heard.tries}, 500 reads from Node: ${JSON.stringify(heard.read_ms)} ms`);
});
