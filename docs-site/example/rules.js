// The whole game, with no picture and no clock in it. One call to step() is one sixtieth of a second.
// The same seed and the same inputs always give the same fight.

export const SEED = 1;
const WIN_STEPS = 30 * 60;
const EDGE = 10;

export function start(seed) {
  return {
    seed, chance: seed + 1, step: 0, over: false, won: false, killedBy: null,
    player: { x: 0, z: 4, health: 100, air: 0, rest: 0 },
    move: { x: 0, z: 0 },
    big: { x: 0, z: -6, wait: 0 },
    rollers: [],
    pack: null, packIn: 120,
  };
}

// Chance comes from the seed. Never use Math.random in a rule.
function random(game) {
  game.chance = (Math.imul(game.chance, 1664525) + 1013904223) >>> 0;
  return game.chance / 4294967296;
}

const far = (a, b) => Math.hypot(a.x - b.x, a.z - b.z);

function hurt(game, amount, by) {
  game.player.health = Math.max(0, game.player.health - amount);
  if (game.player.health === 0) Object.assign(game, { over: true, killedBy: by });
}

export function step(game, actions) {
  const { player, big } = game;
  for (const [name, x, z] of actions) {
    if (name === "move") game.move = { x, z };
    if (name === "jump" && player.air === 0 && player.rest === 0) Object.assign(player, { air: 30, rest: 60 });
  }
  if (player.air > 0) player.air -= 1;
  else if (player.rest > 0) player.rest -= 1;

  const long = Math.max(1, Math.hypot(game.move.x, game.move.z));
  player.x += (game.move.x / long) * 0.075;
  player.z += (game.move.z / long) * 0.075;
  const out = Math.hypot(player.x, player.z) / EDGE;
  if (out > 1) { player.x /= out; player.z /= out; }

  const near = far(player, big);
  if (near > 0.1) {
    big.x += ((player.x - big.x) / near) * 0.055;
    big.z += ((player.z - big.z) / near) * 0.055;
  }
  if (big.wait > 0) big.wait -= 1;
  else if (near < 1.4) { hurt(game, 30, "the big one"); big.wait = 60; }

  if (game.step % 45 === 40) {
    const from = random(game) * 2 * Math.PI;
    const roller = { x: Math.cos(from) * EDGE, z: Math.sin(from) * EDGE };
    const way = far(player, roller);
    game.rollers.push({ ...roller, dx: ((player.x - roller.x) / way) * 0.11, dz: ((player.z - roller.z) / way) * 0.11 });
  }
  for (const roller of game.rollers) {
    roller.x += roller.dx;
    roller.z += roller.dz;
    if (player.air === 0 && far(player, roller) < 0.8) { hurt(game, 20, "a roller"); roller.gone = true; }
  }
  game.rollers = game.rollers.filter((one) => !one.gone && Math.hypot(one.x, one.z) < EDGE + 1);

  if (game.pack && far(player, game.pack) < 1) {
    player.health = Math.min(100, player.health + 40);
    Object.assign(game, { pack: null, packIn: 180 });
  } else if (!game.pack && --game.packIn <= 0) {
    game.pack = { x: random(game) * 12 - 6, z: random(game) * 12 - 6 };
  }

  game.step += 1;
  if (!game.over && game.step === WIN_STEPS) Object.assign(game, { over: true, won: true });
}

const round = (value) => Math.round(value * 1000) / 1000;
const place = (one) => ({ x: round(one.x), z: round(one.z) });

// What the game shares. Plain data, and it changes nothing.
export function state(game) {
  return {
    player: { ...place(game.player), health: game.player.health, canJump: game.player.air === 0 && game.player.rest === 0 },
    big: place(game.big),
    rollers: game.rollers.map(place),
    pack: game.pack && place(game.pack),
    time: round(game.step / 60), step: game.step,
    over: game.over, won: game.won, killedBy: game.killedBy,
  };
}
