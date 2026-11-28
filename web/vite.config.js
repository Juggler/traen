import { defineConfig } from 'vite'
import { svelte } from '@sveltejs/vite-plugin-svelte'

// https://vite.dev/config/
export default defineConfig({
  plugins: [svelte()],
  server: {
    // Live-reload dev loop: `traen serve` on :8000 answers the API/auth surface
    // while Vite serves the SPA — without this every /api fetch hit the Vite
    // server and missed. Override with VITE_API_TARGET if the app runs elsewhere.
    proxy: Object.fromEntries(
      ['/api', '/me', '/login', '/logout', '/auth'].map((p) => [
        p,
        { target: process.env.VITE_API_TARGET ?? 'http://127.0.0.1:8000', changeOrigin: false },
      ]),
    ),
  },
})
