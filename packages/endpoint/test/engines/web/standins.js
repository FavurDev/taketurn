// Stand-ins for the engine objects that the three add-ons touch, and no more. Written from how each engine is known
// to behave, not from its code. A test that passes here still needs a look in the real engine.
import { readFileSync } from "node:fs";
import { connectTakeTurn, openPage, StubHost, until } from "../../stub.js";

const source = (path) => readFileSync(new URL(`../../../${path}`, import.meta.url), "utf8");

/** A page with a stub host on it. The endpoint asks for port 47800, and the stub's openPage sends that to a free one. */
export async function stage(address) {
  const host = await new StubHost().start();
  const page = openPage({ address, ports: { 47800: host } });
  const timers = [];
  return {
    host, page,
    every(ms, run) { timers.push(setInterval(run, ms)); },
    live: () => until(() => host.live),
    async end() {
      timers.forEach(clearInterval);
      await host.replace();
      page.close();
    },
  };
}

// RPG Maker MZ. The engine's names are globals there, so they are here.

export function rpgMaker({ share } = {}) {
  const world = { loaded: [], frames: 0, presses: [], printed: [], focus: false, broken: false };
  const g = globalThis;
  g.window = g;

  g.Input = {
    _currentState: {}, _before: {}, _latest: null, _time: 0,
    update() {
      if (this._currentState[this._latest]) this._time++;
      else this._latest = null;
      for (const [name, is] of Object.entries(this._currentState)) {
        if (is && !this._before[name]) { this._latest = name; this._time = 0; world.presses.push(name); }
        this._before[name] = is;
      }
    },
    isTriggered(name) { return this._latest === name && this._time === 0; },
    isPressed(name) { return Boolean(this._currentState[name]); },
  };

  // Windows
  g.Window_Base = class { convertEscapeCharacters(text) { return text.replace(/\\N\[1]/g, "Reid").replace(/\\/g, "\x1b"); } };
  g.Window_Selectable = class extends Window_Base {
    constructor(on = {}) { super(); Object.assign(this, { cursor: 0, active: true, on }); }
    isOpenAndActive() { return this.active; }
    maxItems() { return this.names.length; }
    select(index) { this.cursor = index; }
    isCurrentItemEnabled() { return this.names[this.cursor] !== "Continue"; }
    update() {
      if (!this.active) return;
      if (Input.isTriggered("down")) this.cursor = (this.cursor + 1) % this.maxItems();
      if (Input.isTriggered("ok") && this.isCurrentItemEnabled()) { this.active = false; this.on[this.names[this.cursor]]?.(); }
    }
  };
  g.Window_Command = class extends Window_Selectable {
    constructor(names, on) { super(on); this.names = names; }
    commandName(index) { return this.names[index]; }
  };
  g.Window_ItemList = class extends Window_Selectable {
    names = ["Potion", "Sword"];
    itemAt(index) { return { name: this.names[index] }; }
  };
  g.Window_NumberInput = class extends Window_Selectable { names = ["", "", ""]; };

  // Scenes
  g.Scene_Base = class {
    _windowLayer = { children: [] };
    create() {}
    isReady() { return true; }
    start() { this._started = this._active = true; }
    isStarted() { return Boolean(this._started); }
    stop() { this._active = false; }
    update() { if (this._active) for (const one of [...this._windowLayer.children]) one.update?.(); }
  };
  g.Scene_Boot = class extends Scene_Base {
    create() { DataManager.loadDataFile("$dataSystem", "System.json"); }
    start() { super.start(); DataManager.setupNewGame(); SceneManager.goto(Scene_Title); }
  };
  g.Scene_Title = class extends Scene_Base {
    create() {
      const begin = () => { DataManager.setupNewGame(); SceneManager.goto(Scene_Map); };
      this._windowLayer.children.push(new Window_Command(["New Game", "Continue"], { "New Game": begin }));
    }
  };
  g.Scene_Map = class extends Scene_Base {
    create() { g.$dataMap = null; this.wait = 3; }
    isReady() { // the map's file takes a few frames
      if (this.wait-- > 0) return false;
      g.$dataMap = {};
      $gamePlayer.arrive();
      return true;
    }
    update() {
      super.update();
      if (!this._active) return;
      if (world.broken) { world.broken = false; world.hero.level.up(); }
      $gamePlayer.update();
      if (Input.isTriggered("menu")) SceneManager.goto(Scene_Menu);
    }
  };
  g.Scene_MenuBase = class extends Scene_Base {
    update() { super.update(); if (Input.isTriggered("cancel")) SceneManager.goto(Scene_Map); }
  };
  g.Scene_Menu = class extends Scene_MenuBase { create() { this._windowLayer.children.push(new Window_ItemList()); } };
  g.Scene_Battle = class extends Scene_Base {};
  g.Scene_Gameover = class extends Scene_Base {};
  for (const name of Object.getOwnPropertyNames(g)) if (name.startsWith("Scene_")) Object.defineProperty(g[name], "name", { value: name });

  g.SceneManager = {
    _scene: null, _nextScene: null,
    goto(Scene) { this._nextScene = new Scene(); this._scene?.stop(); },
    clearStack() {},
    isSceneChanging() { return Boolean(this._nextScene); },
    isGameActive: () => world.focus,
    catchException(error) { world.printed.push(String(error)); world.stopped = true; },
    frame() {
      if (world.stopped) return;
      try {
        Graphics.frameCount++;
        world.frames++;
        Input.update();
        if (this._nextScene) { this._scene = this._nextScene; this._nextScene = null; this._scene.create(); }
        if (this._scene.isStarted()) { if (this.isGameActive()) this._scene.update(); }
        else if (this._scene.isReady()) this._scene.start();
      } catch (error) { this.catchException(error); }
    },
  };

  // The game's data and people
  g.Graphics = { frameCount: 0 };
  g.AudioManager = { stopAll() { world.quiet = true; } };
  g.BattleManager = { actor: () => world.choosing ?? null };
  g.$dataSystem = { gameTitle: "Reid's Quest" };
  g.$dataMapInfos = [null, { name: "Village" }, { name: "Cave" }];
  g.$dataMap = g.$gamePlayer = g.$gameMap = null;
  world.hero = { name: () => "Reid", hp: 450, mhp: 450, mp: 90, mmp: 90, level: 1, states: () => [{ name: "Poison" }] };
  world.bat = (name, hidden) => ({ name: () => name, hp: 200, mhp: 200, mp: 0, mmp: 0, states: () => [], isHidden: () => hidden });
  const event = (id, name, x, y, trigger, page = { trigger }) => ({ eventId: () => id, event: () => ({ name }), page: () => page, x, y });

  g.DataManager = {
    loadDataFile(name, file) { world.loaded.push(file); },
    setupNewGame() {
      Graphics.frameCount = 0;
      world.map = 0;
      g.$gameMessage = { text: "", hasText() { return Boolean(this.text); }, allText() { return this.text; }, speakerName: () => "\\C[2]Elder\\C[0]" };
      g.$gameParty = { members: () => [world.hero], gold: () => 120, inBattle: () => SceneManager._scene instanceof Scene_Battle };
      g.$gameTroop = { turnCount: () => 2, members: () => [world.bat("Bat A"), world.bat("Bat B", true)] };
      g.$gameMap = {
        mapId: () => world.map, width: () => 17, height: () => 13,
        distance: (x1, y1, x2, y2) => Math.abs(x1 - x2) + Math.abs(y1 - y2),
        events: () => [event(1, "Far", 16, 12, 0), event(2, "Elder", 8, 9, 0), event(3, "Door", 8, 7, 1), event(4, "Gone", 8, 8, 0, null)],
      };
      g.$gamePlayer = {
        x: 0, y: 0, to: [1, 8, 6, 2], turned: 2,
        reserveTransfer(...to) { this.to = to; },
        isTransferring() { return Boolean(this.to); },
        arrive() { if (this.to) { [world.map, this.x, this.y, this.turned] = this.to; this.to = null; } },
        direction() { return this.turned; }, isMoving: () => false, canMove: () => !$gameMessage.hasText(),
        canPass: (x, y, way) => way !== 8,
        update() {
          for (const [name, way, x, y] of [["left", 4, -1, 0], ["right", 6, 1, 0], ["up", 8, 0, -1], ["down", 2, 0, 1]]) {
            if (Input.isPressed(name)) { this.turned = way; this.x += x; this.y += y; }
          }
        },
      };
    },
  };

  (0, eval)(source("rpgmaker/TakeTurn.js")); // as a page runs a plugin: a plain script, not a module
  share?.(g.TakeTurn);
  SceneManager.goto(Scene_Boot);
  return world;
}

// GDevelop 5

export function gdevelop({ change = (text) => text } = {}) {
  const variables = (list) => {
    const all = new Map(list.map(({ name, value }) => [name, value]));
    return {
      has: (name) => all.has(name),
      get: (name) => ({ toJSObject: () => all.get(name), set: (value) => all.set(name, value) }),
      initFrom(data) { data.forEach(({ name, value }) => all.set(name, value)); },
    };
  };
  const pressed = new Set(), globals = [{ name: "Lives", value: 3 }];
  const world = { pressed, log: [], changes: [], runs: 0 };
  const input = {
    onKeyPressed(key) { pressed.add(key); world.log.push(`down ${key}`); },
    onKeyReleased(key) { pressed.delete(key); world.log.push(`up ${key}`); },
  };
  const make = (name) => {
    const hero = { x: 100, y: 420, getX() { return this.x; }, getY() { return this.y; } }, own = variables([{ name: "Score", value: 0 }]);
    const began = Date.now();
    return {
      hero, getName: () => name, getGame: () => game, getVariables: () => own,
      getInstancesOf: (of) => ({ Player: [hero], Enemy: [{ getX: () => 700, getY: () => 420 }, { getX: () => 900, getY: () => 420 }] })[of],
      getTimeManager: () => ({ getTimeFromStart: () => Date.now() - began }),
    };
  };
  const everywhere = variables(globals);
  const game = {
    getInputManager: () => input, getVariables: () => everywhere,
    getGameData: () => ({ properties: { name: "Blob Run" }, variables: globals }),
    getSceneAndExtensionsData: (name) => (["Level 1", "Title"].includes(name) ? {} : null),
    getSceneStack: () => ({ getCurrentScene: () => world.scene }),
  };
  globalThis.gdjs = { evtTools: { runtimeScene: { replaceScene(from, name, clear) {
    world.changes.push([name, clear]);
    world.next = () => { world.scene = null; setTimeout(() => { world.scene = make(name); }, 60); }; // its pictures load
  } } } };
  world.game = game;
  world.scene = make("Level 1");
  const code = new Function("runtimeScene", change(source("gdevelop/taketurn.js")));
  world.frame = () => {
    if (!world.scene) return;
    code(world.scene);
    world.runs++;
    if (pressed.has(39)) world.scene.hero.x += 4;
    world.next?.();
    world.next = null;
  };
  return world;
}

// Construct 3

export function construct() {
  const heard = {}, world = { controls: [], layouts: [] };
  const fire = (type) => (heard[type] ?? []).slice().forEach((run) => run());
  const hero = { x: 50, y: 300, behaviors: { Platform: { simulateControl(control) {
    if (!["left", "right", "jump"].includes(control)) throw new Error("invalid control");
    world.controls.push(control);
    if (control === "right") hero.x += 5;
  } } } };
  const runtime = {
    projectName: "Hopper", gameTime: 0, layout: null, globalVars: { Score: 7 },
    objects: { Player: { getAllInstances: () => [hero], getFirstInstance: () => hero } },
    addEventListener(type, run) { (heard[type] ??= []).push(run); },
    removeEventListener(type, run) { heard[type] = heard[type].filter((one) => one !== run); },
    goToLayout(to) { world.layouts.push(to); world.next = to; },
  };
  Object.assign(world, { runtime, hero, heard, async begin() {
    let startup;
    globalThis.runOnStartup = (run) => { startup = run; };
    // The import becomes an argument, so that no copy of the two files side by side is needed.
    const code = source("construct/taketurn.js").replace(/^import .*$/m, "");
    new Function("connectTakeTurn", code)(connectTakeTurn);
    await startup(runtime);
    runtime.layout = { name: "Layout 1" };
    fire("afterprojectstart");
  }, frame() {
    runtime.gameTime += 1 / 60;
    fire("tick");
    if (world.next) { runtime.layout = { name: world.next }; world.next = null; hero.x = 50; fire("afteranylayoutstart"); }
  } });
  return world;
}
