// TakeTurn endpoint: the types of taketurn-endpoint.js, for TypeScript. MIT license.
/**
 * One call. Avoid argument names with token, secret, password, credential, authorization, cookie, bearer or api_key
 * in them: TakeTurn hides their values in saved runs, so a replay would send the wrong thing.
 */
export interface Tool {
  /** When it works, what it costs and what stops it. An agent learns the game from this. */
  about?: string;
  /** Each is "number", "string", "boolean", or a full JSON schema object. Required unless it has a default. */
  args?: Record<string, unknown>;
  /** A call that is safe and visible. For actions. */
  example?: Record<string, unknown>;
  /** Data, a promise, or nothing. Throw to refuse, and say what would work. A defaulted argument is always filled in. */
  run(args: any): unknown;
}

export interface AboutValue {
  about: string;
  /** Always show it in the host. */
  show?: boolean;
  /** Draw it in orange at this number or under. */
  low?: number;
  /** The name the film views print. */
  label?: string;
  /** Words in place of numbers, such as { "99": "open" }. */
  says?: Record<string, string>;
  /** false: a drop of this number is no loss, such as when the player swaps to another hero. */
  losses?: boolean;
}

export interface Resource {
  uri: string;
  name: string;
  mimeType?: string;
  read(): string | Promise<string>;
}

export interface TakeTurnOptions {
  name: string;
  /** Set it when the game has a tape: a saved run replays only on the same version. "0" if left out. */
  version?: string;
  /**
   * Plain data about the game right now. Fast, and it changes nothing. Share over and won.
   * Return a frozen object that is new after each step, and its JSON text is made once a step, not once a read.
   * The name crash is taken: the endpoint fills it in.
   */
  state(): object;
  /** What the values mean, by path, such as "player.health". Each is text or an AboutValue. */
  about?: Record<string, unknown>;
  /** What a player can do. */
  actions?: Record<string, Tool>;
  /** Everything else, such as reset. No name may start with "taketurn.". */
  tools?: Record<string, Tool>;
  /** What the host may read as text, and only when it asks: a package for it, from gamePackage() in taketurn-helpers.js. */
  resources?: Resource[];
  /** Lets go of every key that your actions hold. Called before each reset, and when the host has left. */
  letGo?(): void;
  /** true: while the host plays, the game does not hear that the window lost the focus or is covered. So it does not pause. */
  staysAwake?: boolean;
  /** Round every number of the state to this many places, such as 2. Left out, numbers stay as they are. */
  round?: number;
  /** True once the game can take a reset. Left out, it is always true. */
  ready?(): boolean | Promise<boolean>;
}

export interface TakeTurnConnection {
  /** Who presses, as the host last said. */
  acts: "driver" | "keys" | "both";
  /** When this turns false, nobody can ask for a stop. Give letGo, or set the held move to zero yourself. */
  connected: boolean;
}

/** Lets TakeTurn read this game and act in it. Without ?taketurn=1 in the address it does nothing at all. */
export function connectTakeTurn(options: TakeTurnOptions): TakeTurnConnection;
