/* review-map report UI. Renders the embedded JSON; text is only ever inserted as text nodes. */
(function () {
  "use strict";

  const data = JSON.parse(document.getElementById("review-data").textContent);
  const ROW = 22;
  const GUTTER = 180;
  const SVG_NS = "http://www.w3.org/2000/svg";
  const THRESHOLD = data.meta.crapThreshold;
  const KIND_ICON = { language: "L", module: "M", file: "F", function: "\u0192" };
  const KIND_NAME = { language: "Language", module: "Module", file: "File", function: "Function" };
  const KIND_ORDER = { language: 0, module: 1, file: 2, function: 3 };
  const EDGE_RANK = { unchanged: 1, removed: 2, changed: 3, added: 4, pre: 5, involved: 6, introduced: 7 };
  const STATE_ORDER = { introduced: 0, worsened: 1, "pre-existing": 2, resolved: 3 };
  const LIST_LIMIT = 300;

  // ---------- helpers ----------
  function el(tag, attrs, ...kids) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs || {})) {
      if (value === undefined || value === null || value === false) continue;
      if (key === "class") node.className = value;
      else if (key === "text") node.textContent = String(value);
      else if (key === "dataset") Object.assign(node.dataset, value);
      else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, String(value));
    }
    for (const kid of kids.flat(Infinity)) {
      if (kid === undefined || kid === null || kid === false) continue;
      node.append(kid instanceof Node ? kid : String(kid));
    }
    return node;
  }

  function svg(tag, attrs) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [key, value] of Object.entries(attrs || {})) node.setAttribute(key, String(value));
    return node;
  }

  const has = (v) => v !== undefined && v !== null;
  const pct = (v) => (has(v) ? (Math.round(v * 1000) / 10) + "%" : "n/a");
  const fixed = (v) => (has(v) ? String(Math.round(v * 10) / 10) : "n/a");
  const shortSha = (sha) => (sha || "").slice(0, 10);
  const plural = (n, one, many) => n + " " + (n === 1 ? one : many);
  const isProblem = (p) => p.severity === "problem";

  // ---------- index ----------
  const nodes = new Map();
  const children = new Map();
  for (const n of data.nodes) { nodes.set(n.id, n); children.set(n.id, []); }
  for (const n of data.nodes) if (n.parent && children.has(n.parent)) children.get(n.parent).push(n.id);
  const startLine = (n) => { const side = n.after || n.before; return side && side.start ? side.start : 0; };
  for (const list of children.values()) {
    list.sort((a, b) => {
      const x = nodes.get(a), y = nodes.get(b);
      return (KIND_ORDER[x.kind] - KIND_ORDER[y.kind])
        || (x.kind === "function" ? startLine(x) - startLine(y) : 0)
        || (x.label < y.label ? -1 : x.label > y.label ? 1 : 0);
    });
  }
  const roots = data.nodes.filter((n) => !n.parent).map((n) => n.id).sort();
  const outgoing = new Map();
  const incoming = new Map();
  const push = (map, key, value) => { if (!map.has(key)) map.set(key, []); map.get(key).push(value); };
  for (const e of data.edges) { push(outgoing, e.s, e); push(incoming, e.t, e); }

  function ancestorsOrSelf(id) {
    const out = [];
    for (let cur = id; cur && nodes.has(cur); cur = nodes.get(cur).parent) out.push(cur);
    return out;
  }

  const subtree = new Map(); // id -> {changed, problem, pre} for the node and its descendants
  (function summarize() {
    const visit = (id) => {
      const n = nodes.get(id);
      const info = {
        changed: n.status !== "unchanged",
        problem: n.problems.some(isProblem),
        pre: n.problems.some((p) => p.severity === "pre-existing"),
      };
      for (const kid of children.get(id)) {
        const k = visit(kid);
        info.changed = info.changed || k.changed;
        info.problem = info.problem || k.problem;
        info.pre = info.pre || k.pre;
      }
      subtree.set(id, info);
      return info;
    };
    roots.forEach(visit);
  })();

  // ---------- view state ----------
  const state = { expanded: new Set(), openGroups: new Set(), selected: null, edge: null, showAll: false, showPre: false,
    mapUnchanged: true, query: "" };
  let pinned = new Set(); // endpoints of highlighted dependencies and their ancestors stay visible
  let selectedPath = new Set();

  const isImportantEdge = (e) => e.status !== "unchanged" || e.violation === "introduced"
    || e.violation === "involved" || (state.showPre && e.violation === "pre-existing");
  const isShownEdge = (e) => state.showAll || isImportantEdge(e);
  const ownProblems = (n) => n.problems.filter((p) => isProblem(p) || state.showPre);

  function computePins() {
    pinned = new Set();
    for (const e of data.edges) {
      if (!isImportantEdge(e)) continue;
      for (const id of [e.s, e.t]) for (const a of ancestorsOrSelf(id)) pinned.add(a);
    }
  }

  function interesting(id) {
    const info = subtree.get(id);
    return info.changed || info.problem || (state.showPre && info.pre) || pinned.has(id) || selectedPath.has(id);
  }

  function defaultExpanded() {
    const open = new Set();
    for (const n of data.nodes) {
      const kids = children.get(n.id);
      if (!kids.length) continue;
      if (n.kind === "file") {
        if (n.status !== "removed" && kids.some(interesting)) open.add(n.id);
      } else if (interesting(n.id)) {
        open.add(n.id);
      }
    }
    return open;
  }

  // ---------- tree rows ----------
  let rows = [];
  let rowIndex = new Map();
  let groupIndex = new Map(); // node hidden in an "unchanged" group -> row index of the group
  let rowElements = [];
  let matchSelf = null;

  function searchMatches(query) {
    const q = query.toLowerCase();
    const keep = new Set();
    matchSelf = new Set();
    for (const n of data.nodes) {
      const hay = (n.kind === "function" ? n.label : [n.label, n.path || "", n.name || ""].join(" ")).toLowerCase();
      if (!hay.includes(q)) continue;
      matchSelf.add(n.id);
      for (const a of ancestorsOrSelf(n.id)) { if (keep.has(a)) break; keep.add(a); }
    }
    return keep;
  }

  function buildRows() {
    rows = []; rowIndex = new Map(); groupIndex = new Map(); matchSelf = null;
    const matches = state.query ? searchMatches(state.query) : null;
    const visit = (id, depth) => {
      const kids = children.get(id);
      const row = { type: "node", id, depth, open: false };
      rowIndex.set(id, rows.length);
      rows.push(row);
      if (!kids.length) return;
      if (matches) {
        const shown = kids.filter((k) => matches.has(k));
        row.open = shown.length > 0;
        for (const kid of shown) visit(kid, depth + 1);
        return;
      }
      if (!state.expanded.has(id)) return;
      row.open = true;
      const showAll = state.openGroups.has(id);
      const hidden = [];
      for (const kid of kids) {
        if (showAll || interesting(kid)) visit(kid, depth + 1); else hidden.push(kid);
      }
      if (hidden.length) {
        const index = rows.length;
        rows.push({ type: "group", id: "g:" + id, parent: id, depth: depth + 1, count: hidden.length });
        for (const kid of hidden) groupIndex.set(kid, index);
      }
    };
    for (const root of roots) if (!matches || matches.has(root)) visit(root, 0);
  }

  function functionCounts(fileId) {
    const counts = { added: 0, modified: 0, removed: 0 };
    for (const kid of children.get(fileId)) { const s = nodes.get(kid).status; if (s in counts) counts[s] += 1; }
    const parts = [];
    if (counts.added) parts.push("+" + counts.added);
    if (counts.modified) parts.push("~" + counts.modified);
    if (counts.removed) parts.push("\u2212" + counts.removed);
    return parts.length ? parts.join(" ") + " fn" : "";
  }

  function badges(n, open, problems) {
    const out = [];
    if (n.kind === "function") {
      const a = n.after, b = n.before, side = a || b;
      if (has(side.complexity)) {
        const changed = a && b && has(a.complexity) && has(b.complexity) && a.complexity !== b.complexity;
        out.push(el("span", { class: "badge", text: changed ? "cc " + b.complexity + "\u2192" + a.complexity : "cc " + side.complexity }));
      }
      if (a && has(a.crap)) {
        const flagged = problems.some((p) => p.kind === "crap");
        const cls = "badge" + (flagged ? " bad" : "") + (flagged && n.status === "unchanged" ? " dim" : "");
        out.push(el("span", { class: cls, text: "CRAP " + fixed(a.crap) }));
      }
      if (n.worse) out.push(el("span", { class: "badge worse", text: "\u25B2 worse" }));
    } else if (n.kind === "file") {
      if (n.oldPath) out.push(el("span", { class: "sub", text: "\u2190 " + n.oldPath }));
      const side = n.after || n.before;
      if (side && side.error) out.push(el("span", { class: "badge bad", text: "parse error" }));
      const counts = functionCounts(n.id);
      if (counts) out.push(el("span", { class: "sub", text: counts }));
      const seen = new Set();
      for (const p of problems) {
        const key = p.kind + p.severity;
        if (seen.has(key)) continue;
        seen.add(key);
        const what = p.kind === "cycle" ? "cycle" : "layer violation";
        out.push(el("span", { class: "badge bad" + (isProblem(p) ? "" : " dim"), text: (isProblem(p) ? "new " : "pre-existing ") + what }));
      }
    } else if (n.kind === "module" && n.name && n.name !== n.label) {
      out.push(el("span", { class: "sub", text: n.name }));
    }
    const kids = children.get(n.id);
    if (!open && kids.length) {
      if (kids.some((k) => subtree.get(k).problem)) out.push(el("span", { class: "dot", text: "\u25CF", title: "contains problems" }));
      else if (state.showPre && kids.some((k) => subtree.get(k).pre)) out.push(el("span", { class: "dot dim", text: "\u25CF", title: "contains pre-existing problems" }));
    }
    return out;
  }

  function nodeRow(row) {
    const n = nodes.get(row.id);
    const hasKids = children.get(n.id).length > 0;
    const problems = ownProblems(n);
    const classes = ["row", "st-" + n.status];
    if (problems.some(isProblem)) classes.push("problem");
    else if (problems.length) classes.push("pre-problem");
    if (state.selected === n.id) classes.push("selected");
    if (matchSelf && matchSelf.has(n.id)) classes.push("match");
    const div = el("div", {
      class: classes.join(" "), role: "treeitem", "aria-level": row.depth + 1,
      "aria-expanded": hasKids ? String(row.open) : null, "aria-selected": String(state.selected === n.id),
      dataset: { id: n.id },
    },
    el("span", { class: "twisty", text: hasKids ? (row.open ? "\u25BE" : "\u25B8") : "" }),
    el("span", { class: "kind", text: KIND_ICON[n.kind] }),
    el("span", { class: "label", text: n.label }),
    badges(n, row.open, problems));
    div.style.paddingLeft = (4 + row.depth * 16) + "px";
    return div;
  }

  function groupRow(row) {
    const div = el("div", { class: "row group", role: "treeitem", "aria-level": row.depth + 1, dataset: { group: row.parent } },
      el("span", { class: "twisty", text: "\u2026" }),
      el("span", { class: "label", text: plural(row.count, "unchanged item", "unchanged items") + " (click to show)" }));
    div.style.paddingLeft = (4 + row.depth * 16) + "px";
    return div;
  }

  const tree = document.getElementById("tree");
  const arcs = document.getElementById("arcs");

  function renderTree() {
    buildRows();
    rowElements = rows.map((row) => (row.type === "group" ? groupRow(row) : nodeRow(row)));
    const frag = document.createDocumentFragment();
    for (const r of rowElements) frag.appendChild(r);
    tree.replaceChildren(frag);
    renderArcs();
  }

  // ---------- dependency arcs ----------
  function edgeClass(e) {
    if (e.violation === "introduced") return "introduced";
    if (e.violation === "involved") return "involved";
    if (state.showPre && e.violation === "pre-existing") return "pre";
    if (e.status === "added") return "added";
    if (e.status === "removed") return "removed";
    return "unchanged";
  }

  function anchor(id) {
    for (let cur = id; cur && nodes.has(cur); cur = nodes.get(cur).parent) {
      if (rowIndex.has(cur)) return rowIndex.get(cur);
      if (groupIndex.has(cur)) return groupIndex.get(cur);
    }
    return -1;
  }

  function isWithin(id, ancestor) {
    for (let cur = id; cur && nodes.has(cur); cur = nodes.get(cur).parent) if (cur === ancestor) return true;
    return false;
  }

  function rowLabel(index) {
    const row = rows[index];
    if (row.type === "group") return "unchanged items in " + nodes.get(row.parent).label;
    const n = nodes.get(row.id);
    return n.path || n.label;
  }

  function renderArcs() {
    const height = Math.max(rows.length * ROW, 1);
    arcs.setAttribute("width", GUTTER);
    arcs.setAttribute("height", height);
    arcs.setAttribute("viewBox", "0 0 " + GUTTER + " " + height);
    const defs = svg("defs");
    for (const cls of Object.keys(EDGE_RANK)) {
      const marker = svg("marker", { id: "arrow-" + cls, viewBox: "0 0 8 8", refX: 7, refY: 4, markerWidth: 7, markerHeight: 7, orient: "auto" });
      marker.append(svg("path", { d: "M0,0 L8,4 L0,8 z", class: "m-" + cls }));
      defs.append(marker);
    }
    const grouped = new Map();
    const focus = state.selected;
    for (const e of data.edges) {
      if (!isShownEdge(e)) continue;
      const a = anchor(e.s), b = anchor(e.t);
      if (a < 0 || b < 0 || a === b) continue;
      const key = a + ">" + b;
      let g = grouped.get(key);
      if (!g) { g = { a, b, cls: "unchanged", count: 0, focus: false }; grouped.set(key, g); }
      const cls = edgeClass(e);
      if (EDGE_RANK[cls] > EDGE_RANK[g.cls]) g.cls = cls;
      g.count += 1;
      if (focus && (isWithin(e.s, focus) || isWithin(e.t, focus))) g.focus = true;
    }
    const ordered = [...grouped.values()].sort((x, y) => (x.focus - y.focus) || (EDGE_RANK[x.cls] - EDGE_RANK[y.cls]));
    const frag = document.createDocumentFragment();
    frag.append(defs);
    const x = GUTTER - 4;
    for (const g of ordered) {
      const y1 = g.a * ROW + ROW / 2;
      const y2 = g.b * ROW + ROW / 2;
      const bend = Math.min(GUTTER - 12, 16 + Math.abs(g.b - g.a) * 3);
      const path = svg("path", {
        d: "M " + x + " " + y1 + " C " + (x - bend) + " " + y1 + ", " + (x - bend) + " " + y2 + ", " + (x - 1) + " " + y2,
        class: "edge e-" + g.cls + (focus ? (g.focus ? " focus" : " faded") : ""),
        "marker-end": "url(#arrow-" + g.cls + ")",
      });
      const title = svg("title");
      title.textContent = plural(g.count, "dependency", "dependencies") + " (" + g.cls + "): " + rowLabel(g.a) + " \u2192 " + rowLabel(g.b);
      path.append(title);
      frag.append(path);
    }
    arcs.replaceChildren(frag);
  }

  // ---------- architecture map ----------
  const ROOT = "#root";
  const G = { margin: 16, pad: 12, header: 28, gapX: 22, gapY: 52, lineGap: 18, leafH: 46, fnRow: 18, minW: 120 };
  const FONT = '-apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif';
  const AGG_LABEL = { introduced: "introduced violation", involved: "part of a violation", pre: "pre-existing violation",
    added: "new", changed: "imports changed", removed: "removed", unchanged: "unchanged" };
  const graph = document.getElementById("graph");
  const graphPanel = document.getElementById("graph-panel");
  const zoomLabel = document.getElementById("zoom-level");
  const measureCtx = document.createElement("canvas").getContext("2d");
  const widthCache = new Map();
  const mapOpen = new Set();
  const view = { zoom: 1, w: 0, h: 0, rowMax: 1000, boxes: new Map(), edges: new Map() };
  let mapSearch = { matches: null, within: new Set() };
  let currentView = "map";

  function textWidth(value, size, weight) {
    const key = size + "/" + weight + "/" + value;
    let w = widthCache.get(key);
    if (w === undefined) {
      measureCtx.font = weight + " " + size + "px " + FONT;
      w = Math.ceil(measureCtx.measureText(value).width);
      widthCache.set(key, w);
    }
    return w;
  }

  const chains = new Map();
  function chain(id) {
    let c = chains.get(id);
    if (!c) { c = [ROOT].concat(ancestorsOrSelf(id).reverse()); chains.set(id, c); }
    return c;
  }

  // Each file import, lifted to the two children of the deepest box containing both files.
  const siblingEdges = new Map();
  (function liftEdges() {
    const lifted = new Map();
    for (const e of data.edges) {
      const a = chain(e.s), b = chain(e.t);
      let k = 0;
      while (k + 1 < a.length && k + 1 < b.length && a[k + 1] === b[k + 1]) k += 1;
      if (k + 1 >= a.length || k + 1 >= b.length) continue;
      const key = a[k + 1] + ">" + b[k + 1];
      let s = lifted.get(key);
      if (!s) { s = { key, a: a[k + 1], b: b[k + 1], head: 0, base: 0 }; lifted.set(key, s); push(siblingEdges, a[k], s); }
      if (e.status !== "removed") s.head += 1;
      if (e.status !== "added") s.base += 1;
    }
  })();

  const stats = new Map(); // id -> file counts by status and problems in the subtree
  (function count() {
    const visit = (id) => {
      const n = nodes.get(id);
      const s = { files: { added: 0, modified: 0, renamed: 0, removed: 0, unchanged: 0 }, total: 0, problems: [], pre: [] };
      if (n.kind === "file") { s.files[n.status] += 1; s.total = 1; }
      for (const p of n.problems) (isProblem(p) ? s.problems : s.pre).push(p);
      for (const kid of children.get(id)) {
        const c = visit(kid);
        for (const key of Object.keys(s.files)) s.files[key] += c.files[key];
        s.total += c.total;
        s.problems.push(...c.problems);
        s.pre.push(...c.pre);
      }
      stats.set(id, s);
      return s;
    };
    roots.forEach(visit);
  })();

  const expandable = (id) => children.get(id).length > 0;

  function summaryText(id) {
    const n = nodes.get(id);
    if (n.kind === "file") return functionCounts(id) || plural(children.get(id).length, "function", "functions");
    const f = stats.get(id).files, parts = [];
    if (f.added) parts.push("+" + f.added);
    if (f.modified + f.renamed) parts.push("~" + (f.modified + f.renamed));
    if (f.removed) parts.push("\u2212" + f.removed);
    return plural(stats.get(id).total, "file", "files") + (parts.length ? " \u00B7 " + parts.join(" ") : "");
  }

  function pillFor(id) {
    const s = stats.get(id);
    const pre = !s.problems.length;
    const list = pre ? (state.showPre ? s.pre : []) : s.problems;
    if (!list.length) return null;
    const violations = new Set(list.filter((p) => has(p.violation)).map((p) => p.violation)).size;
    const crap = list.filter((p) => p.kind === "crap").length;
    const parts = [];
    if (violations) parts.push(plural(violations, "violation", "violations"));
    if (crap) parts.push(crap + " CRAP > " + THRESHOLD);
    const text = (pre ? "pre-existing: " : "\u26A0 ") + parts.join(", ");
    return { text, pre, w: textWidth(text, 10, 600) + 12 };
  }

  function fnMeta(n) {
    const a = n.after, b = n.before, side = a || b, parts = [];
    if (has(side.complexity)) {
      const changed = a && b && has(a.complexity) && has(b.complexity) && a.complexity !== b.complexity;
      parts.push(changed ? "cc " + b.complexity + "\u2192" + a.complexity : "cc " + side.complexity);
    }
    if (a && has(a.crap)) parts.push("CRAP " + fixed(a.crap));
    if (n.worse) parts.push("\u25B2 worse");
    return parts.join("  ");
  }

  function headerInfo(id) {
    const n = nodes.get(id);
    const sub = summaryText(id), pill = pillFor(id), labelW = textWidth(n.label, 12, 600);
    return { sub, pill, labelW, w: 42 + labelW + textWidth(sub, 11, 400) + (pill ? 14 + pill.w : 0) + 12 };
  }

  function layoutNode(id) {
    if (!mapOpen.has(id) || !expandable(id)) return layoutLeaf(id);
    return nodes.get(id).kind === "file" ? layoutFile(id) : layoutContainer(id);
  }

  function layoutLeaf(id) {
    const sub = summaryText(id), pill = pillFor(id);
    const w = Math.max(G.minW, 44 + textWidth(nodes.get(id).label, 12, 600), 20 + textWidth(sub, 11, 400) + (pill ? 10 + pill.w : 0));
    return { id, type: "leaf", w, h: G.leafH, sub, pill };
  }

  function layoutFile(id) {
    const head = headerInfo(id);
    const rows = children.get(id).map((fid) => {
      const fn = nodes.get(fid), meta = fnMeta(fn);
      return { id: fid, type: "fn", meta, need: 24 + textWidth("\u0192 " + fn.label, 11, 400) + (meta ? 14 + textWidth(meta, 10, 400) : 0) };
    });
    const w = Math.max(G.minW, head.w, ...rows.map((r) => r.need + 8));
    return { id, type: "file", w, h: G.header + rows.length * G.fnRow + 6, rows, head };
  }

  function layoutContainer(id) {
    const head = headerInfo(id);
    const kids = children.get(id).map(layoutNode);
    const area = arrange(id, kids);
    const w = Math.max(G.minW, head.w, area.w + 2 * G.pad);
    const dx = Math.round((w - area.w) / 2);
    for (const kid of kids) { kid.x += dx; kid.y += G.header + 8; }
    return { id, type: "container", w, h: G.header + 8 + area.h + G.pad, kids, head };
  }

  // Layers the children of one box so that importers sit above what they import.
  function arrange(container, items) {
    if (!items.length) return { w: 0, h: 0 };
    const index = new Map(items.map((it, i) => [it.id, i]));
    const succ = items.map(() => []), pred = items.map(() => []), linked = items.map(() => false);
    const reaches = (from, to) => {
      const seen = new Set([from]), stack = [from];
      while (stack.length) {
        const v = stack.pop();
        if (v === to) return true;
        for (const w of succ[v]) if (!seen.has(w)) { seen.add(w); stack.push(w); }
      }
      return false;
    };
    // Dependencies that exist at the merge-base fix the order first, so a new back-dependency points upwards.
    const candidates = (siblingEdges.get(container) || []).filter((e) => e.head > 0 && index.has(e.a) && index.has(e.b))
      .sort((x, y) => ((y.base > 0) - (x.base > 0)) || (y.head - x.head) || (x.key < y.key ? -1 : 1));
    for (const e of candidates) {
      const a = index.get(e.a), b = index.get(e.b);
      linked[a] = true; linked[b] = true;
      if (!reaches(b, a)) { succ[a].push(b); pred[b].push(a); }
    }
    const rank = items.map(() => 0), indegree = pred.map((p) => p.length);
    const queue = items.map((_, i) => i).filter((i) => indegree[i] === 0);
    for (let q = 0; q < queue.length; q += 1) {
      const v = queue[q];
      for (const w of succ[v]) {
        rank[w] = Math.max(rank[w], rank[v] + 1);
        indegree[w] -= 1;
        if (indegree[w] === 0) queue.push(w);
      }
    }
    const deepest = Math.max(-1, ...items.map((_, i) => (linked[i] ? rank[i] : -1)));
    items.forEach((_, i) => { if (!linked[i]) rank[i] = deepest + 1; });

    const layers = [];
    items.forEach((_, i) => { (layers[rank[i]] = layers[rank[i]] || []).push(i); });
    const pos = [];
    const number = (layer) => layer.forEach((v, i) => { pos[v] = (i + 0.5) / layer.length; });
    const reorder = (layer, nbrs) => {
      const key = new Map(layer.map((v) => [v, nbrs[v].length ? nbrs[v].reduce((sum, u) => sum + pos[u], 0) / nbrs[v].length : pos[v]]));
      layer.sort((x, y) => (key.get(x) - key.get(y)) || (x - y));
      number(layer);
    };
    layers.forEach(number);
    for (let pass = 0; pass < 4; pass += 1) {
      for (let r = 1; r < layers.length; r += 1) reorder(layers[r], pred);
      for (let r = layers.length - 2; r >= 0; r -= 1) reorder(layers[r], succ);
    }

    const lines = [];
    layers.forEach((layer, r) => {
      let line = { r, items: [], w: 0 };
      for (const v of layer) {
        const it = items[v];
        if (line.items.length && line.w + G.gapX + it.w > view.rowMax) { lines.push(line); line = { r, items: [], w: 0 }; }
        line.w += (line.items.length ? G.gapX : 0) + it.w;
        line.items.push(it);
      }
      lines.push(line);
    });
    const width = Math.max(...lines.map((l) => l.w));
    let y = 0;
    lines.forEach((line, i) => {
      if (i) y += line.r !== lines[i - 1].r ? G.gapY : G.lineGap;
      let x = Math.round((width - line.w) / 2);
      for (const it of line.items) { it.x = x; it.y = y; x += it.w + G.gapX; }
      y += Math.max(...line.items.map((it) => it.h));
    });
    return { w: width, h: y };
  }

  // The box a file is drawn in: itself, or its outermost collapsed ancestor.
  function unitOf(fileId) {
    for (const id of chain(fileId).slice(1)) if (nodes.get(id).kind === "file" || !mapOpen.has(id)) return id;
    return fileId;
  }

  function aggregateClass(members) {
    let best = null;
    for (const e of members) {
      const v = e.violation === "introduced" || e.violation === "involved" ? e.violation
        : state.showPre && e.violation === "pre-existing" ? "pre" : null;
      if (v && (!best || EDGE_RANK[v] > EDGE_RANK[best])) best = v;
    }
    if (best) return best;
    const atHead = members.some((e) => e.status !== "removed"), atBase = members.some((e) => e.status !== "added");
    if (atHead && atBase) return members.every((e) => e.status === "unchanged") ? "unchanged" : "changed";
    return atHead ? "added" : "removed";
  }

  function aggregateEdges() {
    const out = new Map();
    for (const e of data.edges) {
      const a = unitOf(e.s), b = unitOf(e.t);
      if (a === b) continue;
      const key = a + ">" + b;
      if (!out.has(key)) out.set(key, { key, a, b, members: [] });
      out.get(key).members.push(e);
    }
    for (const g of out.values()) g.cls = aggregateClass(g.members);
    return out;
  }

  function edgePath(A, B) {
    const ax = A.ax + A.w / 2, bx = B.ax + B.w / 2;
    const anchor = (box, from, to) => Math.max(box.ax + 10, Math.min(box.ax + box.w - 10, from + (to - from) * 0.25));
    const x1 = anchor(A, ax, bx), x2 = anchor(B, bx, ax);
    if (B.ay >= A.ay + A.h + 6) {
      const y1 = A.ay + A.h, y2 = B.ay, c = Math.max(24, (y2 - y1) / 2);
      return "M" + x1 + "," + y1 + " C" + x1 + "," + (y1 + c) + " " + x2 + "," + (y2 - c) + " " + x2 + "," + y2;
    }
    if (A.ay >= B.ay + B.h + 6) {
      const y1 = A.ay, y2 = B.ay + B.h, c = Math.max(24, (y1 - y2) / 2);
      return "M" + x1 + "," + y1 + " C" + x1 + "," + (y1 - c) + " " + x2 + "," + (y2 + c) + " " + x2 + "," + y2;
    }
    const top = Math.min(A.ay, B.ay) - Math.min(G.gapY - 12, 18 + Math.abs(x2 - x1) * 0.12);
    return "M" + x1 + "," + A.ay + " C" + x1 + "," + top + " " + x2 + "," + top + " " + x2 + "," + B.ay;
  }

  function isFocused(g, focus) {
    if (focus.edge) return g.key === focus.edge;
    const a = isWithin(g.a, focus.node), b = isWithin(g.b, focus.node);
    return a !== b || (!a && !b && (isWithin(focus.node, g.a) || isWithin(focus.node, g.b)));
  }

  function textAt(x, y, value, cls, anchor) {
    const t = svg("text", anchor ? { x, y, class: cls, "text-anchor": anchor } : { x, y, class: cls });
    t.textContent = value;
    return t;
  }

  function titleOf(value) {
    const t = svg("title");
    t.textContent = value;
    return t;
  }

  function nodeTooltip(id) {
    const n = nodes.get(id), s = stats.get(id);
    const lines = [(n.path || n.label) + " \u2014 " + n.status, summaryText(id)];
    const problems = [...new Set(s.problems.concat(state.showPre ? s.pre : []).map((p) => p.text))];
    for (const text of problems.slice(0, 8)) lines.push("\u26A0 " + text);
    if (problems.length > 8) lines.push("\u2026 " + (problems.length - 8) + " more");
    if (roots.includes(id)) return lines.join("\n");
    lines.push(!expandable(id) ? "Click for details" : mapOpen.has(id) ? "Click the header to close" : "Click to open");
    return lines.join("\n");
  }

  function boxClass(id, base, linked) {
    const s = stats.get(id), cls = [base, "st-" + nodes.get(id).status];
    if (s.problems.length) cls.push("problem");
    else if (state.showPre && s.pre.length) cls.push("pre-problem");
    if (linked.has(id)) cls.push("linked");
    if (mapSearch.matches) {
      if (mapSearch.matches.has(id)) cls.push("match");
      else if (base === "box leaf" && mapSearch.within.has(id)) cls.push("has-match");
    }
    if (state.selected === id) cls.push("selected");
    return cls.join(" ");
  }

  function drawPill(p, x, y) {
    const g = svg("g", { class: "pill" + (p.pre ? " pre" : "") });
    g.append(svg("rect", { x, y, width: p.w, height: 15, rx: 7.5 }), textAt(x + 6, y + 11, p.text, "pill-text"));
    return g;
  }

  function drawLeaf(box, linked) {
    const n = nodes.get(box.id), x = box.ax, y = box.ay;
    const g = svg("g", { class: boxClass(box.id, "box leaf", linked), "data-id": box.id, "data-act": "toggle", tabindex: 0,
      role: "button", "aria-label": KIND_NAME[n.kind] + " " + (n.path || n.label) + ", " + n.status });
    g.append(svg("rect", { class: "frame", x, y, width: box.w, height: box.h, rx: n.kind === "file" ? 3 : 8 }));
    if (expandable(box.id)) g.append(textAt(x + 8, y + 18, "\u25B8", "twisty"));
    g.append(textAt(x + 20, y + 18, KIND_ICON[n.kind], "kind"), textAt(x + 32, y + 18, n.label, "label"),
      textAt(x + 10, y + 36, box.sub, "sub"));
    if (box.pill) g.append(drawPill(box.pill, x + box.w - 8 - box.pill.w, y + 25));
    g.append(titleOf(nodeTooltip(box.id)));
    return g;
  }

  function drawFrame(box, base, linked) {
    const n = nodes.get(box.id), x = box.ax, y = box.ay, root = roots.includes(box.id);
    const g = svg("g", { class: boxClass(box.id, base, linked), "data-id": box.id, "data-act": "select" });
    g.append(svg("rect", { class: "frame", x, y, width: box.w, height: box.h, rx: 8 }));
    const head = svg("g", { class: "header", "data-id": box.id, "data-act": root ? "select" : "toggle", tabindex: 0, role: "button",
      "aria-label": KIND_NAME[n.kind] + " " + (n.path || n.label) + ", " + n.status + (root ? "" : ", open") });
    head.append(svg("rect", { class: "header-bg", x: x + 1, y: y + 1, width: box.w - 2, height: G.header - 2, rx: 7 }));
    if (!root) head.append(textAt(x + 8, y + 18, "\u25BE", "twisty"));
    head.append(textAt(x + 20, y + 18, KIND_ICON[n.kind], "kind"), textAt(x + 32, y + 18, n.label, "label"),
      textAt(x + 42 + box.head.labelW, y + 18, box.head.sub, "sub"));
    if (box.head.pill) head.append(drawPill(box.head.pill, x + box.w - 10 - box.head.pill.w, y + 6));
    head.append(titleOf(nodeTooltip(box.id)));
    g.append(head);
    return g;
  }

  function drawFile(box, linked) {
    const g = drawFrame(box, "box file-open", linked);
    for (const r of box.rows) {
      const fn = nodes.get(r.id), own = ownProblems(fn), cls = ["fn", "st-" + fn.status];
      if (own.some(isProblem)) cls.push("problem"); else if (own.length) cls.push("pre-problem");
      if (mapSearch.matches && mapSearch.matches.has(r.id)) cls.push("match");
      if (state.selected === r.id) cls.push("selected");
      const row = svg("g", { class: cls.join(" "), "data-id": r.id, "data-act": "select", tabindex: 0, role: "button",
        "aria-label": "Function " + fn.label + ", " + fn.status });
      row.append(svg("rect", { class: "fn-bg", x: r.ax, y: r.ay, width: r.w, height: G.fnRow - 2, rx: 3 }),
        textAt(r.ax + 6, r.ay + 12, "\u0192 " + fn.label, "fn-label"));
      if (r.meta) row.append(textAt(r.ax + r.w - 6, r.ay + 12, r.meta, "meta", "end"));
      row.append(titleOf(fn.label + " \u2014 " + fn.status + "\n" + fn.path + ":" + startLine(fn)
        + own.map((p) => "\n\u26A0 " + p.text).join("")));
      g.append(row);
    }
    return g;
  }

  function edgeTitle(g) {
    const name = (id) => nodes.get(id).path || nodes.get(id).label;
    const added = g.members.filter((e) => e.status === "added").length;
    const removed = g.members.filter((e) => e.status === "removed").length;
    return name(g.a) + " \u2192 " + name(g.b) + "\n" + AGG_LABEL[g.cls] + ": " + plural(g.members.length, "file import", "file imports")
      + (added ? ", " + added + " new" : "") + (removed ? ", " + removed + " removed" : "") + "\nClick for the imports";
  }

  function renderGraph() {
    view.rowMax = Math.max(640, (graphPanel.clientWidth || 1040) - 2 * G.margin - 24);
    const top = roots.map(layoutNode);
    const area = arrange(ROOT, top);
    const containers = [], leaves = [];
    view.boxes = new Map();
    const place = (box, x, y) => {
      box.ax = x; box.ay = y;
      view.boxes.set(box.id, box);
      if (box.type === "container") {
        containers.push(box);
        for (const kid of box.kids) place(kid, x + kid.x, y + kid.y);
        return;
      }
      leaves.push(box);
      if (box.type === "file") {
        box.rows.forEach((r, i) => { r.ax = x + 4; r.ay = y + G.header + i * G.fnRow; r.w = box.w - 8; r.h = G.fnRow; view.boxes.set(r.id, r); });
      }
    };
    for (const box of top) place(box, G.margin + box.x, G.margin + box.y);
    view.w = Math.ceil(area.w + 2 * G.margin);
    view.h = Math.ceil(area.h + 2 * G.margin);
    view.edges = aggregateEdges();
    if (state.edge && !view.edges.has(state.edge)) state.edge = null;

    const sel = state.selected && nodes.get(state.selected);
    const focus = state.edge ? { edge: state.edge } : sel ? { node: sel.kind === "function" ? sel.parent : sel.id } : null;
    const shown = [...view.edges.values()].filter((g) => (state.mapUnchanged || g.cls !== "unchanged" || g.key === state.edge)
      && view.boxes.has(g.a) && view.boxes.has(g.b));
    const linked = new Set();
    for (const g of shown) {
      g.focus = focus ? isFocused(g, focus) : false;
      if (!g.focus) continue;
      for (const end of [g.a, g.b]) if (focus.edge || !isWithin(end, focus.node)) linked.add(end);
    }
    shown.sort((x, y) => (x.focus - y.focus) || (EDGE_RANK[x.cls] - EDGE_RANK[y.cls]));

    const defs = svg("defs");
    for (const cls of Object.keys(EDGE_RANK)) {
      const marker = svg("marker", { id: "g-arrow-" + cls, viewBox: "0 0 8 8", refX: 7, refY: 4, markerWidth: 9, markerHeight: 9,
        markerUnits: "userSpaceOnUse", orient: "auto" });
      marker.append(svg("path", { d: "M0,0 L8,4 L0,8 z", class: "m-" + cls }));
      defs.append(marker);
    }
    const layerC = svg("g", { class: "containers" }), layerE = svg("g", { class: "edges" }), layerL = svg("g", { class: "leaves" });
    for (const box of containers) layerC.append(drawFrame(box, "box container", linked));
    for (const g of shown) {
      const d = edgePath(view.boxes.get(g.a), view.boxes.get(g.b));
      layerE.append(svg("path", { d, class: "edge e-" + g.cls + (focus ? (g.focus ? " focus" : " faded") : ""),
        "stroke-width": (1.25 + Math.min(3, Math.log2(g.members.length))).toFixed(2),
        "marker-end": "url(#g-arrow-" + g.cls + ")" }));
      const hit = svg("path", { d, class: "hit", "data-edge": g.key });
      hit.append(titleOf(edgeTitle(g)));
      layerE.append(hit);
    }
    for (const box of leaves) layerL.append(box.type === "file" ? drawFile(box, linked) : drawLeaf(box, linked));
    graph.replaceChildren(defs, layerC, layerE, layerL);
    applyZoom();
  }

  function applyZoom() {
    graph.setAttribute("viewBox", "0 0 " + view.w + " " + view.h);
    graph.setAttribute("width", Math.round(view.w * view.zoom));
    graph.setAttribute("height", Math.round(view.h * view.zoom));
    zoomLabel.textContent = Math.round(view.zoom * 100) + "%";
  }

  function setZoom(zoom, cx, cy) {
    const old = view.zoom;
    view.zoom = Math.max(0.2, Math.min(2.5, zoom));
    const px = graphPanel.scrollLeft + cx, py = graphPanel.scrollTop + cy;
    applyZoom();
    graphPanel.scrollLeft = px * view.zoom / old - cx;
    graphPanel.scrollTop = py * view.zoom / old - cy;
  }

  function ensureVisible(id) {
    const b = view.boxes.get(id);
    if (!b) return;
    const z = view.zoom, p = graphPanel, m = 24;
    const left = b.ax * z - m, top = b.ay * z - m;
    const right = Math.min((b.ax + b.w) * z + m, left + p.clientWidth), bottom = Math.min((b.ay + b.h) * z + m, top + p.clientHeight);
    if (left < p.scrollLeft) p.scrollLeft = left; else if (right > p.scrollLeft + p.clientWidth) p.scrollLeft = right - p.clientWidth;
    if (top < p.scrollTop) p.scrollTop = top; else if (bottom > p.scrollTop + p.clientHeight) p.scrollTop = bottom - p.clientHeight;
  }

  function defaultMapOpen() {
    mapOpen.clear();
    for (const root of roots) {
      mapOpen.add(root);
      // a lone top-level package is opened, so the first picture shows more than one box
      for (let cur = root; children.get(cur).length === 1 && nodes.get(children.get(cur)[0]).kind === "module";) {
        cur = children.get(cur)[0];
        mapOpen.add(cur);
      }
    }
  }

  function updateMapSearch() {
    if (!state.query) { mapSearch = { matches: null, within: new Set() }; return; }
    searchMatches(state.query);
    const matches = matchSelf, within = new Set();
    matchSelf = null;
    for (const id of matches) for (const a of ancestorsOrSelf(id).slice(1)) within.add(a);
    if (matches.size <= 25) for (const a of within) mapOpen.add(a);
    mapSearch = { matches, within };
  }

  function activate(item, fromKeyboard) {
    const id = item.getAttribute("data-id");
    if (item.getAttribute("data-act") === "toggle" && !roots.includes(id) && expandable(id)) {
      if (mapOpen.has(id)) mapOpen.delete(id); else mapOpen.add(id);
    }
    select(id);
    ensureVisible(id);
    if (fromKeyboard) {
      const target = graph.querySelector('[data-id="' + CSS.escape(id) + '"][tabindex]');
      if (target) target.focus({ preventScroll: true });
    }
  }

  function selectEdge(key) {
    state.selected = null;
    selectedPath = new Set();
    state.edge = key;
    renderGraph();
    renderDetails();
  }

  let drag = null;
  let dragged = false;
  graphPanel.addEventListener("pointerdown", (ev) => {
    dragged = false;
    if (ev.button !== 0 || !graph.contains(ev.target)) return;
    drag = { x: ev.clientX, y: ev.clientY, left: graphPanel.scrollLeft, top: graphPanel.scrollTop };
  });
  window.addEventListener("pointermove", (ev) => {
    if (!drag) return;
    const dx = ev.clientX - drag.x, dy = ev.clientY - drag.y;
    if (!dragged && Math.abs(dx) + Math.abs(dy) < 5) return;
    dragged = true;
    graphPanel.classList.add("panning");
    graphPanel.scrollLeft = drag.left - dx;
    graphPanel.scrollTop = drag.top - dy;
  });
  window.addEventListener("pointerup", () => { drag = null; graphPanel.classList.remove("panning"); });
  graph.addEventListener("click", (ev) => {
    if (dragged) { dragged = false; return; }
    const edge = ev.target.closest("[data-edge]");
    if (edge) { selectEdge(edge.getAttribute("data-edge")); return; }
    const item = ev.target.closest("[data-act]");
    if (item) activate(item, false); else if (state.selected || state.edge) select(null);
  });
  graph.addEventListener("keydown", (ev) => {
    if (ev.key !== "Enter" && ev.key !== " ") return;
    const item = ev.target.closest("[data-act]");
    if (!item) return;
    ev.preventDefault();
    activate(item, true);
  });
  graphPanel.addEventListener("wheel", (ev) => {
    if (!ev.ctrlKey) return;
    ev.preventDefault();
    const rect = graphPanel.getBoundingClientRect();
    setZoom(view.zoom * (ev.deltaY < 0 ? 1.1 : 1 / 1.1), ev.clientX - rect.left, ev.clientY - rect.top);
  }, { passive: false });
  const center = () => [graphPanel.clientWidth / 2, graphPanel.clientHeight / 2];
  document.getElementById("zoom-in").addEventListener("click", () => setZoom(view.zoom * 1.25, ...center()));
  document.getElementById("zoom-out").addEventListener("click", () => setZoom(view.zoom / 1.25, ...center()));
  document.getElementById("zoom-fit").addEventListener("click", () => {
    setZoom(Math.min(1, (graphPanel.clientWidth - 4) / view.w, (graphPanel.clientHeight - 4) / view.h), 0, 0);
    graphPanel.scrollLeft = 0; graphPanel.scrollTop = 0;
  });
  document.getElementById("show-unchanged-edges").addEventListener("change", (ev) => { state.mapUnchanged = ev.target.checked; renderGraph(); });
  document.getElementById("map-open-changes").addEventListener("click", () => {
    for (const n of data.nodes) {
      if (n.kind !== "module") continue;
      const s = stats.get(n.id);
      if (s.total !== s.files.unchanged || s.problems.length || (state.showPre && s.pre.length)) mapOpen.add(n.id);
    }
    renderGraph();
  });
  document.getElementById("map-collapse").addEventListener("click", () => {
    defaultMapOpen();
    state.edge = null;
    select(null);
    graphPanel.scrollLeft = 0; graphPanel.scrollTop = 0;
  });
  let resizeTimer = 0;
  window.addEventListener("resize", () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => { if (currentView === "map") renderGraph(); }, 200);
  });

  // ---------- details panel ----------
  const details = document.getElementById("details");
  const pathOfId = (id) => (nodes.has(id) ? nodes.get(id).path || nodes.get(id).label : id.replace(/^f:/, ""));

  function jump(id, text) {
    return el("a", {
      class: "jump", tabindex: 0, text: text || pathOfId(id),
      onclick: () => reveal(id), onkeydown: (ev) => { if (ev.key === "Enter") reveal(id); },
    });
  }

  function table(headers, body, numeric) {
    return el("table", {},
      el("thead", {}, el("tr", {}, headers.map((h, i) => el("th", { class: numeric && numeric.includes(i) ? "num" : null, text: h })))),
      el("tbody", {}, body));
  }

  function cellOf(value) {
    if (!value) return el("td", {});
    return el("td", { class: "num" + (value.cls ? " " + value.cls : ""), text: value.text, title: value.title });
  }

  // direction: 1 = an increase is worse, -1 = a decrease is worse, 0 = neutral
  function delta(before, after, direction, percent) {
    if (!has(before) || !has(after)) return null;
    const d = after - before;
    if (Math.abs(d) < 1e-9) return { text: "0" };
    const size = percent ? (Math.round(Math.abs(d) * 1000) / 10) + " pp" : fixed(Math.abs(d));
    return { text: (d > 0 ? "+" : "\u2212") + size, cls: d * direction > 0 ? "bad" : "" };
  }

  const value = (side, key) => (side ? side[key] : null);

  function metricsTable(rowsSpec) {
    return table(["Metric", "Before", "After", "\u0394"], rowsSpec.map(([label, b, a, d]) =>
      el("tr", {}, el("td", { text: label }), cellOf(b), cellOf(a), cellOf(d))), [1, 2, 3]);
  }

  const absent = { text: "\u2014", cls: "na", title: "not present on this side" };
  const sideCell = (side, fn) => (side ? fn(side) : absent);
  const ccCell = (s) => (has(s.complexity) ? { text: String(s.complexity) } : { text: "unavailable", cls: "na" });
  const coverageCell = (s) => (has(s.coverage)
    ? { text: pct(s.coverage) + (has(s.valid) ? " (" + s.covered + "/" + s.valid + " lines)" : "") }
    : { text: s.note || "no coverage data", cls: "na" });
  const crapCell = (s) => {
    if (has(s.crap)) return { text: fixed(s.crap), cls: s.crap > THRESHOLD ? "bad" : "" };
    return { text: "n/a: " + (has(s.complexity) ? s.note || "no coverage data" : "complexity unavailable"), cls: "na" };
  };
  const mutationCell = (s) => (s.mutation && has(s.mutation.score)
    ? { text: pct(s.mutation.score) + " (" + s.mutation.detected + "/" + s.mutation.valid + " detected)" }
    : { text: (s.mutation && s.mutation.note) || "no mutation data", cls: "na" });

  function functionDetails(n) {
    const b = n.before, a = n.after;
    const lines = (s) => ({ text: s.start + "\u2013" + s.end });
    return metricsTable([
      ["Lines", sideCell(b, lines), sideCell(a, lines), null],
      ["Complexity", sideCell(b, ccCell), sideCell(a, ccCell), delta(value(b, "complexity"), value(a, "complexity"), 1)],
      ["Coverage", sideCell(b, coverageCell), sideCell(a, coverageCell), delta(value(b, "coverage"), value(a, "coverage"), -1, true)],
      ["CRAP", sideCell(b, crapCell), sideCell(a, crapCell), delta(value(b, "crap"), value(a, "crap"), 1)],
      ["Mutation score", sideCell(b, mutationCell), sideCell(a, mutationCell), null],
    ]);
  }

  function fileDetails(n) {
    const b = n.before, a = n.after;
    const plain = (key) => (s) => (has(s[key]) ? { text: String(s[key]) } : { text: "n/a", cls: "na" });
    const fileCoverage = (s) => (has(s.coverage) ? { text: pct(s.coverage) } : { text: s.note || "no coverage data", cls: "na" });
    const maxCrap = (s) => (has(s.maxCrap) ? { text: fixed(s.maxCrap), cls: s.maxCrap > THRESHOLD ? "bad" : "" }
      : { text: "n/a", cls: "na", title: s.note || "no coverage data" });
    const spec = [
      ["Lines", sideCell(b, plain("lines")), sideCell(a, plain("lines")), delta(value(b, "lines"), value(a, "lines"), 0)],
      ["Functions", sideCell(b, plain("functions")), sideCell(a, plain("functions")), delta(value(b, "functions"), value(a, "functions"), 0)],
      ["Max complexity", sideCell(b, plain("maxComplexity")), sideCell(a, plain("maxComplexity")), delta(value(b, "maxComplexity"), value(a, "maxComplexity"), 1)],
      ["Max CRAP", sideCell(b, maxCrap), sideCell(a, maxCrap), delta(value(b, "maxCrap"), value(a, "maxCrap"), 1)],
      ["Line coverage", sideCell(b, fileCoverage), sideCell(a, fileCoverage), delta(value(b, "coverage"), value(a, "coverage"), -1, true)],
      ["Mutation score", sideCell(b, mutationCell), sideCell(a, mutationCell), null],
    ];
    if (value(b, "error") || value(a, "error")) {
      const error = (s) => (s.error ? { text: s.error, cls: "bad" } : { text: "none" });
      spec.push(["Parse error", sideCell(b, error), sideCell(a, error), null]);
    }
    return metricsTable(spec);
  }

  function contentSummary(id) {
    const counts = {};
    const walk = (x) => {
      for (const k of children.get(x)) {
        const n = nodes.get(k);
        counts[n.kind] = counts[n.kind] || { added: 0, modified: 0, renamed: 0, removed: 0, unchanged: 0 };
        counts[n.kind][n.status] += 1;
        walk(k);
      }
    };
    walk(id);
    const statuses = ["added", "modified", "renamed", "removed", "unchanged"];
    return table(["Contains"].concat(statuses), ["module", "file", "function"].filter((k) => counts[k]).map((k) =>
      el("tr", {}, el("td", { text: k + "s" }), statuses.map((s) => el("td", { class: "num", text: String(counts[k][s]) })))),
      [1, 2, 3, 4, 5]);
  }

  function dependencyList(title, list, otherKey) {
    const parts = [el("h4", { text: title + " (" + (list ? list.length : 0) + ")" })];
    if (!list || !list.length) return parts.concat(el("p", { class: "empty", text: "none" }));
    const sorted = list.slice().sort((x, y) => (EDGE_RANK[edgeClass(y)] - EDGE_RANK[edgeClass(x)]) || (x[otherKey] < y[otherKey] ? -1 : 1));
    return parts.concat(el("ul", {}, sorted.map((e) => el("li", {},
      el("span", { class: "state " + e.status, text: e.status }), " ",
      e.violation ? el("span", { class: "state " + e.violation, text: e.violation }) : null, e.violation ? " " : null,
      jump(e[otherKey]),
      e.imports.map(([line, text]) => el("div", { class: "mono", text: "L" + line + ": " + text }))))));
  }

  function moduleDependencies(id) {
    const groups = { outgoing: new Map(), incoming: new Map() };
    for (const e of data.edges) {
      const fromInside = isWithin(e.s, id), toInside = isWithin(e.t, id);
      if (fromInside === toInside) continue;
      const other = fromInside ? e.t : e.s;
      push(fromInside ? groups.outgoing : groups.incoming, nodes.has(other) ? nodes.get(other).parent || other : other, e);
    }
    const section = (title, map) => {
      const items = [...map.entries()].map(([target, members]) => ({ target, members, cls: aggregateClass(members) }))
        .sort((x, y) => (EDGE_RANK[y.cls] - EDGE_RANK[x.cls]) || (y.members.length - x.members.length) || (x.target < y.target ? -1 : 1));
      const parts = [el("h4", { text: title + " (" + items.length + ")" })];
      if (!items.length) return parts.concat(el("p", { class: "empty", text: "none" }));
      return parts.concat(el("ul", {}, items.slice(0, LIST_LIMIT).map((it) => el("li", {},
        el("span", { class: "state " + it.cls, text: AGG_LABEL[it.cls] }), " ", jump(it.target),
        " \u2014 " + plural(it.members.length, "import", "imports")))));
    };
    return section("Depends on", groups.outgoing).concat(section("Used by", groups.incoming));
  }

  function renderEdgeDetails(g) {
    const added = g.members.filter((e) => e.status === "added").length;
    const removed = g.members.filter((e) => e.status === "removed").length;
    const members = g.members.slice().sort((x, y) => (EDGE_RANK[edgeClass(y)] - EDGE_RANK[edgeClass(x)])
      || (x.s + x.t < y.s + y.t ? -1 : 1));
    details.replaceChildren(
      el("h3", { text: "Dependency" }),
      el("div", { class: "path" }, jump(g.a), " \u2192 ", jump(g.b)),
      el("div", {}, el("span", { class: "state " + g.cls, text: AGG_LABEL[g.cls] }),
        " " + plural(g.members.length, "file import", "file imports") + (added ? ", " + added + " new" : "")
        + (removed ? ", " + removed + " removed" : "")),
      el("h4", { text: "Imports" }),
      el("ul", {}, members.slice(0, LIST_LIMIT).map((e) => el("li", {},
        el("span", { class: "state " + e.status, text: e.status }), " ",
        e.violation ? el("span", { class: "state " + e.violation, text: e.violation }) : null, e.violation ? " " : null,
        jump(e.s), " \u2192 ", jump(e.t),
        e.imports.map(([line, text]) => el("div", { class: "mono", text: "L" + line + ": " + text }))))));
  }

  function renderDetails() {
    if (currentView === "map" && state.edge && view.edges.has(state.edge)) { renderEdgeDetails(view.edges.get(state.edge)); return; }
    const n = state.selected && nodes.get(state.selected);
    if (!n) { renderHint(); return; }
    const parts = [
      el("h3", {}, KIND_NAME[n.kind] + " ", el("span", { class: "mono", text: n.label })),
      el("div", { class: "path mono", text: n.kind === "function" ? n.path + ":" + startLine(n) : n.kind === "language" ? "(repository root)" : n.path + (n.name && n.name !== n.path ? "  (" + n.name + ")" : "") }),
    ];
    if (n.oldPath) parts.push(el("div", { class: "path", text: "renamed from " + n.oldPath }));
    parts.push(el("div", {}, el("span", { class: "state " + n.status, text: n.status }), n.worse ? el("span", { class: "badge worse", text: "\u25B2 worse than before" }) : null));
    const problems = ownProblems(n);
    if (problems.length) {
      parts.push(el("h4", { text: "Problems" }));
      parts.push(el("ul", {}, problems.map((p) => el("li", {}, el("span", { class: "state " + (isProblem(p) ? "problem" : "pre-existing"), text: isProblem(p) ? "problem" : "pre-existing" }), " " + p.text))));
    }
    parts.push(el("h4", { text: "Metrics" }));
    if (n.kind === "function") parts.push(functionDetails(n));
    else if (n.kind === "file") parts.push(fileDetails(n));
    else parts.push(contentSummary(n.id));
    if (n.kind === "file") {
      parts.push(...dependencyList("Imports", outgoing.get(n.id), "t"));
      parts.push(...dependencyList("Imported by", incoming.get(n.id), "s"));
    } else if (n.kind === "module") {
      parts.push(...moduleDependencies(n.id));
    }
    details.replaceChildren(...parts);
  }

  function renderHint() {
    const problems = data.nodes.filter((n) => n.problems.some(isProblem));
    const text = currentView === "map"
      ? "Click a module to open it and see its sub-modules and files, click a file to list its functions, and click the header of an open box to close it. Arrows point from the importing to the imported code and add up all imports between the boxes shown; click an arrow to list them. Drag to pan, Ctrl + wheel to zoom."
      : "Select a node in the tree to see its before/after metrics, file path and dependencies. Arrows point from the importing to the imported code.";
    const parts = [el("p", { class: "hint", text })];
    parts.push(el("h4", { text: "Problems in changed code (" + problems.length + ")" }));
    if (!problems.length) parts.push(el("p", { class: "empty", text: "none" }));
    else parts.push(el("ul", {}, problems.slice(0, 20).map((n) => el("li", {},
      jump(n.id, n.kind === "function" ? n.label + " in " + n.path : n.path || n.label), " \u2014 ",
      n.problems.filter(isProblem).map((p) => p.text).join("; ")))));
    details.replaceChildren(...parts);
  }

  // ---------- selection and navigation ----------
  function renderView() {
    if (currentView === "map") renderGraph(); else renderTree();
  }

  function select(id) {
    state.selected = id;
    state.edge = null;
    selectedPath = new Set(id ? ancestorsOrSelf(id) : []);
    renderView();
    renderDetails();
  }

  function toggle(id) {
    if (!children.get(id).length) return;
    if (state.expanded.has(id)) state.expanded.delete(id); else state.expanded.add(id);
    renderTree();
  }

  function scrollToSelection() {
    const id = state.selected;
    if (!id) return;
    if (currentView === "map") {
      graphPanel.scrollIntoView({ block: "nearest" });
      ensureVisible(id);
      return;
    }
    const index = rowIndex.get(id);
    if (index !== undefined) rowElements[index].scrollIntoView({ block: "center" });
  }

  function reveal(id) {
    if (!nodes.has(id)) return;
    if (state.query) { state.query = ""; searchInput.value = ""; updateMapSearch(); }
    const open = currentView === "map" ? mapOpen : state.expanded;
    for (const a of ancestorsOrSelf(id).slice(1)) open.add(a);
    select(id);
    scrollToSelection();
  }

  function setView(name) {
    currentView = name;
    document.body.dataset.view = name;
    document.getElementById("tab-map").setAttribute("aria-selected", String(name === "map"));
    document.getElementById("tab-tree").setAttribute("aria-selected", String(name === "tree"));
    if (state.selected) for (const a of ancestorsOrSelf(state.selected).slice(1)) (name === "map" ? mapOpen : state.expanded).add(a);
    if (name === "map") updateMapSearch();
    state.edge = null;
    renderView();
    renderDetails();
    scrollToSelection();
  }
  document.getElementById("tab-map").addEventListener("click", () => setView("map"));
  document.getElementById("tab-tree").addEventListener("click", () => setView("tree"));

  tree.addEventListener("click", (ev) => {
    const rowEl = ev.target.closest(".row");
    if (!rowEl) return;
    if (rowEl.dataset.group) { state.openGroups.add(rowEl.dataset.group); renderTree(); return; }
    if (ev.target.classList.contains("twisty")) toggle(rowEl.dataset.id);
    else select(rowEl.dataset.id);
  });
  tree.addEventListener("dblclick", (ev) => {
    const rowEl = ev.target.closest(".row");
    if (rowEl && rowEl.dataset.id && !ev.target.classList.contains("twisty")) toggle(rowEl.dataset.id);
  });
  tree.addEventListener("keydown", (ev) => {
    const index = state.selected !== null && rowIndex.has(state.selected) ? rowIndex.get(state.selected) : -1;
    const move = (dir) => {
      let i = index;
      do { i += dir; } while (i >= 0 && i < rows.length && rows[i].type !== "node");
      if (i >= 0 && i < rows.length) { select(rows[i].id); rowElements[i].scrollIntoView({ block: "nearest" }); }
    };
    const current = index >= 0 ? rows[index].id : null;
    switch (ev.key) {
      case "ArrowDown": move(1); break;
      case "ArrowUp": move(-1); break;
      case "ArrowRight":
        if (current && children.get(current).length && !state.expanded.has(current)) toggle(current); else move(1);
        break;
      case "ArrowLeft":
        if (current && state.expanded.has(current)) toggle(current);
        else if (current && nodes.get(current).parent) reveal(nodes.get(current).parent);
        break;
      case "Enter": case " ":
        if (current) toggle(current);
        break;
      default: return;
    }
    ev.preventDefault();
  });

  const searchInput = document.getElementById("search");
  let searchTimer = 0;
  searchInput.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      state.query = searchInput.value.trim();
      if (currentView === "map") updateMapSearch();
      renderView();
    }, 150);
  });
  document.getElementById("show-all-edges").addEventListener("change", (ev) => { state.showAll = ev.target.checked; renderArcs(); });
  document.getElementById("show-pre-existing").addEventListener("change", (ev) => {
    state.showPre = ev.target.checked;
    computePins();
    for (const id of defaultExpanded()) state.expanded.add(id);
    renderAll();
  });
  document.getElementById("expand-all").addEventListener("click", () => {
    for (const n of data.nodes) if (children.get(n.id).length) { state.expanded.add(n.id); state.openGroups.add(n.id); }
    renderTree();
  });
  document.getElementById("reset-view").addEventListener("click", () => {
    state.query = ""; searchInput.value = "";
    state.openGroups = new Set();
    state.selected = null; selectedPath = new Set();
    state.expanded = defaultExpanded();
    renderTree(); renderDetails();
  });

  // ---------- page sections ----------
  const chip = (text, cls) => el("span", { class: "chip" + (cls ? " " + cls : ""), text });

  function renderHeader() {
    const m = data.meta, s = data.summary;
    document.getElementById("title").textContent = "Review map \u2014 " + m.repository;
    const layers = m.layers.mode === "configured"
      ? "configured layers " + m.layers.order.join(" \u2192 ") + " (rule: " + m.layers.rule + ")"
      : "layers inferred from the module structure (cycle check)";
    document.getElementById("refs").replaceChildren(
      "head ", el("code", { text: m.head.ref }), " " + shortSha(m.head.commit) + " compared with base ",
      el("code", { text: m.base.ref }), " " + shortSha(m.base.commit) + " at merge-base " + shortSha(m.mergeBase),
      " \u00B7 " + layers + " \u00B7 CRAP threshold " + m.crapThreshold);
    const f = s.files, fn = s.functions, e = s.edges, v = s.violations;
    const introduced = v.introduced + v.worsened;
    const chips = [
      chip("files +" + f.added + " ~" + f.modified + " \u2212" + f.removed + (f.renamed ? ", " + f.renamed + " renamed" : "")),
      chip("functions +" + fn.added + " ~" + fn.modified + " \u2212" + fn.removed),
      chip("dependencies +" + e.added + " \u2212" + e.removed),
      chip(plural(introduced, "layering violation", "layering violations") + " introduced", introduced ? "bad" : "good"),
      chip("CRAP > " + m.crapThreshold + " in changed code: " + s.crapProblems, s.crapProblems ? "bad" : "good"),
    ];
    if (s.worseFunctions) chips.push(chip(plural(s.worseFunctions, "function", "functions") + " got worse", "warn"));
    if (v["pre-existing"]) chips.push(chip(v["pre-existing"] + " pre-existing violations"));
    if (v.resolved) chips.push(chip(v.resolved + " resolved", "good"));
    if (s.unanalyzed) chips.push(chip(plural(s.unanalyzed, "changed file", "changed files") + " not analyzed"));
    document.getElementById("summary").replaceChildren(...chips);
  }

  function renderLegend() {
    const swatch = (cls, text) => el("span", {}, el("span", { class: "swatch " + cls }), text);
    document.getElementById("legend").replaceChildren(
      swatch("added", "added"), swatch("modified", "modified"), swatch("problem", "problem"), swatch("unchanged", "unchanged"),
      el("span", { text: "arrows point from importer to imported: red = introduced violation, orange = part of it, green = new, yellow = some imports added or removed (map), grey dashed = removed, light grey = unchanged" }));
  }

  function renderViolations() {
    const box = document.getElementById("violations");
    const preCount = data.violations.filter((v) => v.state === "pre-existing").length;
    const list = data.violations.map((v, i) => ({ v, i }))
      .filter(({ v }) => v.state !== "pre-existing" || state.showPre)
      .sort((x, y) => (STATE_ORDER[x.v.state] - STATE_ORDER[y.v.state]) || (x.i - y.i));
    const parts = list.map(({ v }) => el("div", { class: "violation " + v.state },
      el("div", {}, el("span", { class: "state " + v.state, text: v.state }), " ", el("strong", { text: v.title }),
        el("span", { class: "sub", text: "  " + v.language + (v.kind === "cycle" ? " \u00B7 cycle" : " \u00B7 layer rule") })),
      table(["From", "To", "Import", ""], v.evidence.slice(0, LIST_LIMIT).map((e) => el("tr", { class: e.new ? null : "dim" },
        el("td", {}, jump(e.s)), el("td", {}, jump(e.t)),
        el("td", { class: "mono" }, e.imports.map(([line, text]) => el("div", { text: "L" + line + ": " + text }))),
        el("td", {}, e.new ? el("span", { class: "state introduced", text: "new" }) : null))))));
    if (!list.length) parts.push(el("p", { class: "empty", text: "No layering violations introduced by this branch." }));
    if (preCount && !state.showPre) parts.push(el("p", { class: "empty", text: plural(preCount, "pre-existing violation is", "pre-existing violations are") + " hidden; enable \u201Cpre-existing problems\u201D to show them dimmed." }));
    box.replaceChildren(...parts);
  }

  function pairText(n, key, fmt) {
    const f = (side) => (side && has(side[key]) ? fmt(side[key]) : "n/a");
    return n.status === "modified" ? f(n.before) + " \u2192 " + f(n.after) : f(n.after || n.before);
  }

  function renderFunctions() {
    const box = document.getElementById("functions");
    const fns = data.nodes.filter((n) => n.kind === "function" && (n.status === "added" || n.status === "modified"
      || (state.showPre && n.problems.length > 0)));
    if (!fns.length) { box.replaceChildren(el("p", { class: "empty", text: "No added or modified functions." })); return; }
    const score = (n) => [n.problems.some(isProblem) ? 1 : 0, n.worse ? 1 : 0, n.after && has(n.after.crap) ? n.after.crap : -1,
      n.after && has(n.after.complexity) ? n.after.complexity : -1];
    fns.sort((x, y) => {
      const a = score(x), b = score(y);
      for (let i = 0; i < a.length; i += 1) if (a[i] !== b[i]) return b[i] - a[i];
      return x.id < y.id ? -1 : 1;
    });
    const withMutation = data.meta.mutation.head.length > 0;
    const body = fns.slice(0, LIST_LIMIT).map((n) => {
      const a = n.after || {};
      const m = a.mutation || {};
      const problem = n.problems.some(isProblem);
      return el("tr", { class: "clickable" + (!problem && n.problems.length ? " dim" : ""), onclick: () => reveal(n.id) },
        el("td", { class: "mono", text: n.label }),
        el("td", { class: "mono", text: n.path + ":" + startLine(n) }),
        el("td", {}, el("span", { class: "state " + n.status, text: n.status })),
        el("td", { class: "num", text: pairText(n, "complexity", String) }),
        el("td", { class: "num", text: pairText(n, "coverage", pct), title: a.note || null }),
        el("td", { class: "num" + (has(a.crap) && a.crap > THRESHOLD ? " bad" : ""), text: pairText(n, "crap", fixed), title: a.note || null }),
        withMutation ? el("td", { class: "num" + (has(m.score) ? "" : " na"), text: has(m.score) ? pct(m.score) : "n/a",
          title: has(m.score) ? m.detected + "/" + m.valid + " detected" : m.note || null }) : null,
        el("td", {}, problem ? el("span", { class: "state problem", text: "CRAP > " + THRESHOLD }) : null,
          n.worse ? el("span", { class: "badge worse", text: "\u25B2 worse" }) : null));
    });
    const headers = ["Function", "Location", "Status", "Complexity", "Coverage", "CRAP"]
      .concat(withMutation ? ["Mutation"] : [], ["Flags"]);
    const parts = [table(headers, body, withMutation ? [3, 4, 5, 6] : [3, 4, 5])];
    if (fns.length > LIST_LIMIT) parts.push(el("p", { class: "empty", text: (fns.length - LIST_LIMIT) + " more not shown." }));
    box.replaceChildren(...parts);
  }

  function renderAvailability() {
    const box = document.getElementById("availability");
    const parts = data.availability.map((lang) => el("div", {},
      el("h3", { text: lang.language + (lang.files ? " \u2014 " + lang.files.head + " files at head, " + lang.files.base + " at merge-base" : "") }),
      table(["Metric", "Status", "Detail"], lang.metrics.map((m) => el("tr", {},
        el("td", { text: m.name }),
        el("td", {}, el("span", { class: "state " + (m.available ? "yes" : "no"), text: m.available ? "available" : "unavailable" })),
        el("td", { class: m.available ? null : "na", text: m.detail }))))));
    if (!parts.length) parts.push(el("p", { class: "empty", text: "No language adapters are installed." }));
    const unmatched = data.meta.coverage.unmatched;
    if (unmatched.length) {
      parts.push(el("p", { class: "hint", text: plural(unmatched.length, "coverage report entry", "coverage report entries")
        + " did not match a file of the head revision (outside the repository, deleted, or ambiguous), e.g. " + unmatched.slice(0, 5).join(", ") }));
    }
    const mutUnmatched = data.meta.mutation.unmatched;
    if (mutUnmatched.length) {
      parts.push(el("p", { class: "hint", text: plural(mutUnmatched.length, "mutation report file", "mutation report files")
        + " did not match a file of the head revision, e.g. " + mutUnmatched.slice(0, 5).join(", ") }));
    }
    box.replaceChildren(...parts);
  }

  function renderUnanalyzed() {
    const box = document.getElementById("unanalyzed");
    const list = data.unanalyzed;
    if (!list.length) { box.replaceChildren(el("p", { class: "empty", text: "Every changed file was analyzed." })); return; }
    const parts = [table(["Path", "Change", "Reason"], list.slice(0, LIST_LIMIT).map((u) => el("tr", {},
      el("td", { class: "mono", text: u.path + (u.oldPath ? "  \u2190 " + u.oldPath : "") }),
      el("td", {}, el("span", { class: "state " + u.status, text: u.status })),
      el("td", { class: "na", text: u.reason }))))];
    if (list.length > LIST_LIMIT) parts.push(el("p", { class: "empty", text: (list.length - LIST_LIMIT) + " more not shown." }));
    box.replaceChildren(...parts);
  }

  function renderFooter() {
    document.getElementById("limitations").replaceChildren(...data.limitations.map((text) => el("li", { text })));
    document.getElementById("generator").textContent = "Generated by " + data.meta.tool
      + " from git objects only (deterministic static analysis, no network access).";
  }

  function renderAll() {
    renderView();
    renderDetails();
    renderViolations();
    renderFunctions();
  }

  computePins();
  state.expanded = defaultExpanded();
  defaultMapOpen();
  renderHeader();
  renderLegend();
  renderAll();
  renderAvailability();
  renderUnanalyzed();
  renderFooter();
})();
