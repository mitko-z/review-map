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
  const EDGE_RANK = { unchanged: 1, removed: 2, added: 3, pre: 4, involved: 5, introduced: 6 };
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
  const state = { expanded: new Set(), openGroups: new Set(), selected: null, showAll: false, showPre: false, query: "" };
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

  function renderDetails() {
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
    }
    details.replaceChildren(...parts);
  }

  function renderHint() {
    const problems = data.nodes.filter((n) => n.problems.some(isProblem));
    const parts = [el("p", { class: "hint", text: "Select a node in the map to see its before/after metrics, file path and dependencies. Arrows point from the importing to the imported code." })];
    parts.push(el("h4", { text: "Problems in changed code (" + problems.length + ")" }));
    if (!problems.length) parts.push(el("p", { class: "empty", text: "none" }));
    else parts.push(el("ul", {}, problems.slice(0, 20).map((n) => el("li", {},
      jump(n.id, n.kind === "function" ? n.label + " in " + n.path : n.path || n.label), " \u2014 ",
      n.problems.filter(isProblem).map((p) => p.text).join("; ")))));
    details.replaceChildren(...parts);
  }

  // ---------- selection and navigation ----------
  function select(id) {
    state.selected = id;
    selectedPath = new Set(id ? ancestorsOrSelf(id) : []);
    renderTree();
    renderDetails();
  }

  function toggle(id) {
    if (!children.get(id).length) return;
    if (state.expanded.has(id)) state.expanded.delete(id); else state.expanded.add(id);
    renderTree();
  }

  function reveal(id) {
    if (!nodes.has(id)) return;
    for (const a of ancestorsOrSelf(id).slice(1)) state.expanded.add(a);
    if (state.query) { state.query = ""; searchInput.value = ""; }
    select(id);
    const index = rowIndex.get(id);
    if (index !== undefined) rowElements[index].scrollIntoView({ block: "center" });
  }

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
    searchTimer = setTimeout(() => { state.query = searchInput.value.trim(); renderTree(); }, 150);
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
      el("span", { text: "arrows: red = introduced violation, orange = part of it, green = new, grey dashed = removed" }));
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
    renderTree();
    renderDetails();
    renderViolations();
    renderFunctions();
  }

  computePins();
  state.expanded = defaultExpanded();
  renderHeader();
  renderLegend();
  renderAll();
  renderAvailability();
  renderUnanalyzed();
  renderFooter();
})();
