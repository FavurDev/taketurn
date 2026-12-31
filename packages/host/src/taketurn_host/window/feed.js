// The line from the host to its own pages, and what every page was given in its address.

const search = new URLSearchParams(location.search);
export const given = Object.fromEntries([...search].filter(([name]) => name !== "token"));
if (search.get("token")) {
  sessionStorage.setItem("token", search.get("token"));
  if (location.pathname === "/") {  // out of the address bar. A recorder's page is never seen, and may reload
    search.delete("token");
    history.replaceState(null, "", `${location.pathname}${search.size ? `?${search}` : ""}`);
  }
}
const token = sessionStorage.getItem("token") ?? "";

/** Hand over each message. It connects again by itself. */
export function feed(take, lost = () => {}) {
  const socket = new WebSocket(`ws://${location.host}/live?token=${encodeURIComponent(token)}`);
  socket.onmessage = ({ data }) => take(JSON.parse(data));
  socket.onclose = () => { lost(); setTimeout(feed, 1000, take, lost); };
}

/** A command, as the terminal sends it. */
export async function ask(command, args = {}) {
  try {
    const answer = await fetch(`/api/${command}`, {
      method: "POST", headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body: JSON.stringify({ project: ".", args }),
    });
    return answer.ok ? await answer.json() : { ok: false, error: "The host did not know this window. Open the game again." };
  } catch {
    return { ok: false, error: "The host is not running." };
  }
}

// ?fonts=web is for our own films only, until the font file ships with the package
if (given.fonts === "web") {
  const link = Object.assign(document.createElement("link"), { rel: "stylesheet",
    href: "https://fonts.googleapis.com/css2?family=Archivo:wdth,wght@62..125,400..800&display=block" });
  document.head.append(link);
}

// ?bits=1 paints the PC's own clock, in 60ths of a second, as 16 blocks along the bottom edge. The recorder lines two
// windows up by it, and cuts it off.
if (given.bits) {
  const band = Object.assign(document.createElement("canvas"), { width: 16, height: 1 });
  band.style.cssText = `position:fixed;z-index:9;left:0;bottom:0;width:100%;height:${given.bits}px;image-rendering:pixelated;zoom:1`;
  document.documentElement.append(band);
  const q = band.getContext("2d");
  (function next() {
    const at = Math.round((performance.timeOrigin + performance.now()) * 0.06);
    for (let i = 0; i < 16; i++) { q.fillStyle = Math.floor(at / 2 ** i) % 2 ? "#fff" : "#000"; q.fillRect(i, 0, 1, 1); }
    requestAnimationFrame(next);
  })();
}
