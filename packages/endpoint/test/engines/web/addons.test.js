// The add-ons for RPG Maker MZ, GDevelop and Construct, in stand-ins for the engines, against the stub host.
import { afterEach, beforeEach, expect, test } from "vitest";
import { sleep, until } from "../../stub.js";
import { ADDONS, embed, text } from "./embed.js";
import { construct, gdevelop, rpgMaker, stage } from "./standins.js";

const HOME = "http://127.0.0.1:8000/";
let on, was;
beforeEach(() => { was = new Set(Object.getOwnPropertyNames(globalThis)); });
afterEach(async () => {
  await on.end();
  expect(JSON.stringify([on.page.lines, on.page.asked, on.page.title])).not.toContain("stub-token");
  for (const name of Object.getOwnPropertyNames(globalThis)) if (!was.has(name)) delete globalThis[name];
});
const refused = async (name, args) => {
  const { result } = await on.host.call(name, args);
  expect(result.isError).toBe(true);
  return result.structuredContent.error;
};
const state = () => on.host.get("get_state");

test("each file says what it is, in ASCII, with today's endpoint inside", async () => {
  on = await stage(HOME);
  for (const [path, engine] of [["rpgmaker/TakeTurn.js", "RPG Maker MZ"], ["gdevelop/taketurn.js", "GDevelop 5"], ["construct/taketurn.js", "Construct 3"]]) {
    const all = text(path);
    expect(all.split("\n")[0]).toBe(`// TakeTurn endpoint 1.0.0 for ${engine}. MIT license. Does nothing unless the game is started with ?taketurn=1.`);
    expect(/^[\n\x20-\x7e]*$/.test(all), path).toBe(true);
  }
  for (const path of ADDONS) expect(text(path) === embed(path), `${path} is old. Run embed.js`).toBe(true);
  for (const path of ["gdevelop/README.md", "construct/README.md"]) expect(text(path).trim().split("\n").length).toBeLessThanOrEqual(25);
});

// RPG Maker MZ

const quest = async (address = `${HOME}?taketurn=1`, options) => {
  on = await stage(address);
  const world = rpgMaker(options);
  on.every(4, () => SceneManager.frame());
  return world;
};
const playing = async (options) => {
  const world = await quest(undefined, options);
  await on.live();
  await on.host.get("reset");
  return world;
};

test("RPG Maker: the header is one that the editor can read", async () => {
  on = await stage(HOME);
  const header = /\/\*:([\s\S]*?)\*\//.exec(text("rpgmaker/TakeTurn.js"))[1];
  expect(header.match(/@\w+/g)).toEqual(["@target", "@plugindesc", "@author", "@url", "@help"]);
  expect(header).toContain("@target MZ\n");
});

test("RPG Maker: asleep, it asks nobody and leaves the engine as it was", async () => {
  const world = await quest(HOME, { share: (it) => it.share("keys", () => 1) });
  const active = SceneManager.isGameActive;
  await sleep(300);
  expect(on.page.asked).toEqual([]);
  expect(on.page.listeners).toEqual([]);
  expect(active()).toBe(false);
  expect(world.loaded).toEqual(["System.json"]);
});

test("RPG Maker: from the title into a new game by choosing, as a player does", async () => {
  const world = await quest();
  await on.live();
  expect(on.host.asks[0].name).toBe("Reid's Quest");
  expect(world.loaded[0]).toMatch(/^System\.json\?\d+$/);
  await until(() => SceneManager._scene.isStarted());
  expect(await state()).toMatchObject({ scene: "title", map: null, player: null, choices: ["New Game", "Continue"], over: false, crash: null });
  expect(await refused("choose", { choice: "Continue" })).toBe("Continue cannot be chosen now");
  expect(await refused("choose", { choice: "Quit" })).toBe("No such choice. There are: New Game, Continue");
  expect(await refused("choose", { choice: 5 })).toMatch(/^No such choice/);
  await on.host.get("choose", { choice: "New Game" });
  await until(() => SceneManager._scene instanceof Scene_Map && SceneManager._scene.isStarted());
  const now = await state();
  expect(now).toMatchObject({
    scene: "map", map: { id: 1, name: "Village", width: 17, height: 13 }, gold: 120, message: null, choices: null, menu: false, battle: null,
    player: { x: 8, z: 6, direction: "down", moving: false, canMove: true, canGo: ["down", "left", "right"] },
    party: [{ name: "Reid", hp: 450, maxHp: 450, mp: 90, maxMp: 90, level: 1, states: ["Poison"] }],
  });
  expect(now.events).toEqual([ // the far one and the one without a page are left out
    { id: 3, name: "Door", x: 8, z: 7, away: 1, starts: "touch" }, { id: 2, name: "Elder", x: 8, z: 9, away: 3, starts: "ok" }]);
});

test("RPG Maker: move holds, a new move lets go of the old, and a tap asked twice is one press", async () => {
  const world = await playing();
  await on.host.get("move", { x: 1, z: 0.1 });
  await until(() => $gamePlayer.x > 12);
  expect($gamePlayer.y).toBe(6); // 0.1 is no key
  await on.host.get("move", { z: 1 });
  await until(() => $gamePlayer.y > 9);
  const { x } = $gamePlayer;
  await on.host.get("move", {});
  await sleep(40);
  const { y } = $gamePlayer;
  await sleep(40);
  expect([$gamePlayer.x, $gamePlayer.y]).toEqual([x, y]);
  world.presses.length = 0;
  on.host.call("ok");
  await on.host.call("ok");
  await sleep(500); // on a slow Mac a tap is held for longer than it asked for
  expect(world.presses).toEqual(["ok"]);
  await on.host.call("ok");
  await until(() => world.presses.length > 1);
  expect(world.presses).toEqual(["ok", "ok"]);
});

test("RPG Maker: the menu, a message, choices with codes in them, a battle and the end", async () => {
  const world = await playing();
  await on.host.get("menu");
  await until(() => SceneManager._scene instanceof Scene_Menu && SceneManager._scene.isStarted());
  expect(await state()).toMatchObject({ scene: "menu", menu: true, choices: ["Potion", "Sword"], player: { canMove: false } });
  await on.host.get("cancel");
  await until(() => SceneManager._scene instanceof Scene_Map && SceneManager._scene.isStarted());

  const layer = SceneManager._scene._windowLayer.children;
  $gameMessage.text = "Hello, \\C[6]\\N[1]\\C[0]!\\. Stay?\\^";
  let picked;
  layer.push(new Window_Command(["\\I[64]Yes", "No"], { No: () => { picked = "No"; } }));
  expect(await state()).toMatchObject({ message: { speaker: "Elder", text: "Hello, Reid! Stay?" }, choices: ["Yes", "No"], player: { canMove: false } });
  await on.host.get("choose", { choice: 1 });
  await until(() => picked);
  expect(await refused("choose", { choice: 0 })).toBe("There is nothing to choose now");
  layer.push(new Window_NumberInput());
  expect((await state()).choices).toBe(null);

  world.choosing = world.hero;
  SceneManager.goto(Scene_Battle);
  await until(() => SceneManager._scene instanceof Scene_Battle);
  expect((await state()).battle).toEqual({ turn: 2, choosing: "Reid", enemies: [{ name: "Bat A", hp: 200, maxHp: 200, mp: 0, maxMp: 0, states: [] }] });
  SceneManager.goto(Scene_Gameover);
  await until(() => SceneManager._scene instanceof Scene_Gameover);
  expect(await state()).toMatchObject({ over: true, battle: null });
});

test("RPG Maker: reset answers after the new game is there, on any map, and lets go", async () => {
  const world = await playing();
  await on.host.get("move", { x: 1 });
  await until(() => $gamePlayer.x > 10);
  await on.host.get("reset");
  const now = await state();
  expect(now).toMatchObject({ scene: "map", map: { id: 1 }, player: { x: 8, z: 6 } });
  expect(now.time).toBeLessThan(1);
  expect(world.quiet).toBe(true);
  await on.host.get("reset", { map: 2, x: 3, z: 4 });
  expect(await state()).toMatchObject({ map: { id: 2, name: "Cave" }, player: { x: 3, z: 4 } });
  await sleep(40);
  expect((await state()).player).toMatchObject({ x: 3, z: 4 });
  expect(await on.host.get("taketurn.reset", { seed: 4 })).toEqual({ reset: true });
  expect(await refused("reset", { map: 9, x: 1, z: 1 })).toBe("There is no map 9");
  expect(await refused("reset", { map: 2 })).toBe("Give map, x and z together, or none of them");
});

test("RPG Maker: between two maps the state stays whole", async () => {
  await playing();
  const before = await state();
  $gamePlayer.reserveTransfer(2, 1, 1, 2);
  $dataMap = null;
  expect(await state()).toEqual(before);
});

test("RPG Maker: an error that the engine catches is told as crash, and reset clears it", async () => {
  const world = await playing();
  await state(); // the host always reads once when it connects
  world.broken = true;
  await until(() => world.stopped);
  const { crash, player } = await state();
  expect(crash.message).toMatch(/TypeError.*up/);
  expect(crash.where).toMatch(/^standins\.js:\d+$/);
  expect(player.x).toBe(8);
  expect(world.printed.length).toBe(1);
  expect((await state()).crash).toEqual(crash);
  world.stopped = false;
  await on.host.get("reset");
  expect((await state()).crash).toBe(null);
});

test("RPG Maker: a value of the maker's own, before the game starts and while it plays", async () => {
  await playing({ share: (it) => it.share("keys", () => 2, "0 to 3") });
  TakeTurn.share("won", () => true);
  expect(await state()).toMatchObject({ keys: 2, won: true });
  expect((await on.host.get("describe")).about.keys).toBe("0 to 3");
});

test("RPG Maker: when the host goes, every button comes up and the game plays on", async () => {
  const world = await playing();
  await on.host.get("move", { x: 1 });
  await until(() => $gamePlayer.x > 9);
  on.host.live.raw.destroy();
  await until(() => !Input.isPressed("right"));
  const { frames } = world;
  await until(() => world.frames > frames + 5);
});

// GDevelop

const run = async (address = `${HOME}?taketurn=1`, options) => {
  on = await stage(address);
  const world = gdevelop(options);
  on.every(4, world.frame);
  return world;
};

test("GDevelop: asleep, it asks nobody", async () => {
  const world = await run(HOME);
  await until(() => world.runs > 20);
  expect(on.page.asked).toEqual([]);
  expect(world.game.taketurn).toBe(undefined);
});

test("GDevelop: it joins once, reads objects and variables, and presses the game's keys", async () => {
  const world = await run();
  await on.live();
  expect(on.host.asks[0].name).toBe("Blob Run");
  expect(await state()).toMatchObject({
    scene: "Level 1", player: { x: 100, z: 420 }, enemies: [{ x: 700, z: 420 }, { x: 900, z: 420 }], score: 0, over: false, crash: null });
  await on.host.get("move", { x: 1 });
  await on.host.get("move", { x: 1 });
  await until(() => world.scene.hero.x > 120);
  await on.host.get("move", { x: 0 });
  expect(world.log).toEqual(["down 39", "up 39"]);
  on.host.call("jump");
  await on.host.call("jump");
  await until(() => !world.pressed.size);
  expect(world.log.slice(2)).toEqual(["down 32", "up 32"]);
  await until(() => world.runs > 50);
  expect(on.host.asks.length).toBe(1);
});

test("GDevelop: reset waits for the new scene, puts the global variables back, and lets go", async () => {
  const world = await run(undefined, { change: (code) => code.replace('variable("Score")', 'variable("Lives")') });
  await on.live();
  world.game.getVariables().get("Lives").set(1);
  await on.host.get("move", { x: 1 });
  await until(() => world.scene.hero.x > 120);
  await on.host.get("reset");
  expect(await state()).toMatchObject({ player: { x: 100 }, score: 3 });
  expect(world.changes).toEqual([["Level 1", true]]);
  expect(world.pressed.size).toBe(0);
  world.scene = null; // the game changes scenes by itself: the last state stands
  expect(await state()).toMatchObject({ player: { x: 100 }, crash: null });
});

test("GDevelop: when the host goes, every key comes up", async () => {
  const world = await run();
  await on.live();
  await on.host.get("move", { x: 1 });
  on.host.live.raw.destroy();
  await until(() => world.log.includes("up 39"));
});

// Construct

const hop = async (address = `${HOME}?taketurn=1`) => {
  on = await stage(address);
  const world = construct();
  await world.begin();
  on.every(4, world.frame);
  return world;
};

test("Construct: asleep, it asks nobody and listens to nothing", async () => {
  const world = await hop(HOME);
  await sleep(100);
  expect(on.page.asked).toEqual([]);
  expect(world.heard).toEqual({});
});

test("Construct: it reads objects and variables, and simulates the behavior's controls", async () => {
  const world = await hop();
  await on.live();
  expect(on.host.asks[0].name).toBe("Hopper");
  expect(await state()).toMatchObject({ layout: "Layout 1", player: { x: 50, z: 300 }, enemies: [], score: 7, crash: null });
  await on.host.get("move", { x: 1 });
  await until(() => world.hero.x > 70);
  await on.host.get("move", { x: 0 });
  const { x } = world.hero;
  await sleep(40);
  expect(world.hero.x).toBe(x);
  world.controls.length = 0;
  await on.host.get("jump");
  await sleep(200);
  expect(new Set(world.controls)).toEqual(new Set(["jump"]));
  const { length } = world.controls;
  await sleep(40);
  expect(world.controls.length).toBe(length);
});

test("Construct: reset waits for the layout, and lets go. So does the end of the connection", async () => {
  const world = await hop();
  await on.live();
  await on.host.get("move", { x: 1 });
  await until(() => world.hero.x > 70);
  await on.host.get("reset");
  const now = await state();
  expect(now.player.x).toBe(50);
  expect(now.time).toBeLessThan(0.5);
  expect(world.layouts).toEqual(["Layout 1"]);
  await on.host.get("move", { x: 1 });
  on.host.live.raw.destroy();
  await until(() => on.host.asks.length > 1);
  await sleep(20);
  const { x } = world.hero;
  await sleep(40);
  expect(world.hero.x).toBe(x);
});
