// Finding the host, registering, trying again and coming back. The contract is in ENGINES.md.
import { afterEach, expect, test } from "vitest";
import { connectTakeTurn, openPage, sleep, StubHost, until } from "./stub.js";
import { TinyGame } from "./tiny-game.js";

let page, host;
const start = async (setup = {}, game = new TinyGame()) => {
  host = await new StubHost(setup).start();
  page = openPage({ ...setup, ports: setup.ports?.(host) ?? { 47800: host } });
  return connectTakeTurn(game.options());
};
const tries = () => host.asks.map((ask) => ask.try);
const gap = (n) => host.asks[n].at - host.asks[n - 1].at;

afterEach(async () => {
  await host.replace();
  page.close();
  const everything = JSON.stringify([page.lines, page.asked, page.title]);
  expect(everything).not.toContain("stub-token");
});

test("the first ask, and register as the first message", async () => {
  const connection = await start();
  expect(connection).toEqual({ acts: "driver", connected: false });
  await until(() => connection.connected);
  expect(host.asks[0]).toMatchObject({ name: "Tiny Game", title: "My Game", try: "1" });
  expect(host.asks[0].page).toMatch(/^\w{6,}$/);
  expect(host.asks[0]).not.toHaveProperty("waiting");
  expect(page.sockets).toEqual([`ws://127.0.0.1:${host.port}/ttic/v1`]);
  expect(host.sockets[0].frames[0]).toEqual({
    jsonrpc: "2.0", id: 1, method: "taketurn/register",
    params: { sessionId: "ses_1", token: "stub-token-not-a-real-one", protocolVersion: [1], application: { name: "Tiny Game", version: "1.2.3", language: "javascript" } },
  });
});

test("the host on another port, behind something that is not a host", async () => {
  const stranger = await new StubHost({ connect: ["stranger"] }).start();
  const connection = await start({ ports: (host) => ({ 47800: stranger, 47803: host }) });
  await until(() => connection.connected);
  expect(page.asked.map((ask) => ask.port)).toEqual([47800, 47801, 47802, 47803]);
  await stranger.stop();
});

test("with a port in the address, that host and no other", async () => {
  const other = await new StubHost().start();
  const connection = await start({ address: "http://localhost:5173/?taketurn=1&taketurn_port=47950", ports: (host) => ({ 47800: other, 47950: host }) });
  await until(() => connection.connected);
  expect(page.asked.map((ask) => ask.port)).toEqual([47950]);
  await host.replace();
  page.close();
  await start({ address: "http://localhost:5173/?taketurn=1&taketurn_port=x", ports: () => ({}) });
  await sleep(50);
  expect(page.asked.map((ask) => ask.port), "a word is no port").toEqual([...Array(10).keys()].map((n) => 47800 + n));
  page.ports[47800] = host;  // so that it is told to stop, as every page here is
  await until(() => host.asks.length);
  await other.stop();
});

test("a host that starts late is found, at a 2 s pace, with nothing in the console", async () => {
  const connection = await start({ ports: () => ({}) });
  await sleep(2500);
  expect(page.asked.map((ask) => ask.port)).toEqual([...Array(20).keys()].map((n) => 47800 + (n % 10)));
  expect(page.asked[10].at - page.asked[9].at).toBeGreaterThan(1900);
  page.ports[47800] = host;
  await until(() => connection.connected);
  expect(page.lines).toEqual([]);
});

for (const [what, register, wait] of [["never registers", "silent", 5000], ["has a wrong token", "token", 0], ["drops before it registers", "drop", 0], ["is refused", "refuse", 0]]) {
  test(`check 6: a socket that ${what} is closed, and the page connects on try 2`, async () => {
    const connection = await start({ register: [register, "ok"] });
    await until(() => connection.connected);
    expect(tries()).toEqual(["1", "2"]);
    expect(host.asks[1].page).toBe(host.asks[0].page);
    expect(gap(1)).toBeGreaterThan(wait + 230);
    expect(gap(1)).toBeLessThan(wait + 900);
    if (register !== "refuse") expect(host.sockets[0].closedAt).toBeTruthy();
    expect(host.live.frames[0].params.sessionId).toBe("ses_2");
    console.log(`  ${what}: tries ${tries()}, ${gap(1)} ms apart`);
  });
}

test("check 6: -32600 is logged once, and the page stops until it is reloaded", async () => {
  const connection = await start({ register: ["bad"] });
  await until(() => page.lines.length);
  await sleep(2600);
  expect([connection.connected, host.asks.length]).toEqual([false, 1]);
  expect(page.lines).toEqual(["TakeTurn: The host refused this file: Unsupported protocol version"]);
});

test("three tries, then the 2 s pace, and it still connects later", async () => {
  const connection = await start({ register: ["token", "token", "token", "token", "ok"] });
  await until(() => connection.connected);
  expect(tries()).toEqual(["1", "2", "3", "3", "3"]);
  expect([gap(1) < 900, gap(2) < 900, gap(3) > 1900, gap(4) > 1900]).toEqual([true, true, true, true]);
  expect(new Set(host.asks.map((ask) => ask.page)).size).toBe(1);
});

test("check 4: cut while move is held. The hero stops, the game plays on, a new host joins the same run", async () => {
  const game = new TinyGame({ last: 100000 });
  const connection = await start({}, game);
  await until(() => connection.connected);
  let was = false;
  const clock = setInterval(() => {
    // The game's own part, as the design asks: let go when the connection goes.
    if (was && !connection.connected) game.input("move", [0, 0]);
    was = connection.connected;
    game.tick();
  }, 1000 / 60);
  await host.get("reset", { seed: 7 });
  await host.get("move", { x: 1, z: 1 });
  await sleep(200);
  const old = host;
  await old.stop();
  await until(() => !connection.connected);
  await sleep(60);
  const [z, step] = [game.hero.z, game.step];
  expect(z).toBeGreaterThan(0);
  await sleep(300);
  expect(game.hero.z).toBe(z);
  expect(game.step).toBeGreaterThan(step);

  host = page.ports[47800] = await new StubHost().start();
  await until(() => connection.connected);
  expect(host.asks[0]).toMatchObject({ page: old.asks[0].page, try: "1" });
  const state = await host.get("get_state");
  expect(state.step).toBeGreaterThan(step);
  await host.get("move", { x: 0, z: -1 });
  await sleep(100);
  clearInterval(clock);
  const tape = await host.get("get_tape");
  expect([tape.seed, tape.inputs.map(([, , args]) => args)]).toEqual([7, [[1, 1], [0, 0], [0, -1]]]);
  const again = new TinyGame({ last: 100000 });
  again.reset(tape.seed, tape.level);
  for (let n = 0; n < tape.steps; n++) {
    for (const [at, name, args] of tape.inputs) if (at === n) again.input(name, args);
    again.tick();
  }
  expect(again.hash()).toBe(game.hash());
  console.log(`  ${tape.steps} steps over two hosts, hash ${game.hash()}, replay ${again.hash()}`);
});

test("replaced: the page stops until it is reloaded", async () => {
  await start({ connect: ["replaced"] });
  await sleep(2500);
  expect(host.asks.length).toBe(1);
});

test("ambiguous: the code goes into the title, and the title comes back", async () => {
  const connection = await start({ connect: ["ambiguous", "ambiguous", "ok"] });
  await until(() => connection.connected);
  expect(host.asks.map((ask) => ask.title)).toEqual(["My Game", "My Game tt-4821", "My Game tt-4821"]);
  expect(tries()).toEqual(["1", "1", "1"]);
  expect(page.title).toBe("My Game");
});

test("starting: asks again in 1 s", async () => {
  const connection = await start({ connect: ["starting", "ok"] });
  await until(() => connection.connected);
  expect(gap(1)).toBeGreaterThan(950);
  expect(gap(1)).toBeLessThan(1600);
});

test("an address that is not allowed: the fix is logged once, and it asks every 10 s", async () => {
  const connection = await start({ connect: ["origin", "origin", "ok"] });
  await until(() => connection.connected, 25000);
  expect(page.lines).toEqual(["TakeTurn: This address is not allowed yet. Run: taketurn-host allow https://game.example"]);
  expect(gap(1)).toBeGreaterThan(9900);
}, 40000);
