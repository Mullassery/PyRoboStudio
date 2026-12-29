import { defineConfig } from "@playwright/test";

// Set these to run next to a Studio that is already open: the tests stop and restart the sidecar
const sidecarPort = process.env.SIDECAR_PORT ?? "8787";
const wsPort = process.env.SIDECAR_WS_PORT ?? "9887";
const webPort = process.env.WEB_PORT ?? "5173";

export default defineConfig({
  testDir: "tests/e2e",
  // workers:1 — sidecar-kill.spec.ts kills the real sidecar process; it must
  // not race the other specs' HTTP calls (files run alphabetically, kill test
  // first, respawn before smoke runs)
  workers: 1,
  use: {
    baseURL: `http://localhost:${webPort}`,
    trace: "off",
  },
  retries: 1,
  timeout: 30_000,
  webServer: [
    {
      command: `uv run pyrobostudio-sidecar --port ${sidecarPort} --ws-port ${wsPort}`,
      url: `http://127.0.0.1:${sidecarPort}/capabilities`,
      reuseExistingServer: true,
      timeout: 60_000,
      cwd: "sidecar",
    },
    {
      command: `npx vite --port ${webPort} --strictPort`,
      url: `http://localhost:${webPort}`,
      reuseExistingServer: true,
      timeout: 60_000,
    },
  ],
});
