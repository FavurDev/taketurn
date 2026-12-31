// TakeTurn endpoint 1.0.0 for Construct 3. MIT license. Does nothing unless the game is started with ?taketurn=1.
// It needs taketurn-endpoint.js beside it, in the Scripts folder of your project. The steps are in README.md.
import { connectTakeTurn } from "./taketurn-endpoint.js";

// ---- Change this part to fit your game ----

const PLAY = "Layout 1"; // the layout where play starts
const PLAYER = "Player"; // the object that the player steers
const BEHAVIOR = "Platform"; // the behavior that moves it, by its name on that object
const CONTROLS = ["left", "right", "jump"]; // for the 8 Direction behavior: ["left", "right", "up", "down"]

const share = (runtime) => ({
  player: every(runtime, PLAYER)[0] ?? null,
  enemies: every(runtime, "Enemy"),
  score: runtime.globalVars.Score ?? null,
  over: false, // such as: runtime.globalVars.Lives === 0
});
const about = { "player.x": "Pixels from the left", "player.z": "Pixels from the top" };

/** What a new game needs besides a fresh layout: your global variables, as they were at the start. */
const fresh = (runtime) => {
  // runtime.globalVars.Score = 0;
};

/** What the player can do besides walking and jumping. This one calls a function in your event sheet. */
const more = (runtime) => ({
  // shoot: { about: "Fire one shot", run: () => runtime.callFunction("Shoot") },
});

// ---- The rest stays as it is ----

/** Every object with this name. z is what Construct calls Y. */
function every(runtime, name) {
  return (runtime.objects[name]?.getAllInstances() ?? []).map(({ x, y }) => ({ x, z: y }));
}

function join(runtime) {
  const number = { type: "number", default: 0 };
  const down = new Map(); // control: when it comes up. Infinity is until move changes.
  let began = 0;

  const move = ({ x = 0, z = 0 }) => {
    const most = Math.max(Math.abs(x), Math.abs(z)); // a small part of a slanted direction is no key
    for (const [control, much] of [["left", -x], ["right", x], ["up", -z], ["down", z]]) {
      if (much > 0 && much >= most / 2) down.set(control, Infinity);
      else down.delete(control);
    }
  };
  const jump = () => { if (!down.has("jump")) down.set("jump", Date.now() + 100); }; // asked again, it is the same press

  const reset = async () => {
    down.clear();
    fresh(runtime);
    await new Promise((go, no) => {
      const late = setTimeout(no, 10000, new Error("The layout did not start in 10 s. Call reload"));
      const started = () => {
        clearTimeout(late);
        runtime.removeEventListener("afteranylayoutstart", started);
        go();
      };
      runtime.addEventListener("afteranylayoutstart", started);
      runtime.goToLayout(PLAY);
    });
    began = runtime.gameTime;
  };

  const link = connectTakeTurn({
    name: runtime.projectName || "Construct game",
    state: () => ({ layout: runtime.layout?.name ?? null, time: runtime.gameTime - began, ...share(runtime) }),
    about,
    actions: {
      move: {
        about: "Walk. From -1 to 1. Holds until changed. 0 stops",
        args: { x: number, ...(CONTROLS.includes("up") && { z: number }) },
        run: move,
      },
      ...(CONTROLS.includes("jump") && { jump: { about: "Jump, if on the ground", run: jump } }),
      ...more(runtime),
    },
    tools: { reset: { about: "Restart and go straight into play", run: reset } },
  });

  // Simulate control lasts for one tick, so it is asked again at each one while the control is down.
  runtime.addEventListener("tick", () => {
    if (!link.connected) down.clear(); // nobody steers any more
    const body = runtime.objects[PLAYER]?.getFirstInstance()?.behaviors[BEHAVIOR];
    for (const [control, until] of down) {
      if (Date.now() >= until) down.delete(control);
      else if (CONTROLS.includes(control)) body?.simulateControl(control);
    }
  });
}

runOnStartup((runtime) => {
  if (new URLSearchParams(globalThis.location?.search).get("taketurn") !== "1") return;
  runtime.addEventListener("afterprojectstart", () => join(runtime));
});
