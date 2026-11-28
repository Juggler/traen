import { mount } from "svelte";
import "./app.css";
import App from "./App.svelte";
import { preloadRecovery } from "./lib/preloadRecovery.js";
import { tabStorage } from "./lib/schemaReload.js";

// Recover an older open tab when a deploy replaces a hashed lazy chunk. Vite
// exposes this exact failure; reload at most once per deploy (preloadRecovery.js).
const recovery = preloadRecovery({
  storage: tabStorage(), reload: () => window.location.reload(), online: () => navigator.onLine,
});
window.addEventListener("vite:preloadError", (event) => recovery.failed(event));

export default mount(App, { target: document.getElementById("app") });
