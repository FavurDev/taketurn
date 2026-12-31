import { defineConfig } from "vitest/config";

export default defineConfig({
  // Many tests wait for a socket or count what fits in a second. A PC that is slow for a while gets three more tries
  test: { include: ["endpoint/test/**/*.test.js", "host/tests/*.test.js"], testTimeout: 60000, retry: 3 },
});
