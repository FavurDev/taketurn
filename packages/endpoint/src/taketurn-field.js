  // The connection, for a game that has no network: a text field and the console. protocol/field-link.md has the contract.
  // build.js puts this in the place of the endpoint's own connection. For a game with no page, taketurn-platform.js takes the place
  // of the second part.

  const PREFIX = "taketurn/field/1 ", NAME = "taketurn-field", KEPT = 16;
  // With the time in it: on some platforms Math.random() starts the same each time
  const page = Date.now().toString(36) + Array.from({ length: 4 }, () => Math.random().toString(36).slice(2, 8).padEnd(6, "0")).join("");
  const print = say ?? console.log.bind(console); // now, before the game or its platform puts another one there
  const line = (more) => print(`${PREFIX}{"page":"${page}",${more}}`);
  const kept = new Map(); // each action by its number, with its answer. One that comes twice is done once
  let queue = Promise.resolve();

  /** Takes what came into the field. True when it was for us and whole. */
  connection.take = (words) => {
    let asked;
    words = String(words);
    // When the field was not empty yet, the last one is the whole one
    for (let at = words.startsWith(PREFIX) ? 0 : -1; !asked && at >= 0; at = words.indexOf(PREFIX, at + 1)) {
      try { asked = JSON.parse(words.slice(at + PREFIX.length)); } catch {}
    }
    if (!asked) return false;
    const { page: to, id, once, method, params } = asked;
    if (to !== page || !Number.isInteger(id)) return true; // for an earlier load of this page
    line(`"id":${id},"got":true`);
    connection.connected = live = true;
    let work = kept.get(id);
    if (!work) {
      const run = () => answer({ id, method, params });
      work = queue = queue.then(run, run); // in order, one at a time
      if (once) kept.set(id, work);
      if (kept.size > KEPT) kept.delete(kept.keys().next().value);
    }
    work.then((said) => line(`"id":${id},"answer":${said}`));
    return true;
  };
  connection.ready = () => line(`"event":"ready"`);

  // The field that the game makes in its own page

  const begin = () => {
    let box = field;
    if (!box) {
      box = document.createElement("textarea");
      // Not hidden: what is hidden cannot have the focus
      box.style.cssText = "position:fixed;left:0;bottom:0;width:1px;height:1px;padding:0;border:0;opacity:0;resize:none;pointer-events:none";
      box.tabIndex = -1;
      box.setAttribute("aria-label", "TakeTurn");
      box.setAttribute("autocomplete", "off");
      box.spellcheck = false;
      document.body.append(box);
    }
    box.setAttribute("data-taketurn-field", NAME);
    // What a person types while it has the focus goes nowhere. The keys themselves still reach the game
    box.addEventListener("beforeinput", (event) => String(event.data).startsWith(PREFIX) || event.preventDefault());
    box.addEventListener("input", () => {
      const words = box.value;
      box.value = "";
      connection.take(words);
    });
    const typing = "input:not([type=button], [type=submit], [type=checkbox], [type=radio], [type=range]), textarea, select, [contenteditable]";
    // Takes the focus back from the page and its buttons, and never from a place where somebody types, here or around the game
    const hold = () => {
      const now = document.activeElement;
      if (box.isConnected && document.hasFocus() && now !== box && !now?.matches(typing)) box.focus({ preventScroll: true });
    };
    if (!document.activeElement?.matches(typing)) box.focus({ preventScroll: true });
    setInterval(hold, 200);
    listen("pagehide", () => line(`"event":"bye"`));
    connection.ready();
  };
  document.body ? begin() : listen("DOMContentLoaded", begin);
  return connection;
}
