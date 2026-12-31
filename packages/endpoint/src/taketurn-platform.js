  // The field that the platform makes, for a game with no page. The game calls look() at each step. protocol/field-link.md has the contract.
  // Nothing here or above may name a thing of a browser: some platforms refuse a file for the word alone.

  let had, spoke = -Infinity;
  connection.look = (words, focused) => {
    const now = Date.now(), focus = !!focused;
    if (!live && Math.abs(now - spoke) >= 1000) { // again until somebody asks: the first one may come too early
      spoke = now;
      line(`"event":"ready","focus":${focus}`);
    } else if (focus !== had) line(`"event":"focus","on":${focus}`);
    had = focus;
    return !!words && (connection.take(words) || !String(words).startsWith(PREFIX));
  };
  return connection;
}
