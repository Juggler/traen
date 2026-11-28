import { defineConfig } from "vitest/config";
import { svelte } from "@sveltejs/vite-plugin-svelte";

// Client compilation exercises mounted lifecycle effects (bootstrap, cancellation,
// route changes). Keep the existing SSR/markup suite on its server resolution.
// Every test first gets the window jsdom lacks (vitest.browser.setup.js).
export default defineConfig({
  plugins: [svelte({ emitCss: false })],
  resolve: { conditions: ["browser"] },
  test: { environment: "jsdom", include: ["src/**/*.browser.test.js"], setupFiles: ["vitest.browser.setup.js"] },
});
