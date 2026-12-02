// The UI review's measurements (wiki/ui-ux.md, "Reviewing a screen"): the facts about a rendered
// screen that a reviewer's eye argues about, counted from the DOM. Evaluate it in the page as an
// expression; it resolves to one JSON-able object. `render.py` runs it on every picture it draws, so
// the current screen and each sketch are measured the same way.
//
// - `type_styles`: every distinct text style (size, weight, width, colour) in use, most used first,
//   with an example. Many styles of near sizes is the commonest cause of a muddled hierarchy.
// - `off_scale_spacing`: padding, margin and gap values not on the token scale (tokens.css).
// - `left_edges`: the distinct x positions text starts at; fewer means a cleaner grid.
// - `truncated`: text cut off by an ellipsis or a line clamp, with its full text.
// - `small_targets`: controls under 44 x 44 CSS px (ui-ux.md, "Accessibility").
// - `low_contrast`: text under its WCAG minimum on the background it is drawn on (photos ignored).
// - `repeated_text`: a sentence or label of 12 or more characters shown more than once.
// - `card_gaps`: the vertical gaps between consecutive cards, top to bottom.
() => {
  const SCALE = new Set([0, 1, 2, 4, 8, 12, 16, 24, 32, 48]);
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return r.width > 1 && r.height > 1 && s.visibility !== "hidden" && s.display !== "none" && Number(s.opacity) > 0;
  };
  const flat = (t) => (t || "").replace(/\s+/g, " ").trim();
  const name = (el) => flat(el.innerText || el.textContent).slice(0, 70) || el.getAttribute("aria-label")
    || el.tagName.toLowerCase();
  const all = [...document.body.querySelectorAll("*")].filter(visible);
  const leaves = all.filter((el) => [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()));

  const typeStyles = new Map();
  for (const el of leaves) {
    const s = getComputedStyle(el);
    const key = `${s.fontSize} ${s.fontWeight} ${s.fontStretch} ${s.color}`;
    const row = typeStyles.get(key) || { style: key, count: 0, example: name(el).slice(0, 40) };
    row.count += 1;
    typeStyles.set(key, row);
  }

  const offScale = new Map();
  for (const el of all) {
    const s = getComputedStyle(el);
    for (const prop of ["paddingTop", "paddingBottom", "paddingLeft", "paddingRight", "marginTop", "marginBottom",
      "rowGap", "columnGap"]) {
      const v = parseFloat(s[prop]);
      if (Number.isFinite(v) && v > 0 && !SCALE.has(Math.round(v))) {
        const k = `${Math.round(v * 10) / 10}px`;
        offScale.set(k, (offScale.get(k) || 0) + 1);
      }
    }
  }

  const edges = new Map();
  for (const el of leaves) {
    const x = Math.round(el.getBoundingClientRect().left);
    edges.set(x, (edges.get(x) || 0) + 1);
  }

  const truncated = all.filter((el) => {
    const s = getComputedStyle(el);
    const clamped = s.webkitLineClamp && s.webkitLineClamp !== "none" && el.scrollHeight > el.clientHeight + 1;
    return (s.textOverflow === "ellipsis" && el.scrollWidth > el.clientWidth + 1) || clamped;
  }).map((el) => flat(el.textContent));

  const controls = [...document.querySelectorAll(
    "a[href], button, input, textarea, select, [role=button], [role=tab], [role=link], [tabindex]:not([tabindex='-1'])",
  )].filter(visible);
  const smallTargets = controls.map((el) => ({ el, r: el.getBoundingClientRect() }))
    .filter(({ r }) => r.width < 44 || r.height < 44)
    .map(({ el, r }) => ({ control: name(el), width: Math.round(r.width), height: Math.round(r.height) }));

  const rgba = (c) => {
    const m = c.match(/rgba?\(([^)]+)\)/);
    if (!m) return null;
    const p = m[1].split(/[ ,/]+/).filter(Boolean).map(Number);
    return [p[0], p[1], p[2], p.length > 3 ? p[3] : 1];
  };
  const over = (top, under) => top.slice(0, 3).map((v, i) => v * top[3] + under[i] * (1 - top[3]));
  const lum = (c) => {
    const [r, g, b] = c.map((v) => { const x = v / 255; return x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const behind = (el) => {
    const chain = [];
    for (let e = el; e; e = e.parentElement) chain.unshift(e);
    let colour = [255, 255, 255];
    for (const e of chain) {
      const c = rgba(getComputedStyle(e).backgroundColor);
      if (c && c[3] > 0) colour = over(c, colour);
    }
    return colour;
  };
  const lowContrast = [];
  for (const el of leaves) {
    const s = getComputedStyle(el);
    const fg = rgba(s.color);
    if (!fg) continue;
    const bg = behind(el);
    const ink = over(fg, bg);
    const [a, b] = [lum(ink), lum(bg)].sort((x, y) => y - x);
    const ratio = (a + 0.05) / (b + 0.05);
    const size = parseFloat(s.fontSize);
    const large = size >= 24 || (size >= 18.66 && Number(s.fontWeight) >= 700);
    if (ratio < (large ? 3 : 4.5)) {
      lowContrast.push({ text: name(el).slice(0, 40), ratio: Math.round(ratio * 100) / 100, size });
    }
  }

  const seen = new Map();
  for (const el of leaves) {
    const t = flat([...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join(" "));
    if (t.length >= 12) seen.set(t, (seen.get(t) || 0) + 1);
  }
  const repeated = [...seen].filter(([, n]) => n > 1).map(([text, n]) => ({ text: text.slice(0, 80), times: n }));

  const cards = [...document.querySelectorAll(".card")].filter(visible)
    .map((el) => el.getBoundingClientRect()).sort((a, b) => a.top - b.top);
  const gaps = [];
  for (let i = 1; i < cards.length; i += 1) {
    if (cards[i].top >= cards[i - 1].bottom - 1) gaps.push(Math.round(cards[i].top - cards[i - 1].bottom));
  }

  const sorted = (m) => [...m].sort((a, b) => b[1] - a[1]);
  return {
    width: innerWidth,
    height: document.documentElement.scrollHeight,
    type_styles: [...typeStyles.values()].sort((a, b) => b.count - a.count),
    distinct_font_sizes: [...new Set(leaves.map((el) => getComputedStyle(el).fontSize))]
      .sort((a, b) => parseFloat(a) - parseFloat(b)),
    off_scale_spacing: Object.fromEntries(sorted(offScale)),
    left_edges: Object.fromEntries(sorted(edges).filter(([, n]) => n > 1)),
    truncated,
    small_targets: smallTargets,
    low_contrast: lowContrast,
    repeated_text: repeated,
    card_gaps: gaps,
  };
}
