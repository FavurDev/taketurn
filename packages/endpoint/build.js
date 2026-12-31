// Makes taketurn-endpoint.js, the small file a game ships, from src/taketurn-endpoint.js, the one to read and change.
// And two for a game that cannot open a socket, with the same calls: taketurn-field.js for one in a page, which makes the text field
// itself, and taketurn-platform.js for one with no page, where the platform makes it.
import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { transformWithEsbuild } from "vite";

const HEADER = "// TakeTurn endpoint 1.0.0. Off without ?taketurn=1. https://taketurn.favur.dev/docs/game\n";
const FIELD = "// TakeTurn endpoint 1.0.0 for a game in a sandbox with no network. Off without ?taketurn=1 or on: true. protocol/field-link.md\n";
const PLATFORM = "// TakeTurn endpoint 1.0.0 for a game with no page and no network. Off without on: true. protocol/field-link.md\n";
const here = (file) => fileURLToPath(new URL(file, import.meta.url));

const read = (file) => readFileSync(here(file), "utf8").replaceAll("\r\n", "\n");
const small = async (source, file) => (await transformWithEsbuild(source, file, {
  minify: true, target: "es2022", format: "esm", sourcemap: false, legalComments: "none" })).code;

export const build = async () => HEADER + (await small(read("src/taketurn-endpoint.js"), "taketurn-endpoint.js"));

/** One text for another. A source that changed in a way this does not know must not build in silence. */
function change(source, from, to) {
  if (source.split(from).length !== 2) throw new Error(`Not once in src/taketurn-endpoint.js: ${from}`);
  return source.replace(from, () => to);
}

/** A source in two parts, at a line that is in it once. */
function parts(file, line) {
  const both = read(file).split(line);
  if (both.length !== 2) throw new Error(`${file} needs one line "${line.trim()}"`);
  return both;
}

const calls = () => parts("src/taketurn-endpoint.js", "  // The connection\n")[0];
const link = () => parts("src/taketurn-field.js", "  // The field that the game makes in its own page\n");

export async function buildField() {
  let source = change(calls(), "export function connectTakeTurn({", "export function connectTakeTurn({ on, field, say,");
  source = change(source, 'if (address.get("taketurn") !== "1")', 'if (!(on ?? address.get("taketurn") === "1"))');
  return FIELD + (await small(source + link().join(""), "taketurn-field.js"));
}

/** The same with no page: no address, no events, no timers, and no way to load again. */
export async function buildPlatform() {
  let source = change(calls(), "export function connectTakeTurn({", "export function connectTakeTurn({ on, say,");
  const without = (from, to = "") => { source = change(source, from, to); };
  const block = (from, to) => without(source.slice(source.indexOf(from), source.indexOf(to)));
  block("  const address = ", "  if (address.get(");
  without('address.get("taketurn") !== "1"', "!on");
  block("  // Short names, used often below", "  // The state\n");
  block("  // Browsers send the ResizeObserver", "  // The calls.");
  block("  const reload = () => {", "  const shown = ");
  without('{ reset: { about: "Restart the page", run: reload }, ...tools }', "tools");
  without("restart = reset.run;\n  reset.run = ", "restart = reset?.run;\n  if (reset) reset.run = ");
  without('    reload: { about: "Reload", run: reload },\n');
  without("new TextEncoder().encode(body)", 'body.replace(/[^\\x00-\\x7f]/g, "123")'); // never less than its bytes
  return PLATFORM + (await small(source + link()[0] + read("src/taketurn-platform.js"), "taketurn-platform.js"));
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const code = await build();
  writeFileSync(here("taketurn-endpoint.js"), code);
  console.log(`taketurn-endpoint.js: ${Buffer.byteLength(code)} bytes. The limit is 6144`);
  const field = await buildField();
  writeFileSync(here("taketurn-field.js"), field);
  console.log(`taketurn-field.js: ${Buffer.byteLength(field)} bytes`);
  const platform = await buildPlatform();
  writeFileSync(here("taketurn-platform.js"), platform);
  console.log(`taketurn-platform.js: ${Buffer.byteLength(platform)} bytes`);
}
