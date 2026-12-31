// The input display alone, on a clear ground or in its own window. Fed by the host's own actions and nothing else.
import { feed, given } from "/window/feed.js";
import { Display } from "/window/display.js";

const at = document.getElementById("display"), large = given.film === "keys";
document.title = `TakeTurn ${large ? "keys" : "input"}`;
const scale = +(given.scale ?? 2) * (large ? 1.25 : 1);
if (large) at.classList.remove("plate");
document.body.classList.toggle("plated", !large);
if (given.film) document.documentElement.style.background = "var(--ink)";
// The keys view is a band 1080 wide: the display is 65 px in, and 3 px down
document.documentElement.style.zoom = scale;
if (large) at.style.margin = "2.4px 0 0 52px";

let display = new Display(at), due = 0, caps = "";
const draw = () => { due = 0; if (display.draw(performance.now())) paint(); };
const paint = () => { due ||= requestAnimationFrame(draw); };
feed((message) => {
  if (message.type === "status" && message.caps && JSON.stringify(message.caps) !== caps) {
    caps = JSON.stringify(message.caps);
    window.display = display = new Display(at, message.caps);
  } else if (message.type === "input") {
    at.classList.toggle("person", message.by === "person");
    display.press(message.key ?? message.control, message.down, performance.now());
  } else if (message.type === "attempt" && message.state !== "running") display.clear(performance.now());
  paint();
}, () => { display.clear(performance.now()); paint(); });
paint();
window.display = display;
