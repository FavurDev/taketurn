// A tape is the seed and every input, each with the step it landed on. Play it again and you get the same fight.
import { start, step, state, SEED } from "./rules.js";

export const BUILD = "1";
let game, inputs, waiting, tape, moved, firstStepAt, done, broke, kept;

export const now = () => game;

export function reset(seed = SEED, playing = null) {
  game = start(seed);
  [inputs, waiting, tape, firstStepAt, done, broke] = [[], [], playing, null, null, 0];
  moved = "";
  kept = { marks: [], states: [] };
}

// An action from a key or from the host waits here for the next step.
export function act(name, ...args) {
  if (tape) return;
  const key = name === "move" && args.join();
  if (key === moved) return;  // the same move again changes nothing
  if (name === "move") moved = key;
  waiting.push([name, ...args]);
}

// Call this 60 times a second. It is the one place that calls step().
export function tick() {
  if (game.over || done || broke) return;
  firstStepAt ??= Date.now();
  let actions = waiting;
  waiting = [];
  if (tape) actions = tape.inputs.filter(([at]) => at === game.step).map(([, name, args]) => [name, ...args]);
  for (const [name, ...args] of actions) inputs.push([game.step, name, args]);
  broke = 1;  // a step that throws stays on the tape, so a replay breaks the same way
  step(game, actions);
  broke = 0;
  if (tape?.marks) kept.marks.push(hash());
  if (tape?.states && game.step % tape.states === 0) kept.states.push([game.step, state(game)]);
  if (game.over || game.step === tape?.steps) done = result();
  else if (tape && game.step === tape.until) tape = null;  // from here on, live inputs again
}

export const control = () => (tape ? "tape" : "script");

export const getTape = () => ({ game: "rink", build: BUILD, seed: game.seed, level: 1, steps: game.step + broke, firstStepAt, inputs });

export function playTape(asked) {
  reset(asked.seed, asked);
  if (!asked.fast) return { started: true };
  const stop = asked.until || asked.steps;
  while (game.step < stop && !done) tick();
  return result();
}

export const result = () => ({
  done: Boolean(done || broke) || game.over, hash: hash(),
  summary: { won: game.won, seconds: state(game).time, killedBy: game.killedBy },
  ...(kept.marks.length ? { marks: kept.marks } : {}), ...(kept.states.length ? { states: kept.states } : {}),
});

// A short code made from everything in the game. Two runs that end the same have the same one.
function hash() {
  let code = 0x811c9dc5;
  for (const letter of JSON.stringify(game)) code = Math.imul(code ^ letter.charCodeAt(0), 0x01000193);
  return (code >>> 0).toString(16).padStart(8, "0");
}
