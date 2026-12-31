// What a game may ask for: letGo, staysAwake and round in the endpoint, and the keys and the tape of taketurn-helpers.js.
import { createHash } from "node:crypto";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { gamePackage, holdKeys, recordTape } from "../taketurn-helpers.js";
import { connected, sleep, until } from "./stub.js";
import { TinyGame } from "./tiny-game.js";

let open;
const join = async (more = {}) => (open = await connected({ ...new TinyGame().options(), ...more }));
afterEach(async () => { await open?.end(); open = null; });

describe("the endpoint", () => {
  test("letGo is called before a reset, and when the host has left", async () => {
    const seen = [];
    const { host, connection } = await join({
      letGo: () => seen.push(`let go, connected ${connection2()}`),
      tools: { reset: { run: () => { seen.push("reset"); } } },
    });
    function connection2() { return open?.connection.connected ?? true; }
    await host.get("reset");
    expect(seen).toEqual(["let go, connected true", "reset"]);
    host.connect = ["starting"];
    host.live.raw.destroy();
    await until(() => !connection.connected);
    expect(seen).toEqual(["let go, connected true", "reset", "let go, connected false"]);
  });

  test("staysAwake: the game does not hear of a lost focus while the host plays, and a text field does", async () => {
    const { host, page, connection } = await join({ staysAwake: true });
    const stopped = (type, target = {}) => {
      const event = { target, stopImmediatePropagation: vi.fn() };
      page.fire(type, event);
      return event.stopImmediatePropagation.mock.calls.length > 0;
    };
    expect([stopped("blur"), stopped("visibilitychange")]).toEqual([true, true]);
    expect(stopped("blur", { tagName: "INPUT" })).toBe(false);
    await host.get("set_acts", { acts: "keys" });
    expect(stopped("blur"), "a person plays").toBe(false);
    await host.get("set_acts", { acts: "driver" });
    host.connect = ["starting"];
    host.live.raw.destroy();
    await until(() => !connection.connected);
    expect(stopped("blur"), "the host has left").toBe(false);
  });

  test("without staysAwake it listens to errors only", async () => {
    const { page } = await join();
    expect(page.listeners.map(([type]) => type)).toEqual(["error", "unhandledrejection"]);
  });

  test("round shortens the numbers of the state, and without it they stay", async () => {
    const state = () => ({ player: { x: 1.23456, z: -0.001 }, list: [2.5, 3.14159], name: "1.23456", none: null });
    const { host } = await join({ state, round: 2 });
    expect(await host.get("get_state")).toEqual({ player: { x: 1.23, z: 0 }, list: [2.5, 3.14], name: "1.23456", none: null, crash: null });
    await open.end();
    const again = await join({ state });
    expect((await again.host.get("get_state")).player).toEqual({ x: 1.23456, z: -0.001 });
  });

  test("play_tape clears a crash, as reset does", async () => {
    const { host, page } = await join({ tools: { reset: { run() {} }, play_tape: { run() {} } } });
    page.fire("error", { message: "ring is undefined", error: new TypeError("ring is undefined") });
    expect((await host.get("get_state")).crash.message).toContain("ring");
    await host.get("play_tape");
    expect((await host.get("get_state")).crash).toBeNull();
  });
});

describe("keys", () => {
  let sent, leave, keys;
  beforeEach(() => {
    vi.useFakeTimers();
    sent = [];
    vi.stubGlobal("KeyboardEvent", class { constructor(type, init) { Object.assign(this, { type }, init); } });
    vi.stubGlobal("addEventListener", (type, run) => { if (type === "pagehide") leave = run; });
    const target = { dispatchEvent: ({ type, code }) => sent.push(`${type.slice(3)} ${code}`) };
    keys = holdKeys({ left: "KeyA", right: "KeyD", up: "KeyW", down: "KeyS", target });
  });
  afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

  test("a tap is one press, however often it is asked", () => {
    for (let n = 0; n < 10; n++) { keys.press("Space"); vi.advanceTimersByTime(9); }
    expect(sent).toEqual(["down Space"]);
    vi.advanceTimersByTime(20);
    expect(sent).toEqual(["down Space", "up Space"]);
    keys.press("Space");
    expect(sent).toHaveLength(3);
  });

  test("hold lasts its seconds, and a second ask changes nothing", () => {
    keys.hold("KeyJ", 1);
    vi.advanceTimersByTime(900);
    keys.hold("KeyJ", 1);
    vi.advanceTimersByTime(99);
    expect(sent).toEqual(["down KeyJ"]);
    vi.advanceTimersByTime(1);
    expect(sent).toEqual(["down KeyJ", "up KeyJ"]);
  });

  test("move holds until it changes, lets go of the old key first, and 0 stops", () => {
    keys.move({ x: 1, z: 0.1 });
    keys.move({ x: 1, z: 0.1 });
    vi.advanceTimersByTime(60000);
    expect(sent).toEqual(["down KeyD"]);
    keys.move({ x: -0.7, z: -0.7 });
    expect(sent.slice(1)).toEqual(["up KeyD", "down KeyA", "down KeyW"]);
    keys.move({ x: 0, z: 0 });
    expect(sent.slice(4)).toEqual(["up KeyA", "up KeyW"]);
  });

  test("a key that was tapped and then walks stays down", () => {
    keys.press("KeyD");
    keys.move({ x: 1 });
    vi.advanceTimersByTime(1000);
    expect(sent).toEqual(["down KeyD"]);
  });

  test("letGo lifts every key once, and so does leaving the page", () => {
    keys.move({ x: 1 });
    keys.hold("Space", 5);
    keys.letGo();
    keys.letGo();
    vi.advanceTimersByTime(6000);
    expect(sent).toEqual(["down KeyD", "down Space", "up KeyD", "up Space"]);
    keys.press("Space");
    leave();
    expect(sent.at(-1)).toBe("up Space");
  });

  test("a press says code, key and number, as a real one does", () => {
    const events = [];
    const all = holdKeys({ target: { dispatchEvent: (event) => events.push(event) } });
    for (const code of ["KeyA", "Digit1", "Space", "ArrowLeft", "ShiftLeft", "Enter"]) all.press(code);
    expect(events.map(({ code, key, keyCode }) => [code, key, keyCode])).toEqual([
      ["KeyA", "a", 65], ["Digit1", "1", 49], ["Space", " ", 32], ["ArrowLeft", "ArrowLeft", 37], ["ShiftLeft", "Shift", 16], ["Enter", "Enter", 13]]);
    expect(events.every((event) => event.bubbles)).toBe(true);
  });
});

describe("the tape", () => {
  /** A game that knows nothing of a tape: a hero, a danger that the seed moves, and an end. */
  const make = ({ breaksAt = Infinity, last = 300, ...more } = {}) => {
    let game;
    const tape = recordTape({
      version: "7",
      start: (seed) => { game = { x: 0, by: 0, jumps: 0, steps: 0, luck: seed }; },
      input: (name, x) => { if (name === "move") game.by = x; else game.jumps++; },
      step: () => {
        if (game.steps === breaksAt) throw new TypeError("ring is undefined");
        game.luck = (game.luck * 16807 + 1) % 2147483647;
        game.x += game.by * 0.1 + (game.luck % 7) / 1000;
        game.steps++;
      },
      state: () => ({ x: game.x, jumps: game.jumps, time: game.steps / 60, over: game.steps >= last, won: game.jumps > 0 }),
      ...more,
    });
    return tape;
  };
  const run = (tape, steps) => { for (let n = 0; n < steps; n++) tape.tick(); };
  const live = (tape) => {
    tape.reset({ seed: 9 });
    tape.act("move", 1);
    run(tape, 40);
    for (let n = 0; n < 5; n++) tape.act("move", 1);
    tape.act("jump");
    run(tape, 60);
    tape.act("move", -0.33333);
  };
  const again = (tape, more = {}) => tape.tools.play_tape.run({ ...tape.tools.get_tape.run(), fast: true, until: 0, speed: 1, ...more });

  test("a run played again ends the same, and another seed does not", async () => {
    const tape = make();
    live(tape);
    run(tape, 500);
    const saved = tape.tools.get_tape.run(), first = tape.tools.tape_result.run();
    expect(saved).toMatchObject({ build: "7", seed: 9, level: 1, steps: 300, stepsPerSecond: 60 });
    expect(saved.inputs).toEqual([[0, "move", [1]], [40, "jump", []], [100, "move", [-0.333]]]);
    expect(first).toMatchObject({ done: true, summary: { won: true, seconds: 5, killedBy: null } });
    expect(await again(tape)).toEqual(first);
    expect(tape.tools.get_tape.run()).toMatchObject({ steps: 300, inputs: saved.inputs });
    expect((await tape.tools.play_tape.run({ ...saved, seed: 10, fast: true })).hash).not.toBe(first.hash);
  });

  test("a run that was stopped early ends at its own last step", async () => {
    const tape = make();
    live(tape);
    run(tape, 20);
    const saved = tape.tools.get_tape.run(), { hash } = tape.tools.tape_result.run();
    expect(tape.tools.tape_result.run().done).toBe(false);
    for (let n = 0; n < 3; n++) expect(await tape.tools.play_tape.run({ ...saved, fast: true })).toMatchObject({ done: true, hash });
    run(tape, 30);
    expect(tape.state().step).toBe(120);
  });

  test("marks and states name each step", async () => {
    const tape = make();
    live(tape);
    const { marks, states } = await again(tape, { marks: true, states: 60 });
    expect(marks).toHaveLength(100);
    expect(marks[0]).toMatch(/^[0-9a-f]{8}$/);
    expect(states.map(([step]) => step)).toEqual([60]);
    expect((await again(tape)).marks).toBeUndefined();
  });

  test("states go on after until has handed over", async () => {
    const tape = make();
    live(tape);
    run(tape, 200);
    const saved = tape.tools.get_tape.run();
    await tape.tools.play_tape.run({ ...saved, until: 50, states: 20 });
    run(tape, 70);
    expect(tape.state()).toMatchObject({ step: 70, control: "script" });
    expect(tape.tools.tape_result.run().states.map(([step]) => step)).toEqual([20, 40, 60]);
  });

  test("until hands over to live inputs, and the joined tape plays to the same end", async () => {
    const tape = make();
    live(tape);
    run(tape, 200);
    const saved = tape.tools.get_tape.run();
    expect(await tape.tools.play_tape.run({ ...saved, until: 50, speed: 1 })).toEqual({ started: true });
    run(tape, 10);
    tape.act("jump");
    expect(tape.state()).toMatchObject({ step: 10, control: "tape", jumps: 0 });
    run(tape, 40);
    expect(tape.state()).toMatchObject({ step: 50, control: "script", jumps: 1 });
    tape.act("move", 0);
    run(tape, 400);
    const joined = tape.tools.get_tape.run(), { hash } = tape.tools.tape_result.run();
    expect(joined.inputs).toEqual([[0, "move", [1]], [40, "jump", []], [50, "move", [0]]]);
    expect((await tape.tools.play_tape.run({ ...joined, fast: true })).hash).toBe(hash);
  });

  test("a slow replay takes more calls and ends the same", async () => {
    const tape = make();
    live(tape);
    const { hash } = tape.tools.tape_result.run(), saved = tape.tools.get_tape.run();
    await tape.tools.play_tape.run({ ...saved, speed: 0.25 });
    run(tape, 396);
    expect([tape.state().step, tape.tools.tape_result.run().done]).toEqual([99, false]);
    run(tape, 4);
    expect(tape.tools.tape_result.run()).toMatchObject({ done: true, hash });
  });

  test("a step that throws stays on the tape, and a replay breaks at the same step", async () => {
    const told = vi.fn();
    vi.stubGlobal("reportError", told);
    const tape = make({ breaksAt: 70 });
    tape.reset({ seed: 3 });
    expect(() => run(tape, 100)).toThrow("ring is undefined");
    run(tape, 5);
    const saved = tape.tools.get_tape.run(), first = tape.tools.tape_result.run();
    expect([saved.steps, first.done]).toEqual([71, true]);
    expect(await tape.tools.play_tape.run({ ...saved, fast: true })).toEqual(first);
    expect(told).toHaveBeenCalledTimes(1);
    vi.unstubAllGlobals();
  });

  test("the game's own ending plays on after over, and is not on the tape", () => {
    const step = vi.fn();
    const tape = make({ step, state: () => ({ over: step.mock.calls.length >= 3 }) });
    run(tape, 10);
    expect(step).toHaveBeenCalledTimes(10);
    expect(tape.tools.get_tape.run().steps).toBe(3);
  });

  test("a level is asked for only when the game has levels, and a long tape lets the page breathe", async () => {
    expect(Object.keys(make().tools.reset.args)).toEqual(["seed"]);
    const seen = [];
    const tape = make({ start: (seed, level) => { seen.push([seed, level]); }, step: () => {}, state: () => ({}), input: () => {} });
    expect(Object.keys(tape.tools.reset.args)).toEqual(["seed", "level"]);
    const start = (seed = 1, level = 1) => { seen.push([seed, level]); }; // JavaScript does not count values with a default
    expect(Object.keys(make({ start, levels: true }).tools.reset.args)).toEqual(["seed", "level"]);
    let breaths = 0;
    const clock = setInterval(() => breaths++, 1);
    expect(await tape.tools.play_tape.run({ seed: 4, level: 2, steps: 300000, inputs: [], fast: true, marks: true })).toMatchObject({ done: true });
    clearInterval(clock);
    expect(seen.at(-1)).toEqual([4, 2]);
    expect(breaths).toBeGreaterThan(1);
  });

  test("with the endpoint: the host resets, reads, records and plays again", async () => {
    const tape = make();
    const { host } = await join({
      state: tape.state,
      actions: { move: { args: { x: "number" }, run: ({ x }) => tape.act("move", x) } },
      tools: tape.tools,
    });
    await host.get("reset", { seed: 5 });
    await host.get("move", { x: 1 });
    run(tape, 60);
    await sleep(1);
    expect(await host.get("get_state")).toMatchObject({ step: 60, control: "script", over: false, crash: null });
    const { hash } = await host.get("tape_result"), { seed, steps, inputs } = await host.get("get_tape");
    expect(await host.get("play_tape", { seed, level: 1, steps, inputs, fast: true })).toMatchObject({ done: true, hash });
  });
});

describe("gamePackage", () => {
  const zip = new Uint8Array(70000).map((_, n) => n * 7);

  test("offers a manifest and an archive that fit each other, and loads the file once, when it is asked", async () => {
    const load = vi.fn(async () => new Response(zip));
    vi.stubGlobal("fetch", load);
    const both = gamePackage("./kit.zip");
    expect(both.map(({ uri }) => uri)).toEqual(["taketurn://package/v1/manifest", "taketurn://package/v1/archive"]);
    expect(load).not.toHaveBeenCalled();
    const [manifest, archive] = await Promise.all(both.map((one) => one.read()));
    expect(JSON.parse(manifest)).toEqual({ size: zip.length, sha256: createHash("sha256").update(zip).digest("hex") });
    expect(Buffer.from(archive, "base64").equals(Buffer.from(zip))).toBe(true);
    expect(load).toHaveBeenCalledTimes(1);
    expect(JSON.parse(await gamePackage(zip)[0].read())).toEqual(JSON.parse(manifest));
  });

  test("a file that is not there says so, and is asked for again", async () => {
    const load = vi.fn(async () => new Response("", { status: 404 }));
    vi.stubGlobal("fetch", load);
    const [manifest] = gamePackage("./kit.zip");
    await expect(manifest.read()).rejects.toThrow("no package at ./kit.zip: 404");
    await expect(manifest.read()).rejects.toThrow("404");
    expect(load).toHaveBeenCalledTimes(2);
    vi.unstubAllGlobals();
  });

  test("with the endpoint: the list names them, and a read answers the text", async () => {
    const { host } = await join({ state: () => ({}), resources: gamePackage(zip) });
    const { result } = await host.ask("resources/list");
    expect(result.resources).toEqual(gamePackage(zip).map(({ uri, name, mimeType }) => ({ uri, name, mimeType })));
    const read = await host.ask("resources/read", { uri: result.resources[1].uri });
    expect(Buffer.from(read.result.contents[0].text, "base64").equals(Buffer.from(zip))).toBe(true);
    expect((await host.ask("resources/read", { uri: "nothing" })).error.code).toBe(-32603);
  });
});
