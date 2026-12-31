// TakeTurn endpoint: the types of taketurn-helpers.js, for TypeScript. MIT license.
import type { Resource, Tool } from "./taketurn-endpoint.js";

export interface Keys {
  /** One tap of 0.1 s. Asked again while the key is down, it is the same press. */
  press(code: string): void;
  /** Hold a key for some seconds. Asked again while it is down, nothing changes. */
  hold(code: string, seconds: number): void;
  /** Walk with the keys left, right, up and down. x and z from -1 to 1. Holds until it changes, and 0 stops. */
  move(axes: { x?: number; z?: number }): void;
  /** Every key comes up. Give it to connectTakeTurn as letGo. */
  letGo(): void;
}

/** Presses keys by their code, such as "KeyA", "Space" or "ArrowLeft". target gets the events: the page's body if left out. */
export function holdKeys(keys?: { left?: string; right?: string; up?: string; down?: string; target?: EventTarget }): Keys;

export interface TapeOptions {
  /** The version of your game. A saved run replays only on the same one. */
  version?: string;
  /** 60 if left out. */
  stepsPerSecond?: number;
  /** Begin a run. Every random choice comes from the seed. */
  start(seed: number, level: number): void;
  /** Say true when the game has levels. If left out, they are found by the second value of start, but not when that has a default. */
  levels?: boolean;
  /** Do one input, such as input("move", 1, 0). */
  input(name: string, ...args: any[]): void;
  /** Move the game on by one step, always of the same length. */
  step(): void;
  /** What you share. Only values of the game, so no clock of the computer. */
  state(): Record<string, any>;
}

export interface Tape {
  /** An action, from the host or from the player's own keys. It waits for the next step. Numbers and text only. */
  act(name: string, ...args: any[]): void;
  /** Call this in place of your step, once for every step. */
  tick(): void;
  reset(run?: { seed?: number; level?: number }): void;
  /** Your state, with step and control. Give it to connectTakeTurn. */
  state(): Record<string, any>;
  /** reset, get_tape, play_tape and tape_result. Give them to connectTakeTurn. */
  tools: Record<"reset" | "get_tape" | "play_tape" | "tape_result", Tool>;
}

/** Records a game with fixed steps, and plays a run again. It begins the first run itself, with seed 1. */
export function recordTape(options: TapeOptions): Tape;

/**
 * Offers a package for taketurn-host: connectTakeTurn({ ..., resources: gamePackage("./taketurn-package.zip") }).
 * from: its address beside your game, or its bytes. An address is loaded only when the host asks for it.
 */
export function gamePackage(from: string | URL | Uint8Array): Resource[];
