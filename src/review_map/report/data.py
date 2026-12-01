"""Turns an Analysis into the JSON document that is embedded in the HTML report."""

from __future__ import annotations

import platform
from collections import Counter
from typing import Any

from review_map import __version__
from review_map.adapters.base import COMPLEXITY, DEPENDENCIES, STRUCTURE
from review_map.cobertura import CoverageData
from review_map.diff import ADDED, MODIFIED, REMOVED, RENAMED, UNCHANGED, FileDelta, FunctionDelta
from review_map.layering import INTRODUCED, PRE_EXISTING, RESOLVED, WORSENED, Violation
from review_map.metrics import Metrics, file_coverage
from review_map.model import FileModel
from review_map.mutation import NO_MUTATION, MutationData, MutationScore
from review_map.pipeline import Analysis

PROBLEM = "problem"  # in code changed by the branch
PRE_EXISTING_PROBLEM = "pre-existing"

EDGE_RANK = {"introduced": 4, "involved": 3, "pre-existing": 2, "resolved": 1}

LIMITATIONS = [
    "Static analysis only: dependencies created through dynamic imports (importlib, __import__), reflection, "
    "dependency injection containers or plugin registries are not visible.",
    "Generated code is analyzed like hand-written code unless it is excluded with the config 'exclude' patterns.",
    "Only committed content is compared; uncommitted changes in the working tree are ignored.",
    "Python imports are resolved to repository files through package (__init__.py) chains, a 'src' folder and "
    "the repository root; other sys.path setups can leave internal imports unresolved.",
    "Imports inside functions and under 'if TYPE_CHECKING:' count as dependencies.",
    "Python files are parsed with the grammar of the interpreter running review-map ({python}); newer syntax "
    "shows as a parse error.",
    "Functions are matched by qualified name, so a renamed function shows as removed + added; a renamed "
    "package shows as a removed and an added module.",
    "Coverage is only read from the given Cobertura reports, never measured. Reports must be produced for the "
    "analyzed commit; files whose report does not fit (lines past the end or on blank lines) are marked stale.",
    "Mutation results are only read from the given mutation-testing-elements JSON reports, never run; a file whose "
    "recorded source differs from the analyzed commit is marked stale. Mutants on a function's signature or "
    "decorator lines count for the file only.",
    "Complexity is lizard's cyclomatic complexity (CCN), which also counts boolean operators as decisions.",
    "Symbolic links and git submodules are skipped. Config glob patterns use fnmatch, where '*' also matches '/'.",
]


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 4)


def _mutation(score: MutationScore | None) -> dict[str, Any]:
    if score is None:
        return {"score": None, "detected": None, "valid": None, "note": NO_MUTATION}
    return {"score": _round(score.score), "detected": score.detected, "valid": score.valid, "note": score.note}


def _function_side(fn, metrics: Metrics | None, mutation: MutationScore | None) -> dict[str, Any]:
    side: dict[str, Any] = {"start": fn.start_line, "end": fn.end_line, "complexity": fn.complexity}
    if metrics is not None:
        side.update(coverage=_round(metrics.coverage), crap=_round(metrics.crap), covered=metrics.lines_covered,
                    valid=metrics.lines_valid, note=metrics.note)
    side["mutation"] = _mutation(mutation)
    return side


def _file_side(model: FileModel, metrics: dict[str, Metrics], coverage: CoverageData | None,
               mutation: MutationScore | None) -> dict[str, Any]:
    lines, note = file_coverage(model.path, coverage)
    complexities = [f.complexity for f in model.functions if f.complexity is not None]
    craps = [m.crap for m in metrics.values() if m.crap is not None]
    return {
        "lines": model.line_count,
        "functions": len(model.functions),
        "maxComplexity": max(complexities, default=None),
        "maxCrap": _round(max(craps, default=None)),
        "coverage": _round(len(lines.covered) / len(lines.valid)) if lines and lines.valid else None,
        "note": note if lines is None else None,
        "mutation": _mutation(mutation),
        "error": model.error,
        "imports": [[i.line, i.text, i.target] for i in model.imports],
    }


def is_worse(before: Metrics | None, after: Metrics | None) -> bool:
    """CRAP increased; when CRAP is not available on both sides, complexity increased."""
    if before is None or after is None:
        return False
    if before.crap is not None and after.crap is not None:
        return after.crap > before.crap + 1e-9
    if before.complexity is not None and after.complexity is not None:
        return after.complexity > before.complexity
    return False


class _Builder:
    def __init__(self, analysis: Analysis):
        self.a = analysis
        self.threshold = analysis.config.crap_threshold
        self.nodes: dict[str, dict[str, Any]] = {}
        self.children: dict[str, list[str]] = {}

    def add(self, node_id: str, parent: str | None, kind: str, label: str, **fields: Any) -> dict[str, Any]:
        node = {"id": node_id, "parent": parent, "kind": kind, "label": label, "status": UNCHANGED,
                "problems": [], **fields}
        self.nodes[node_id] = node
        if parent is not None:
            self.children.setdefault(parent, []).append(node_id)
        return node

    def module(self, language: str, module: str, name: str | None) -> str:
        parent = f"l:{language}"
        if parent not in self.nodes:
            self.add(parent, None, "language", language)
        if not module:
            return parent
        parts = module.split("/")
        for depth in range(1, len(parts) + 1):
            key = "/".join(parts[:depth])
            node_id = f"m:{language}:{key}"
            if node_id not in self.nodes:
                self.add(node_id, parent, "module", parts[depth - 1], path=key)
            parent = node_id
        if name:
            self.nodes[parent]["name"] = name
        return parent

    def file(self, delta: FileDelta) -> None:
        current = delta.current
        parent = self.module(current.language, current.module, current.module_name)
        node_id = f"f:{delta.path}"
        before_metrics = self.a.base_metrics.get(delta.old_path or delta.path, {}) if delta.before else {}
        after_metrics = self.a.head_metrics.get(delta.path, {}) if delta.after else {}
        no_scores: tuple[MutationScore | None, dict[str, MutationScore]] = (None, {})
        before_mutation = self.a.base_mutation_scores.get(delta.old_path or delta.path, no_scores)
        after_mutation = self.a.head_mutation_scores.get(delta.path, no_scores)
        node = self.add(node_id, parent, "file", delta.path.rsplit("/", 1)[-1], path=delta.path,
                        status=delta.status, language=current.language)
        if delta.old_path:
            node["oldPath"] = delta.old_path
        node["before"] = (_file_side(delta.before, before_metrics, self.a.base_coverage, before_mutation[0])
                          if delta.before else None)
        node["after"] = (_file_side(delta.after, after_metrics, self.a.coverage, after_mutation[0])
                         if delta.after else None)
        for fn in delta.functions:
            self.function(node_id, delta, fn, before_metrics.get(fn.qualname), after_metrics.get(fn.qualname),
                          before_mutation[1].get(fn.qualname), after_mutation[1].get(fn.qualname))

    def function(self, file_id: str, delta: FileDelta, fn: FunctionDelta, before: Metrics | None,
                 after: Metrics | None, before_mutation: MutationScore | None,
                 after_mutation: MutationScore | None) -> None:
        node = self.add(f"fn:{delta.path}::{fn.qualname}", file_id, "function", fn.qualname, path=delta.path,
                        status=fn.status)
        node["before"] = _function_side(fn.before, before, before_mutation) if fn.before else None
        node["after"] = _function_side(fn.after, after, after_mutation) if fn.after else None
        node["worse"] = is_worse(before, after) if fn.status == MODIFIED else False
        if after is not None and after.crap is not None and after.crap > self.threshold:
            severity = PROBLEM if fn.status in (ADDED, MODIFIED) else PRE_EXISTING_PROBLEM
            node["problems"].append({"kind": "crap", "severity": severity,
                                     "text": f"CRAP {after.crap:.1f} > {self.threshold:g}"})

    def roll_up_status(self) -> None:
        """Modules take their status from their contents."""
        def visit(node_id: str) -> str:
            node = self.nodes[node_id]
            kids = self.children.get(node_id, [])
            if node["kind"] in ("language", "module") and kids:
                statuses = {visit(k) for k in kids}
                if statuses == {ADDED}:
                    node["status"] = ADDED
                elif statuses == {REMOVED}:
                    node["status"] = REMOVED
                elif statuses == {UNCHANGED}:
                    node["status"] = UNCHANGED
                else:
                    node["status"] = MODIFIED
            else:
                for k in kids:
                    visit(k)
            return node["status"]
        for root in [n for n, node in self.nodes.items() if node["parent"] is None]:
            visit(root)


def _violation(v: Violation) -> dict[str, Any]:
    return {
        "kind": v.kind, "language": v.language, "state": v.state, "title": v.title, "scope": v.scope,
        "members": v.members,
        "evidence": [{"s": f"f:{e.source}", "t": f"f:{e.target}", "new": e.new,
                      "imports": [[i.line, i.text] for i in e.imports]} for e in v.evidence],
    }


def _edge_states(violations: list[Violation]) -> dict[tuple[str, str], tuple[str, list[int]]]:
    states: dict[tuple[str, str], tuple[str, list[int]]] = {}
    for index, v in enumerate(violations):
        for e in v.evidence:
            if v.state in (INTRODUCED, WORSENED):
                state = "introduced" if e.new else "involved"
            elif v.state == PRE_EXISTING:
                state = "pre-existing"
            else:
                state = "resolved"
            key = (e.source, e.target)
            current, indices = states.get(key, (None, []))
            best = state if current is None or EDGE_RANK[state] > EDGE_RANK[current] else current
            states[key] = (best, indices + [index])
    return states


def _report_availability(kind: str, language: str, files: dict[str, FileModel],
                         data: CoverageData | MutationData | None) -> dict:
    if data is None:
        return {"available": False, "detail": f"no {kind} data"}
    paths = [p for p, f in files.items() if f.language == language]
    matched = sum(1 for p in paths if p in data.files)
    stale = sum(1 for p in paths if p in data.stale)
    detail = f"{matched} of {len(paths)} files in the report"
    if stale:
        detail += f", {stale} stale (report does not match the revision)"
    if not matched:
        return {"available": False, "detail": f"no {kind} data for {language} files in the given report(s)"
                + (f"; {stale} stale" if stale else "")}
    return {"available": True, "detail": detail}


def _availability(a: Analysis) -> list[dict[str, Any]]:
    rows = []
    for adapter in a.adapters:
        caps = adapter.availability()
        metrics = [{"name": name, **vars(caps[key])} if key in caps else
                   {"name": name, "available": False, "detail": "not reported by the adapter"}
                   for key, name in ((STRUCTURE, "structure"), (DEPENDENCIES, "dependencies"),
                                     (COMPLEXITY, "complexity"))]
        metrics.append({"name": "coverage (head)",
                        **_report_availability("coverage", adapter.name, a.head.files, a.coverage)})
        metrics.append({"name": "coverage (merge-base)",
                        **_report_availability("coverage", adapter.name, a.base.files, a.base_coverage)})
        metrics.append({"name": "mutation (head)",
                        **_report_availability("mutation", adapter.name, a.head.files, a.mutation)})
        metrics.append({"name": "mutation (merge-base)",
                        **_report_availability("mutation", adapter.name, a.base.files, a.base_mutation)})
        files = {"base": sum(1 for f in a.base.files.values() if f.language == adapter.name),
                 "head": sum(1 for f in a.head.files.values() if f.language == adapter.name)}
        rows.append({"language": adapter.name, "files": files, "metrics": metrics})
    for failure in a.adapter_failures:
        rows.append({"language": failure.name, "files": None, "metrics": [
            {"name": "adapter", "available": False, "detail": f"failed to load: {failure.reason}"}]})
    return rows


def summarize(a: Analysis) -> dict[str, Any]:
    files = Counter(d.status for d in a.diff.files.values())
    functions = Counter(f.status for d in a.diff.files.values() for f in d.functions)
    edges = Counter(e.status for e in a.diff.edges)
    violations = Counter(v.state for v in a.violations)
    crap = sum(1 for d in a.diff.files.values() for f in d.functions
               if f.status in (ADDED, MODIFIED)
               and (m := a.head_metrics.get(d.path, {}).get(f.qualname)) is not None
               and m.crap is not None and m.crap > a.config.crap_threshold)
    worse = sum(1 for d in a.diff.files.values() for f in d.functions if f.status == MODIFIED and is_worse(
        a.base_metrics.get(d.old_path or d.path, {}).get(f.qualname), a.head_metrics.get(d.path, {}).get(f.qualname)))
    return {
        "files": {s: files.get(s, 0) for s in (ADDED, MODIFIED, RENAMED, REMOVED, UNCHANGED)},
        "functions": {s: functions.get(s, 0) for s in (ADDED, MODIFIED, REMOVED, UNCHANGED)},
        "edges": {s: edges.get(s, 0) for s in (ADDED, REMOVED, UNCHANGED)},
        "violations": {s: violations.get(s, 0) for s in (INTRODUCED, WORSENED, PRE_EXISTING, RESOLVED)},
        "crapProblems": crap,
        "worseFunctions": worse,
        "unanalyzed": len(a.unanalyzed),
    }


def build_report(a: Analysis) -> dict[str, Any]:
    builder = _Builder(a)
    for delta in a.diff.files.values():
        builder.file(delta)
    builder.roll_up_status()

    edge_states = _edge_states(a.violations)
    for index, v in enumerate(a.violations):
        severity = PROBLEM if v.state in (INTRODUCED, WORSENED) else PRE_EXISTING_PROBLEM if v.state == PRE_EXISTING else None
        if severity is None:
            continue
        for e in v.evidence:
            node = builder.nodes.get(f"f:{e.source}")
            if node is not None and (e.new or severity == PRE_EXISTING_PROBLEM):
                problem = {"kind": v.kind, "severity": severity, "text": v.title, "violation": index}
                if problem not in node["problems"]:
                    node["problems"].append(problem)

    edges = []
    for e in a.diff.edges:
        state, indices = edge_states.get((e.source, e.target), (None, []))
        imports = e.after if e.status != REMOVED else e.before
        edges.append({"s": f"f:{e.source}", "t": f"f:{e.target}", "status": e.status, "violation": state,
                      "violations": indices, "imports": [[i.line, i.text] for i in imports]})

    revs = a.revisions
    config = a.config
    return {
        "meta": {
            "tool": f"review-map {__version__}",
            "repository": revs.root.name,
            "base": {"ref": revs.base_ref, "commit": revs.base_commit},
            "head": {"ref": revs.head_ref, "commit": revs.head_commit},
            "mergeBase": revs.merge_base,
            "crapThreshold": config.crap_threshold,
            "layers": {"mode": "configured" if config.layers else "inferred", "rule": config.layer_rule,
                       "order": [layer.name for layer in config.layers],
                       "allow": sorted(list(pair) for pair in config.allow)},
            "coverage": {"head": a.coverage.reports if a.coverage else [],
                         "base": a.base_coverage.reports if a.base_coverage else [],
                         "unmatched": a.coverage.unmatched[:200] if a.coverage else []},
            "mutation": {"head": a.mutation.reports if a.mutation else [],
                         "base": a.base_mutation.reports if a.base_mutation else [],
                         "unmatched": a.mutation.unmatched[:200] if a.mutation else []},
        },
        "summary": summarize(a),
        "nodes": list(builder.nodes.values()),
        "edges": edges,
        "violations": [_violation(v) for v in a.violations],
        "availability": _availability(a),
        "unanalyzed": [{"path": u.path, "status": u.status, "reason": u.reason, "oldPath": u.old_path}
                       for u in a.unanalyzed],
        "limitations": [text.format(python=platform.python_version()) for text in LIMITATIONS],
    }
