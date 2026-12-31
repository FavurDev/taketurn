// TakeTurn endpoint: the types of taketurn-field.js, for TypeScript. MIT license.
import type { TakeTurnConnection, TakeTurnOptions } from "./taketurn-endpoint.js";

export interface FieldOptions extends TakeTurnOptions {
  /** true or false: is an agent to play? Left out, ?taketurn=1 in the game's own address decides. */
  on?: boolean;
  /**
   * The text field that the host writes into: an input of type text, or a textarea, with no maxlength. Left out, a small one is made.
   * For a platform that makes the field itself, use taketurn-platform.js.
   */
  field?: HTMLInputElement | HTMLTextAreaElement;
  /** Prints one line in the browser's console. Left out, console.log as it is now. */
  say?(line: string): void;
}

/** connectTakeTurn for a game that has no WebSocket and no fetch. The host needs "link": "field" in taketurn.json. */
export function connectTakeTurn(options: FieldOptions): TakeTurnConnection;
