// The calls the endpoint answers. The contract is in ENGINES.md.
import { readFileSync } from "node:fs";
import { afterEach, beforeEach, describe, expect, test } from "vitest";
import { build } from "../build.js";
import { connected, connectTakeTurn, openPage, sleep, until } from "./stub.js";
import { TinyGame } from "./tiny-game.js";

let game, host, page, connection, end;
const open = async (options = {}) => {
  game = new TinyGame(options);
  ({ host, page, connection, end } = await connected(game.options()));
};
const play = (steps) => { for (let n = 0; n < steps; n++) game.tick(); };
const text = ({ result }) => result.content[0].text;

test("the shipped file is the built source, under 6 KB, in ASCII, with no import", async () => {
  const shipped = readFileSync(new URL("../taketurn-endpoint.js", import.meta.url), "utf8").replaceAll("\r\n", "\n");
  expect(shipped).toBe(await build());
  expect(Buffer.byteLength(shipped)).toBeLessThan(6144);
  expect(shipped).toMatch(/^[\x00-\x7f]*$/);
  expect(shipped).not.toMatch(/\bimport\b/);
  console.log(`  size: ${Buffer.byteLength(shipped)} bytes`);
});

test("check 1: without taketurn=1 the page asks nothing, dials nothing, listens to nothing", async () => {
  for (const search of ["", "?taketurn=0", "?x=taketurn=1", "?taketurn=10"]) {
    const page = openPage({ address: `http://localhost:5173/${search}` });
    const connection = connectTakeTurn(new TinyGame().options());
    await sleep(120);
    page.close();
    expect({ ...connection }).toEqual({ acts: "driver", connected: false });
    expect([page.asked, page.sockets, page.listeners, page.lines]).toEqual([[], [], [], []]);
  }
});

describe("connected", () => {
  beforeEach(() => open());
  afterEach(() => end());

  test("tools/list has every call, each with a schema", async () => {
    const { tools } = (await host.ask("tools/list")).result;
    expect(tools.map((tool) => tool.name).sort()).toEqual([
      "big", "dash", "describe", "fails", "get_state", "get_tape", "list", "move", "reload", "reset", "set_acts", "slow", "strike",
      "taketurn.readiness", "taketurn.reset", "taketurn.state",
    ]);
    for (const tool of tools) expect(tool.inputSchema.type).toBe("object");
    const schema = (name) => tools.find((tool) => tool.name === name).inputSchema;
    expect(schema("move")).toEqual({ type: "object", properties: { x: { type: "number" }, z: { type: "number" } }, required: ["x", "z"] });
    expect(schema("reset")).toEqual({
      type: "object", required: [],
      properties: { seed: { type: "number", default: 1 }, level: { type: "number", default: 1, minimum: 1, maximum: 5 } },
    });
    expect((await host.ask("resources/list")).result).toEqual({ resources: [] });
  });

  test("describe answers in the design's shape", async () => {
    const answer = await host.get("describe");
    expect(Object.keys(answer)).toEqual(["name", "version", "about", "actions", "tools", "profile", "notes"]);
    expect(answer.about.luck).toEqual({ about: "0 to 99", low: 10, show: true });
    expect(answer.actions.move).toEqual({ about: "Walk. x and z from -1 to 1. Holds until changed", args: { x: { type: "number" }, z: { type: "number" } } });
    expect(answer.actions.dash.example).toEqual({});
    expect(answer.tools.reset.args.level.maximum).toBe(5);
    expect(answer.profile).toEqual(["taketurn.readiness", "taketurn.state", "taketurn.reset"]);
    expect(answer.notes).toEqual(["State moves between reads unless the game is held, paused or over"]);
    expect(JSON.stringify(answer)).not.toContain("set_acts");
  });

  test("an answer travels twice, and is always an object", async () => {
    const { result } = await host.call("strike", { x: 0.42 });
    expect(result).toEqual({ content: [{ type: "text", text: '{"at":{"u":0.42,"v":0.31}}' }], structuredContent: { at: { u: 0.42, v: 0.31 } }, isError: false });
    expect(await host.get("move", { x: 0, z: 0 })).toEqual({});
    expect(await host.get("slow", { ms: 1 })).toEqual({ value: 1 });
    expect(await host.get("list")).toEqual({ value: [null] });
    expect(await host.get("list", { of: "a" })).toEqual({ value: ["a"] });
  });

  test("check 7: a wrong name is -32601, a wrong argument is -32602 with its name, and the next call works", async () => {
    const code = async (ask) => { const { error } = await ask; return [error.code, error.message]; };
    expect(await code(host.call("fly"))).toEqual([-32601, "Tool not found: fly"]);
    expect(await code(host.call("constructor"))).toEqual([-32601, "Tool not found: constructor"]);
    expect(await code(host.ask("resources/write", { uri: "x" }))).toEqual([-32601, "Method not found: resources/write"]);
    expect(await code(host.ask("toString"))).toEqual([-32601, "Method not found: toString"]);
    expect(await code(host.call("move", { x: 1 }))).toEqual([-32602, "Invalid params: missing 'z'"]);
    expect(await code(host.call("move", { x: 1, z: "left" }))).toEqual([-32602, "Invalid params: 'z' must be of type number"]);
    expect(await code(host.call("move", { x: 1, z: null }))).toEqual([-32602, "Invalid params: 'z' must be of type number"]);
    expect(await code(host.call("move", [1, 2]))).toEqual([-32602, "Invalid params: arguments must be an object"]);
    expect(await code(host.call("list", { of: 4 }))).toEqual([-32602, "Invalid params: 'of' must be of type string or null"]);
    expect(await code(host.call("taketurn.reset", { seed: 1.5 }))).toEqual([-32602, "Invalid params: 'seed' must be of type integer"]);
    expect(game.inputs).toEqual([]);
    expect((await host.get("get_state")).step).toBe(0);
  });

  test("check 3: each refusal has its own line, and the world does not change", async () => {
    await host.get("dash");
    play(12);
    const before = game.hash(), lines = [];
    for (const [name, args] of [["dahs"], ["move", { x: "1", z: 0 }], ["dash"], ["reset", { level: 9 }], ["fails"]]) {
      const { result, error } = await host.call(name, args);
      if (result) expect(result.isError).toBe(true);
      lines.push(error?.message ?? result.content[0].text);
    }
    expect(game.hash()).toBe(before);
    play(600);
    const over = game.hash();
    const { result } = await host.call("move", { x: 1, z: 0 });
    lines.push(text({ result }));
    expect(result).toMatchObject({ isError: true, structuredContent: { error: "The run is over. Call reset" } });
    expect(game.hash()).toBe(over);
    expect(lines).toEqual([
      "Tool not found: dahs", "Invalid params: 'x' must be of type number", "Dash is not ready. Ready in 0.8 s",
      "This game has levels 1 to 5", "No luck today", "The run is over. Call reset",
    ]);
  });

  test("check 5: over 64 KB the text is short, over 900 KB it is an error, and the next call works", async () => {
    const KB = 1024;
    expect(text(await host.call("big", { bytes: 64 * KB }))).toHaveLength(64 * KB);
    const long = await host.call("big", { bytes: 64 * KB + 1 });
    expect(text(long)).toBe("Long answer. Read structuredContent");
    expect(long.result.structuredContent.value).toHaveLength(64 * KB - 11);
    expect((await host.call("big", { bytes: 900 * KB })).result.isError).toBe(false);
    const tooBig = await host.call("big", { bytes: 950 * KB });
    expect([tooBig.result.isError, text(tooBig)]).toEqual([true, "big answered 950 KB. The limit is 900 KB"]);
    expect((await host.get("get_state")).step).toBe(0);
    expect(Math.max(...host.log.map((line) => line.bytes ?? 0))).toBeLessThan(1024 * 1024);
  });

  test("check 8: the profile's three names, and the same fight from reset and taketurn.reset", async () => {
    expect(await host.get("taketurn.readiness")).toEqual({ ready: true });
    expect(await host.get("taketurn.state")).toEqual({ state: await host.get("get_state") });
    const fight = async (name, args) => {
      const answer = await host.get(name, args);
      expect(game.step).toBe(0);
      await host.get("move", { x: 1, z: -0.5 });
      play(300);
      return [answer, game.seed, game.level, game.hash()];
    };
    const [, , , ours] = await fight("reset", { seed: 7 });
    const [answer, seed, level, theirs] = await fight("taketurn.reset", { seed: 7 });
    expect([answer, seed, level]).toEqual([{ reset: true }, 7, 1]);
    expect(theirs).toBe(ours);
    const none = await fight("taketurn.reset");
    expect(none[1]).toBe(0);
    expect(none[3]).not.toBe(ours);
    console.log(`  reset {seed: 7} -> ${ours}, taketurn.reset {seed: 7} -> ${theirs}, no seed -> ${none[3]}`);
  });

  test("check 9: the state's text is made once a step, two reads in a step are equal, none is read in the draw", async () => {
    // Play in frames, as a page does: steps, then a draw that holds the thread. Reads land between frames.
    const seen = new Map();
    const frames = setInterval(() => {
      game.tick();
      game.drawing = true;
      for (const until = performance.now() + 4; performance.now() < until;);
      game.drawing = false;
    }, 1000 / 60);
    let reads = 0;
    for (const stop = Date.now() + 1000; Date.now() < stop; reads++) {
      const answer = text(await host.call("get_state"));
      const { step } = JSON.parse(answer);
      if (seen.has(step)) expect(answer).toBe(seen.get(step));
      seen.set(step, answer);
    }
    clearInterval(frames);
    expect(seen.size).toBeGreaterThan(6); // of about 60. A busy PC draws fewer
    expect(reads).toBeGreaterThan(seen.size);
    expect(game.readInDraw).toBe(0);
    expect(game.made).toBeLessThanOrEqual(game.step + 1);
    // The text itself: a getter counts how often the snapshot is walked.
    let walks = 0;
    game.snapshot = Object.freeze({ ...game.snapshot, player: { toJSON: () => { walks++; return { x: 1 }; } } });
    for (let n = 0; n < 10; n++) await host.call("get_state");
    expect(walks).toBe(1);
    console.log(`  ${reads} reads over ${seen.size} steps, ${game.made} snapshots for ${game.step} steps, 1 text for 10 reads of one step`);
  });

  test("a game that hands back its own live object is never read stale", async () => {
    await end();
    const world = { x: 0 };
    ({ host, page, connection, end } = await connected({ name: "Live", state: () => world }));
    expect((await host.get("get_state")).x).toBe(0);
    world.x = 5;
    expect((await host.get("get_state")).x).toBe(5);
  });

  test("answers come in order, one at a time, behind a slow one", async () => {
    const order = [];
    await Promise.all([["slow", { ms: 80 }], ["get_state"], ["describe"]].map(([name, args]) => host.call(name, args).then(() => order.push(name))));
    expect(order).toEqual(["slow", "get_state", "describe"]);
  });

  test("check 10: every message from the page answers an id, and a message with no id gets nothing", async () => {
    // The full minute runs with ENDPOINT_MINUTE=1.
    const seconds = process.env.ENDPOINT_MINUTE ? 60 : 3;
    host.write(host.live, { jsonrpc: "2.0", method: "tools/call", params: { name: "dash" } });
    host.write(host.live, "not json");
    const clock = setInterval(() => (game.over ? game.reset(1, 1) : game.tick()), 1000 / 60);
    const stop = Date.now() + seconds * 1000;
    let reads = 0, calls = 0;
    while (Date.now() < stop) {
      await host.get("get_state");
      if (++reads % 60 === 0) calls += (await host.call("move", { x: (reads / 60) % 2, z: 0 })) ? 1 : 0;
      await sleep(4);
    }
    clearInterval(clock);
    await sleep(100);
    const asked = host.log.filter((line) => line.from === "host" && line.method && line.id !== undefined).map((line) => line.id);
    const said = host.log.filter((line) => line.from === "page").map((line) => line.id);
    expect(said[0]).toBe(1);
    expect(said.slice(1)).toEqual(asked);
    expect(page.sent).toHaveLength(said.length);
    expect(game.dashAt).toBe(0);
    console.log(`  ${seconds} s of play: ${asked.length} asked (${reads} reads, ${calls} moves), ${said.length - 1} answered, 1 register, 0 others`);
  }, 90000);

  test("set_acts is kept on the connection", async () => {
    expect(connection.acts).toBe("driver");
    expect(await host.get("set_acts", { acts: "keys" })).toEqual({ acts: "keys" });
    expect(connection.acts).toBe("keys");
    expect(text(await host.call("set_acts", { acts: "mouse" }))).toBe("acts is driver, keys or both");
    expect(connection.acts).toBe("keys");
  });

  test("reload answers first, then loads the page again", async () => {
    expect(await host.get("reload")).toEqual({ reloading: true });
    expect(page.reloads).toBe(0);
    await until(() => page.reloads === 1);
  });

  test("a game with no reset gets one that reloads, and no taketurn.reset", async () => {
    await end();
    ({ host, page, connection, end } = await connected({ name: "Bare", state: () => ({}) }));
    expect(await host.get("get_state")).toEqual({ crash: null });
    const answer = await host.get("describe");
    expect(answer.version).toBe("0");
    expect(answer.profile).toEqual(["taketurn.readiness", "taketurn.state"]);
    expect(answer.tools.reset.about).toBeTruthy();
    expect((await host.call("taketurn.reset")).error.code).toBe(-32601);
    expect(await host.get("reset")).toEqual({ reloading: true });
    await until(() => page.reloads === 1);
  });

  test("ready says when the game can take a reset", async () => {
    await end();
    let loaded;
    ({ host, page, connection, end } = await connected({ name: "Loading", state: () => ({}), ready: () => loaded }));
    expect(await host.get("taketurn.readiness")).toEqual({ ready: false, detail: "loading" });
    loaded = true;
    expect(await host.get("taketurn.readiness")).toEqual({ ready: true });
  });
});

describe("a game that throws", () => {
  afterEach(() => end());

  test("on step 300: crash says so, reads and the tape still answer, the tape replays to the same place", async () => {
    await open({ throwAt: 300 });
    expect((await host.get("get_state")).crash).toBe(null);
    await host.get("move", { x: 1, z: 0 });
    // As a page does it: the loop throws, and the browser fires error with the file and line.
    const run = () => {
      try { play(600); } catch (error) {
        page.fire("error", { error, message: `Uncaught ${error}`, filename: "http://localhost:5173/src/rings.ts?t=17", lineno: 88, colno: 9 });
      }
    };
    run();
    const state = await host.get("get_state");
    expect(state.crash).toEqual({ message: "TypeError: ring is undefined", where: "rings.ts:88", at: "http://localhost:5173/src/rings.ts?t=17:88:9", step: 300, t: 5 });
    expect(state.step).toBe(300);
    expect((await host.get("taketurn.state")).state).toEqual(state);
    run();
    page.fire("unhandledrejection", { reason: "again" });
    page.fire("error", { message: "ResizeObserver loop completed with undelivered notifications." });
    expect((await host.get("get_state")).crash).toMatchObject({ message: "TypeError: ring is undefined", more: 2 });

    const tape = await host.get("get_tape"), hash = game.hash();
    expect(tape.steps).toBe(300);
    const again = new TinyGame({ throwAt: 300 });
    expect(() => { for (;;) { for (const [at, name, args] of tape.inputs) if (at === again.step) again.input(name, args); again.tick(); } }).toThrow("ring is undefined");
    expect([again.step, again.hash()]).toEqual([300, hash]);

    expect((await host.call("reset", { level: 9 })).result.isError).toBe(true);
    expect((await host.get("get_state")).crash).not.toBe(null);
    await host.get("reset");
    expect((await host.get("get_state")).crash).toBe(null);
    console.log(`  crash at step 300, hash ${hash}, replay ${again.hash()}`);
  });

  test("inside state: the last good state, with crash", async () => {
    await open();
    await host.get("get_state");
    const options = { name: "Broken", state: () => { if (broken) throw new Error("no hero"); return { a: 1 }; } };
    let broken = false;
    await end();
    ({ host, page, connection, end } = await connected(options));
    expect(await host.get("get_state")).toEqual({ a: 1, crash: null });
    broken = true;
    const state = await host.get("get_state");
    expect(state).toMatchObject({ a: 1, crash: { message: "Error: no hero", step: null, t: null } });
    expect(state.crash.where).toMatch(/^calls\.test\.js:\d+$/);
  });

  test("an error with nothing in it, and one that names its own step", async () => {
    await open();
    page.fire("error", { message: "Script error.", filename: "", lineno: 0 });
    expect((await host.get("get_state")).crash).toEqual({ message: "Script error.", where: null, step: 0, t: 0 });
    await host.get("taketurn.reset");
    page.fire("error", { error: Object.assign(new Error("boom"), { step: 42 }) });
    expect((await host.get("get_state")).crash).toMatchObject({ message: "Error: boom", step: 42 });
  });
});
