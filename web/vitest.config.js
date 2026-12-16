import { defineConfig } from "vitest/config";
import { svelte } from "@sveltejs/vite-plugin-svelte";

// One suite, compiled for the browser as the app is (it never renders on a server) and run in jsdom, so a
// test mounts a component and its lifecycle runs: bootstrap, cancellation, route changes. Every test first
// gets the window jsdom lacks (vitest.setup.js). emitCss:false keeps each component's CSS in its own module
// rather than a virtual .css file. The production build reads vite.config.js, not this file.
export default defineConfig({
  plugins: [svelte({ emitCss: false })],
  resolve: { conditions: ["browser"] },
  test: { environment: "jsdom", include: ["src/**/*.test.js"], setupFiles: ["vitest.setup.js"] },
});
