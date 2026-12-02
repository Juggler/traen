// The UI review's snapshot (wiki/ui-ux.md, "Reviewing a screen"): the screen as one standalone HTML
// file, to render, measure and sketch on. Evaluate it in the page as an expression (Playwright's
// page.evaluate, or a browser tool's JavaScript runner on production): it resolves to the page's
// markup without its scripts, its lazy images made eager and its form values written into the
// markup, so the file draws the same screen with no app behind it. The stylesheets stay links to
// /assets and /fonts: `render.py` serves the built web/dist beside the file, and the build's
// hashed names are the deployed ones when the build is of the deployed commit.
//
// With `{pad: 60000}` a comment of that many characters ends the file: a browser tool that saves a
// long result to a file rather than printing it then saves this one, and `render.py decode` writes
// the HTML out of that file. A production snapshot holds the athlete's own text: it stays outside
// the repository, and only Claude reviewers see it.
async (opts) => {
  const { pad = 0 } = opts || {};
  const root = document.documentElement.cloneNode(true);
  // Form state lives on the live elements, not in the markup: copy it across.
  const live = document.querySelectorAll("input, textarea, select");
  const copies = root.querySelectorAll("input, textarea, select");
  live.forEach((el, i) => {
    const copy = copies[i];
    if (!copy) return;
    if (el.tagName === "TEXTAREA") copy.textContent = el.value;
    // A select's choice is the live element's too: without it the copy draws its first option (the
    // production read-back of 2026-12-02 drew "No shoe" beside the run's chosen shoe).
    else if (el.tagName === "SELECT") {
      [...copy.options].forEach((o, j) => o.toggleAttribute("selected", el.options[j]?.selected === true));
    }
    else if (el.type === "checkbox" || el.type === "radio") { if (el.checked) copy.setAttribute("checked", ""); }
    else if (el.tagName === "INPUT") copy.setAttribute("value", el.value);
  });
  root.querySelectorAll("script, link[rel=modulepreload], link[rel=preload], link[rel=manifest]")
    .forEach((el) => el.remove());
  root.querySelectorAll("img").forEach((img) => { img.removeAttribute("loading"); img.removeAttribute("srcset"); });
  const html = `<!doctype html>\n<!-- ui-review snapshot of ${location.hash || "/"} at ${innerWidth}x${innerHeight} -->\n`
    + root.outerHTML;
  return pad ? `${html}\n<!-- ui-review pad ${"-".repeat(pad)} -->\n` : html;
}
