import type { TakeTurnConnection, TakeTurnOptions } from "./taketurn-endpoint.js";

export interface PlatformOptions extends Omit<TakeTurnOptions, "staysAwake"> {
  /** Is an agent to play? The game cannot see its own address here, so ask the platform for ?taketurn=1. Without true nothing happens. */
  on: boolean;
  /** Prints one line in the browser's console. Left out, console.log as it is now. */
  say?(line: string): void;
}

export interface PlatformConnection extends TakeTurnConnection {
  /**
   * Call it at each step with all of the field's text, and with whether this very field has the focus. It tells the host that the game is
   * ready and where the focus is, and takes the request. True: empty the field now. It is not there when no agent plays.
   */
  look?(text: string, focused: boolean): boolean;
}

/**
 * connectTakeTurn for a game with no page: its platform runs the code in a worker and makes the text field. It uses nothing of a
 * browser. The host needs "link": "field" in taketurn.json. There is a reset only when the game gives one in tools.
 */
export function connectTakeTurn(options: PlatformOptions): PlatformConnection;
