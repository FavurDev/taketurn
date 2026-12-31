// How the window says a time and a thing.

export const clock = (s) => {
  const tenths = Math.floor((s ?? 0) * 10 + 1e-6);
  return `${String(Math.floor(tenths / 600)).padStart(2, "0")}:${String(Math.floor(tenths / 10) % 60).padStart(2, "0")}.${tenths % 10}`;
};
export const a = (what) => (what ? `${/^[aeiou]/i.test(what) ? "an" : "a"} ${what}` : "the game");
export const short = (path) => path.split(".").at(-1);
