import { defineConfig } from "vitest/config";
import { svelte } from "@sveltejs/vite-plugin-svelte";

// The svelte plugin lets tests import and server-render .svelte components (via
// svelte/server) so accessibility/markup can be asserted. emitCss:false keeps the
// node test env from resolving a virtual .css module. The production build reads
// vite.config.js, not this file, so this is test-only.
export default defineConfig({
  plugins: [svelte({ emitCss: false })],
  test: {
    environment: "node",
    include: ["src/**/*.test.js"],
    exclude: ["src/**/*.browser.test.js"],
  },
});
