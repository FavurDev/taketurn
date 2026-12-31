// A small game as a strict platform runs it: in a worker, with no page, no timers and no network. A test steers it through `test`.
// The platform calls step(boxes) some 60 times a second. Each box has its text, and if it has the focus.
import { connectTakeTurn } from "/taketurn-platform.js";

const test = globalThis.test = { runs: 0, planted: [], wait: 0, pad: "", keep: false, seen: [] };
const link = connectTakeTurn({
  name: "Plots", version: "1", on: true,
  state: () => ({ runs: test.runs, planted: [...test.planted], ...(test.pad && { pad: test.pad }) }),
  actions: {
    plant: { args: { plot: "integer" }, run: async ({ plot }) => {
      test.runs++;
      test.planted.push(plot);
      if (test.wait) await new Promise((go) => { test.go = go; });
      return { sent: plot };
    } },
    write: { args: { text: "string" }, run: ({ text }) => ({ length: text.length, end: text.slice(-3) }) },
  },
  resources: PACKAGE.map(([uri, text]) => ({ uri, name: uri, read: () => text })),
});

export function step({ ours, other }) {
  if (other.text) test.seen.push(other.text);
  return link.look(ours.text, ours.focused) && !test.keep;
}
