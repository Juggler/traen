"use strict";
performance.mark("map-start");

(function () {
  const DATA = JSON.parse(document.getElementById("map-data").textContent);
  const PAGES = DATA.pages;

  // Each status is text plus a mark, never colour alone.
  const MARKS = {
    intent: { label: "Intent", values: {
      proposed: ["◇", "proposed"], planned: ["◆", "planned"], active: ["●", "active"],
      deprecated: ["▽", "deprecated"], dropped: ["✕", "dropped"] } },
    built: { label: "Built", values: {
      none: ["○", "not built"], partial: ["◐", "partly built"], done: ["●", "built"] } },
    verification: { label: "Verification", values: {
      verified: ["✓", "verified"], partly: ["◑", "partly verified"], unverified: ["✗", "unverified"],
      "no criteria": ["–", "no criteria"] } },
  };
  const RELATIONS = [["depends_on", "Depends on"], ["needed_by", "Needed by"]];

  const $ = (id) => document.getElementById(id);
  const treeEl = $("tree");
  const pageEl = $("page");
  const crumbsEl = $("crumbs");
  const searchEl = $("search");
  const statusEl = $("search-status");
  const toggleEl = $("tree-toggle");
  const narrow = window.matchMedia("(max-width: 720px)");

  function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs || {})) {
      if (value === null || value === undefined || value === false) continue;
      if (key === "class") node.className = value;
      else if (key === "text") node.textContent = value;
      else if (key === "html") node.innerHTML = value; // only markup the build rendered from escaped text
      else node.setAttribute(key, value === true ? "" : String(value));
    }
    for (const child of children) if (child !== null && child !== undefined) node.append(child);
    return node;
  }

  const find = (id) => PAGES[id] || null;
  const childrenOf = (id) => (find(id) || {}).children || [];
  const parentOf = (id) => (find(id) || {}).parent || null;
  const label = (id) => (find(id) || { title: id }).title;

  // ── the tree (W3C APG navigation tree view) ────────────────────────────────────────────────

  const items = new Map(); // id -> { a, li, group }

  function addItem(container, id, level) {
    const kids = childrenOf(id);
    const li = el("li", { role: "none" });
    const a = el("a", { role: "treeitem", href: "#" + id, tabindex: "-1", "data-id": id, "aria-level": level });
    const twisty = el("span", { class: "twisty", "aria-hidden": "true", text: kids.length ? "▸" : "" });
    a.append(twisty, el("span", { class: "tree-label", text: label(id) }));
    li.append(a);
    let group = null;
    if (kids.length) {
      group = el("ul", { role: "group", id: "group-" + id, "aria-label": label(id) });
      a.setAttribute("aria-owns", group.id);
      for (const kid of kids) addItem(group, kid, level + 1);
      li.append(group);
    }
    items.set(id, { a, li, group });
    container.append(li);
    setExpanded(id, false);
  }

  function isExpanded(id) {
    const item = items.get(id);
    return Boolean(item && item.group && item.a.getAttribute("aria-expanded") === "true");
  }

  function setExpanded(id, open) {
    const item = items.get(id);
    if (!item || !item.group) return;
    item.a.setAttribute("aria-expanded", String(open));
    item.group.hidden = !open;
  }

  function isShown(a) {
    let li = a.parentElement;
    while (li) {
      if (li.hidden) return false;
      const list = li.parentElement;
      if (list === treeEl) return true;
      if (list.hidden) return false;
      li = list.parentElement;
    }
    return false;
  }

  const shownItems = () => [...treeEl.querySelectorAll('[role="treeitem"]')].filter(isShown);

  let focusId = null;
  function setFocusable(id, move) {
    if (focusId && items.has(focusId)) items.get(focusId).a.tabIndex = -1;
    focusId = id;
    const item = items.get(id);
    if (!item) return;
    item.a.tabIndex = 0;
    if (move) item.a.focus();
  }

  let typed = "";
  let typedAt = 0;
  function typeAhead(char, from, shown) {
    const now = Date.now();
    typed = now - typedAt > 700 ? char : typed + char;
    typedAt = now;
    const prefix = typed.toLowerCase();
    const repeat = [...prefix].every((c) => c === prefix[0]);
    for (let step = 1; step <= shown.length; step += 1) {
      const a = shown[(from + step) % shown.length];
      const text = label(a.dataset.id).toLowerCase();
      if (text.startsWith(prefix) || (repeat && text.startsWith(prefix[0]))) {
        setFocusable(a.dataset.id, true);
        return;
      }
    }
  }

  treeEl.addEventListener("keydown", (event) => {
    const a = event.target.closest('[role="treeitem"]');
    if (!a || event.altKey || event.ctrlKey || event.metaKey) return;
    const id = a.dataset.id;
    const shown = shownItems();
    const at = shown.indexOf(a);
    const kids = childrenOf(id).filter((kid) => items.has(kid) && !items.get(kid).li.hidden);
    switch (event.key) {
      case "ArrowDown": if (at < shown.length - 1) setFocusable(shown[at + 1].dataset.id, true); break;
      case "ArrowUp": if (at > 0) setFocusable(shown[at - 1].dataset.id, true); break;
      case "ArrowRight":
        if (items.get(id).group) {
          if (!isExpanded(id)) setExpanded(id, true);
          else if (kids.length) setFocusable(kids[0], true);
        }
        break;
      case "ArrowLeft":
        if (isExpanded(id)) setExpanded(id, false);
        else if (parentOf(id) && items.has(parentOf(id))) setFocusable(parentOf(id), true);
        break;
      case "Home": setFocusable(shown[0].dataset.id, true); break;
      case "End": setFocusable(shown[shown.length - 1].dataset.id, true); break;
      case " ": a.click(); break;
      case "*": {
        const siblings = parentOf(id) ? childrenOf(parentOf(id)) : [DATA.root];
        for (const sibling of siblings) setExpanded(sibling, true);
        break;
      }
      case "Escape":
        if (narrow.matches) { setSidebar(false); toggleEl.focus(); }
        break;
      default:
        if (event.key.length === 1 && /\S/.test(event.key)) typeAhead(event.key, at, shown);
        else return;
    }
    event.preventDefault();
  });

  treeEl.addEventListener("click", (event) => {
    const a = event.target.closest('[role="treeitem"]');
    if (!a) return;
    const id = a.dataset.id;
    if (event.target.closest(".twisty") && items.get(id).group) {
      event.preventDefault();
      setExpanded(id, !isExpanded(id));
      setFocusable(id, true);
      return;
    }
    if (items.get(id).group) setExpanded(id, true);
    setFocusable(id, false);
  });

  // ── search ────────────────────────────────────────────────────────────────────────────────

  const matches = new Set(); // the pages the search names, as opposed to their shown ancestors

  function applySearch() {
    const query = searchEl.value.trim().toLowerCase();
    matches.clear();
    if (!query) {
      for (const item of items.values()) item.li.hidden = false;
      statusEl.textContent = "";
      return;
    }
    const visit = (id) => {
      const item = items.get(id);
      let below = false;
      for (const kid of childrenOf(id)) if (visit(kid)) below = true;
      const hit = id.toLowerCase().includes(query) || find(id).title.toLowerCase().includes(query);
      if (hit) matches.add(id);
      item.li.hidden = !(hit || below);
      if (below) setExpanded(id, true);
      return hit || below;
    };
    visit(DATA.root);
    statusEl.textContent = matches.size === 1 ? "1 page matches" : `${matches.size} pages match`;
    if (focusId && items.get(focusId).li.hidden) {
      const first = shownItems()[0];
      if (first) setFocusable(first.dataset.id, false);
    }
  }

  searchEl.addEventListener("input", applySearch);
  searchEl.addEventListener("keydown", (event) => {
    const first = shownItems().find((a) => matches.has(a.dataset.id));
    if (event.key === "ArrowDown") {
      const target = first || shownItems()[0];
      if (target) { event.preventDefault(); setFocusable(target.dataset.id, true); }
    } else if (event.key === "Enter" && first) {
      event.preventDefault();
      location.hash = "#" + first.dataset.id;
    }
  });

  // ── the page ──────────────────────────────────────────────────────────────────────────────

  function statusList(p) {
    const list = el("ul", { class: "status" });
    const rows = [["intent", p.intent], ["built", p.built], ["verification", p.verification]];
    for (const [group, value] of rows) {
      const [mark, text] = MARKS[group].values[value] || ["?", String(value)];
      list.append(el("li", { class: `st st-${group}-${String(value).replace(/\s+/g, "-")}` },
        el("span", { class: "vh", text: MARKS[group].label + ": " }),
        el("span", { class: "mark", "aria-hidden": "true", text: mark }), " " + text));
    }
    return list;
  }

  function tile(id) {
    const p = find(id);
    const li = el("li", { class: "tile" },
      el("h3", { class: "tile-title" }, el("a", { class: "tile-link", href: "#" + id, text: label(id) })),
      el("p", { class: "tile-summary", text: p.summary }),
      statusList(p));
    const kids = childrenOf(id);
    if (kids.length) {
      const chips = el("ul", { class: "chips", "aria-label": "Inside " + p.title });
      for (const kid of kids) chips.append(el("li", {}, el("a", { class: "chip", href: "#" + kid, text: label(kid) })));
      li.append(chips);
    }
    return li;
  }

  function pageLinks(ids) {
    const dd = el("dd");
    ids.forEach((id, i) => {
      if (i) dd.append(", ");
      dd.append(find(id) ? el("a", { href: "#" + id, text: label(id) }) : el("code", { text: id }));
    });
    return dd;
  }

  function detail(p) {
    const section = el("section", { "aria-labelledby": "detail-heading" },
      el("h2", { id: "detail-heading", text: "How it works" }));
    if (p.body_html) section.append(el("div", { class: "body", html: p.body_html }));
    if (p.questions_html.length) {
      const list = el("ul", { class: "questions" });
      for (const q of p.questions_html) list.append(el("li", { html: q }));
      section.append(el("h3", { text: "Open questions" }), list);
    }
    if (p.criteria.length || p.criteria_note_html) {
      section.append(el("h3", { text: "Works when" }));
      if (p.criteria_note_html) section.append(el("div", { class: "body", html: p.criteria_note_html }));
      const list = el("ul", { class: "criteria" });
      for (const c of p.criteria) {
        const item = el("li", { class: "criterion" },
          el("span", { class: "criterion-id", text: c.id }), el("span", { html: c.html }));
        const refs = el("ul", { class: "refs" });
        if (!c.refs.length) refs.append(el("li", { class: "st" }, el("span", { class: "mark", "aria-hidden": "true", text: "–" }), " no test or check named yet"));
        for (const r of c.refs) {
          refs.append(el("li", { class: r.resolved ? "ref-ok" : "ref-broken" },
            el("span", { class: "mark", "aria-hidden": "true", text: r.resolved ? "✓" : "✗" }),
            r.resolved ? " verified by " : " broken ref: ", el("code", { text: r.ref })));
        }
        item.append(refs);
        list.append(item);
      }
      if (p.criteria.length) section.append(list);
    }
    const relations = el("dl", { class: "relations" });
    for (const [key, name] of RELATIONS) {
      if (p[key] && p[key].length) relations.append(el("dt", { text: name }), pageLinks(p[key]));
    }
    if (relations.childElementCount) section.append(el("h3", { text: "Links" }), relations);
    section.append(el("p", { class: "source" }, "Source: ", el("code", { text: p.file })));
    return section;
  }

  function renderCrumbs(id) {
    crumbsEl.replaceChildren();
    const chain = [];
    for (let at = id; at; at = parentOf(at)) chain.unshift(at);
    chain.forEach((at, i) => {
      const last = i === chain.length - 1;
      crumbsEl.append(el("li", {}, last
        ? el("span", { "aria-current": "page", text: label(at) })
        : el("a", { href: "#" + at, text: label(at) })));
    });
  }

  function markCurrent(id) {
    for (const item of items.values()) item.a.removeAttribute("aria-current");
    if (!items.has(id)) return;
    for (let at = parentOf(id); at; at = parentOf(at)) setExpanded(at, true);
    items.get(id).a.setAttribute("aria-current", "page");
    setFocusable(id, false);
  }

  function render(id) {
    const p = find(id);
    pageEl.replaceChildren();
    if (!p) {
      renderCrumbs(DATA.root);
      pageEl.append(
        el("h1", { id: "page-title", tabindex: "-1", text: "No such page" }),
        el("p", {}, "No page has the ID ", el("code", { text: id }), ". ",
          el("a", { href: "#" + DATA.root, text: "Go to " + label(DATA.root) })));
      document.title = "No such page · traen product map";
      if (!focusId) setFocusable(DATA.root, false); // the tree stays reachable by Tab
      return;
    }
    renderCrumbs(id);
    pageEl.append(
      el("p", { class: "kind", text: `Page · ${p.id}` }),
      el("h1", { id: "page-title", tabindex: "-1", text: p.title }),
      el("p", { class: "summary", text: p.summary }),
      statusList(p));
    const kids = childrenOf(id);
    if (kids.length) {
      const list = el("ul", { class: "tiles" });
      for (const kid of kids) list.append(tile(kid));
      pageEl.append(el("section", { "aria-labelledby": "children-heading" },
        el("h2", { id: "children-heading", text: "Inside " + p.title }), list));
    }
    pageEl.append(detail(p));
    document.title = `${p.title} · traen product map`;
    markCurrent(id);
  }

  // ── navigation: the hash is the page, so links, reload and back/forward all work ───────────

  function currentId() {
    let hash = location.hash.slice(1);
    try { hash = decodeURIComponent(hash); } catch (error) { /* keep it raw */ }
    return hash || DATA.root;
  }

  function setSidebar(open) {
    toggleEl.setAttribute("aria-expanded", String(open));
    document.body.classList.toggle("sidebar-open", open);
    if (open && focusId && items.has(focusId)) items.get(focusId).a.focus();
  }

  toggleEl.addEventListener("click", () => setSidebar(toggleEl.getAttribute("aria-expanded") !== "true"));

  window.addEventListener("hashchange", () => {
    render(currentId());
    if (narrow.matches) setSidebar(false);
    const heading = $("page-title");
    if (heading) heading.focus();
    window.scrollTo(0, 0);
  });

  addItem(treeEl, DATA.root, 1);
  setExpanded(DATA.root, true);
  render(currentId());
  performance.measure("map-first-render", "map-start");
})();
