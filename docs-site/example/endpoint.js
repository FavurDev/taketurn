import { connectTakeTurn } from "./taketurn-endpoint.js";
import { state } from "./rules.js";
import * as tape from "./tape.js";

let held = false;
export const isHeld = () => held;

connectTakeTurn({
  name: "Rink",
  version: tape.BUILD,
  state: () => ({ ...state(tape.now()), control: tape.control(), held }),
  about: {
    "player.health": "0 to 100. The player dies at 0",
    "big": "Chases the player. It hurts within 1.4",
    "rollers": "They cross the rink in a straight line. Jump over them",
    "pack": "Gives 40 health. Empty while there is none",
    "time": "Seconds. The player wins at 30",
  },
  actions: {
    move: { about: "Walk. x and z from -1 to 1. Holds until changed", args: { x: "number", z: "number" }, run: (a) => tape.act("move", a.x, a.z) },
    jump: { about: "Jump over a roller", run: () => tape.act("jump") },
  },
  tools: {
    reset: { about: "Restart and go straight into play", args: { seed: { type: "number", default: 1 } }, run: (a) => { held = false; tape.reset(a.seed ?? 1); } },
    hold: { about: "Stop the world, or let it go on", args: { on: "boolean" }, run: (a) => { held = a.on; } },
    get_tape: { about: "The inputs of this attempt", run: () => tape.getTape() },
    play_tape: {
      about: "Play a tape again",
      args: {
        seed: "number", level: { type: "number", default: 1 }, steps: "number", inputs: { type: "array" },
        fast: { type: "boolean", default: false }, until: { type: "number", default: 0 }, speed: { type: "number", default: 1 },
        marks: { type: "boolean", default: false }, states: { type: "number", default: 0 },
      },
      run: (a) => tape.playTape(a),
    },
    tape_result: { about: "How the tape ended", run: () => tape.result() },
  },
});
