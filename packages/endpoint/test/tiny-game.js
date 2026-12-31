// A small game with no picture: fixed steps, a seed, a tape and a hash. One frozen snapshot after each step.
const hash = (text) => {
  let h = 0x811c9dc5;
  for (const c of text) h = Math.imul(h ^ c.charCodeAt(0), 0x01000193) >>> 0;
  return h.toString(16).padStart(8, "0");
};

export class TinyGame {
  made = 0;
  drawing = false;
  readInDraw = 0;
  hero = { x: 0, z: 0 };

  constructor({ throwAt = Infinity, last = 600 } = {}) {
    Object.assign(this, { throwAt, last });
    this.reset(1, 1);
  }

  reset(seed, level) {
    if (!Number.isInteger(level) || level < 1 || level > 5) throw new Error("This game has levels 1 to 5");
    Object.assign(this, { seed, level, step: 0, random: seed * 7919 + level + 1, move: { x: 0, z: 0 }, over: false, inputs: [], dashAt: 0, held: false });
    this.hero = { x: 0, z: 0 };
    this.#snapshot();
  }

  #snapshot() {
    this.made++;
    this.snapshot = Object.freeze({ player: { ...this.hero, dashReady: this.step >= this.dashAt }, luck: this.random % 100, step: this.step, time: this.step / 60, over: this.over, won: false, held: this.held });
  }

  input(name, args) {
    if (this.over) throw new Error("The run is over. Call reset");
    if (name === "dash" && this.step < this.dashAt) throw new Error(`Dash is not ready. Ready in ${((this.dashAt - this.step) / 60).toFixed(1)} s`);
    this.inputs.push([this.step, name, args]);
    if (name === "move") this.move = { x: args[0], z: args[1] };
    else {
      this.hero.x += 1;
      this.dashAt = this.step + 60;
    }
    this.#snapshot();
  }

  tick() {
    if (this.over || this.held) return;
    if (this.step === this.throwAt) throw new TypeError("ring is undefined");
    this.random = (this.random * 16807 + 1) % 2147483647;
    this.hero.x += this.move.x * 0.1 + (this.random % 7) / 1000;
    this.hero.z += this.move.z * 0.1;
    this.over = ++this.step >= this.last;
    this.#snapshot();
  }

  hash() { return hash(JSON.stringify([this.step, this.hero, this.random])); }
  tape() { return { seed: this.seed, level: this.level, steps: this.step, inputs: this.inputs.slice() }; }

  /** What the game gives connectTakeTurn(). */
  options() {
    return {
      name: "Tiny Game",
      version: "1.2.3",
      state: () => {
        if (this.drawing) this.readInDraw++;
        return this.snapshot;
      },
      about: { "player.x": "Meters to the right", luck: { about: "0 to 99", low: 10, show: true } },
      actions: {
        move: { about: "Walk. x and z from -1 to 1. Holds until changed", args: { x: "number", z: "number" }, run: (a) => this.input("move", [a.x, a.z]) },
        dash: { about: "Short burst. Works when player.dashReady is true", example: {}, run: () => this.input("dash", []) },
        strike: { about: "Hit a place", args: { x: "number" }, run: (a) => ({ at: { u: a.x, v: 0.31 } }) },
      },
      tools: {
        reset: {
          about: "Restart and go straight into play",
          args: { seed: { type: "number", default: 1 }, level: { type: "number", default: 1, minimum: 1, maximum: 5 } },
          run: (a) => this.reset(a.seed, a.level),
        },
        get_tape: { about: "The inputs of this run", run: () => this.tape() },
        big: { about: "An answer of this many bytes", args: { bytes: "integer" }, run: (a) => "x".repeat(a.bytes - 12) },
        slow: { about: "Answers late", args: { ms: "number" }, run: (a) => new Promise((go) => setTimeout(() => go(a.ms), a.ms)) },
        list: { about: "A list", args: { of: { type: ["string", "null"], default: null } }, run: (a) => [a.of] },
        fails: { about: "Always fails", run: async () => { throw new Error("No luck today"); } },
      },
    };
  }
}
