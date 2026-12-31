// Writes the built taketurn-endpoint.js into the two add-ons that must be one file. Run it after build.js:
//   node packages/endpoint/test/engines/web/embed.js
import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const home = new URL("../../../", import.meta.url);
const file = (path) => fileURLToPath(new URL(path, home));
export const ADDONS = ["rpgmaker/TakeTurn.js", "gdevelop/taketurn.js"];
export const text = (path) => readFileSync(file(path), "utf8").replaceAll("\r\n", "\n");

/** The add-on with today's endpoint in it: the module's code as the body of a function that returns connectTakeTurn. */
export function embed(path) {
  const code = text("taketurn-endpoint.js").replace(/^\/\/.*\n/, "").trim();
  const body = code.replace(/export\s*\{\s*(\w+) as connectTakeTurn\s*\};?$/, "return $1;");
  if (body === code) throw new Error("The built file ends in a way that embed.js does not know");
  return text(path).replace(/^( *)function endpoint\(\) \{\n.*\n\1\}$/m, (_, edge) => `${edge}function endpoint() {\n${body}\n${edge}}`);
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  for (const path of ADDONS) {
    writeFileSync(file(path), embed(path));
    console.log(`${path}: written`);
  }
}
