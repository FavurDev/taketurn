// What `export` lays over its pictures. The host asks for one look at a time and takes a picture of it, so nothing here has a clock.
import { Display } from "/window/display.js";

const stage = document.getElementById("stage"), step = (t) => Math.ceil(t * 60 - .01) / .06;
let display, presses, side;

window.begin = ({ shape, caps, log, corner }) => {
  side = corner;
  document.body.className = shape;
  presses = log.map(([control, down, up]) => [control, step(down), step(up)]);
  display = null;
  window.caps = caps;
};

/** Its plate is as large as its caps, in its corner, so a game of one key does not lose a corner of its picture. */
const fit = (plate, caps) => {
  const [left, top, right, foot] = [["offsetLeft", 0, Math.min], ["offsetTop", 0, Math.min], ["offsetLeft", "offsetWidth", Math.max], ["offsetTop", "offsetHeight", Math.max]]
    .map(([at, long, most]) => most(...caps.map((cap) => cap[at] + (long && cap[long]))));
  const [w, h] = [right - left, foot - top], { offsetWidth, offsetHeight } = plate;
  for (const cap of caps) Object.assign(cap.style, { left: `${cap.offsetLeft - left}px`, top: `${cap.offsetTop - top}px` });
  Object.assign(plate.style, { width: `${w}px`, height: `${h}px`, marginTop: `${12 + offsetHeight - h}px`, marginLeft: `${12 + (side === "right" ? offsetWidth - w : 0)}px` });
};

/** The keys at one step. Answers how they look, so the host draws each look once. */
window.keys = (n) => {
  if (!display) {
    stage.innerHTML = '<div id="display" class="plate"></div>';
    display = new Display(stage.firstChild, window.caps);
    for (const [control, ...one] of presses.sort((a, b) => a[1] - b[1])) (display.presses.get(control) ?? display.presses.set(control, []).get(control)).push(one);
    display.all = new Map(display.presses);
    fit(stage.firstChild, [...display.caps.values()]);
  }
  const t = n / .06 + .5;
  // What is lit now comes from the last two seconds
  for (const [control, list] of display.all) display.presses.set(control, list.filter(([down, up]) => down <= t && up > t - 2000));
  display.draw(t);
  return [...display.caps.values()].map((cap) => (+cap.style.getPropertyValue("--lit")).toFixed(2)).join();
};

window.plate = ([name, now, how, rule, fresh]) => {
  stage.innerHTML = '<div class="name"><span></span><i></i></div>' + (rule ? '<br><div class="rule"><b>NEW</b><span></span></div>' : "");
  const [one, two] = stage.firstChild.children;
  [one.textContent, two.textContent, two.className] = [name, now, how];
  // Large seeds and long times get smaller letters, so nothing is cut at the edge of its view
  const box = stage.firstChild, room = document.body.className === "wide" ? 890 : 936;
  const fit = (one) => { if (one.offsetWidth > room) one.style.fontSize = `${Math.floor(parseFloat(getComputedStyle(one).fontSize) * room / one.offsetWidth)}px`; };
  fit(box);
  if (!rule) return;
  const card = stage.lastChild, words = card.lastChild;
  card.classList.toggle("new", fresh);
  words.textContent = rule;
  // A long rule takes two lines. Both have to end above the foot of this picture
  if (card.offsetWidth > room) card.classList.add("long");
  for (let size = parseFloat(getComputedStyle(card).fontSize); card.getBoundingClientRect().bottom > 250 && size > 20; size -= 2) card.style.fontSize = `${size}px`;
};

window.card = async ({ layers, line, lines, size, panel, pad, shape }) => {
  document.body.className = shape;
  stage.innerHTML = `<div class="card"><div class="was"></div><div class="front"><div class="panel" style="width:${panel}px;padding:${pad}px"><p></p><pre style="font-size:${size}px"></pre></div><img src="/window/mark.svg" alt=""></div></div>`;
  const was = stage.querySelector(".was"), pre = stage.querySelector("pre");
  for (const [src, x, y, w, h, words] of layers) {
    const img = Object.assign(new Image(), { src, className: words ? "words" : "" });
    Object.assign(img.style, { left: `${x}px`, top: `${y}px`, width: `${w}px`, height: `${h}px` });
    was.append(img);
  }
  stage.querySelector("p").textContent = line;
  lines.forEach((text, i) => {
    const [prompt, first] = ["u", "b"].map((one) => document.createElement(one));
    prompt.textContent = i ? "  " : "> ";
    const name = i ? "" : "taketurn-host";
    first.textContent = name;
    pre.append(...(i ? ["\n"] : []), prompt, first, text.slice(name.length));
  });
  await Promise.all([...stage.querySelectorAll("img")].map((one) => one.decode()));
};

/** k: 0 to 1. The words come with the last frame of it. */
window.rise = (k) => {
  const at = 1 - (1 - k) ** 3, was = stage.querySelector(".was"), front = stage.querySelector(".front");
  was.style.transform = `scale(${1 - .06 * at})`;
  was.style.opacity = 1 - .6 * at;
  for (const one of was.querySelectorAll(".words")) one.style.opacity = 1 - at; // one thing to read
  front.style.transform = `translateY(${(1 - at) * 160}px)`;
  front.style.opacity = at;
  for (const one of front.querySelectorAll("p, pre, img")) one.style.visibility = k < 1 ? "hidden" : "";
};

await Promise.all(["700 45px Archivo", '700 45px "JetBrains Mono"'].map((one) => document.fonts.load(one)));
window.ready = true;
