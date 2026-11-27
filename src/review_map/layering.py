"""Layering checks that compare the merge-base with head.

Default (always on): the module hierarchy is the layer structure. Within every module scope,
the direct children (sub-modules and the files directly inside the scope) must not depend on
each other cyclically. The acyclic order among them at the merge-base is the inferred layering,
so any import that closes a cycle goes against it.

Configured layers (optional): every import from a file in one layer to a file in another
must follow the configured top-to-bottom order, the layer rule and the allow list.

Violation states: "introduced" (new at head), "worsened" (already present at the merge-base,
but the branch adds dependencies to it), "pre-existing", and "resolved" (gone at head).
"""

from __future__ import annotations

import fnmatch
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from review_map.config import Config
from review_map.model import CodeModel, FileModel, Import

CYCLE = "cycle"
LAYER = "layer"
INTRODUCED = "introduced"
WORSENED = "worsened"
PRE_EXISTING = "pre-existing"
RESOLVED = "resolved"


@dataclass
class Evidence:
    source: str  # importing file (diff path space)
    target: str  # imported file (diff path space)
    imports: list[Import]  # head import statements; merge-base ones for resolved violations
    new: bool  # the dependency is not part of this violation at the merge-base


@dataclass
class Violation:
    kind: str
    language: str
    state: str
    title: str
    members: list[str]  # cycle: module keys and file paths; layer: [from layer, to layer]
    evidence: list[Evidence]
    scope: str | None = None  # cycle: the module scope whose children form the cycle


@dataclass(frozen=True)
class _Edge:
    source: str
    target: str
    source_file: FileModel
    target_file: FileModel
    imports: list[Import]


_Key = tuple[str, str]


def check_layering(base: CodeModel, head: CodeModel, base_paths: Mapping[str, str], config: Config) -> list[Violation]:
    """``base_paths`` maps merge-base paths to diff paths (see ``ModelDiff.base_paths``)."""
    base_edges = _edges(base, base_paths)
    head_edges = _edges(head, None)
    violations = find_cycles(base_edges, head_edges)
    if config.layers:
        violations += find_layer_violations(base_edges, head_edges, config)
    return violations


def _edges(model: CodeModel, to_diff: Mapping[str, str] | None) -> dict[_Key, _Edge]:
    result = {}
    for (source, target), imports in model.file_edges().items():
        key = (to_diff[source], to_diff[target]) if to_diff is not None else (source, target)
        result[key] = _Edge(key[0], key[1], model.files[source], model.files[target], imports)
    return result


# --- cycles -------------------------------------------------------------------------------

def strongly_connected(graph: Mapping[str, Iterable[str]]) -> list[list[str]]:
    """Tarjan's algorithm, iterative so deep graphs cannot exhaust the recursion limit."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    components = []
    for root in sorted(graph):
        if root in index:
            continue
        index[root] = low[root] = len(index)
        stack.append(root)
        on_stack.add(root)
        work = [(root, iter(sorted(graph.get(root, ()))))]
        while work:
            node, successors = work[-1]
            for succ in successors:
                if succ not in index:
                    index[succ] = low[succ] = len(index)
                    stack.append(succ)
                    on_stack.add(succ)
                    work.append((succ, iter(sorted(graph.get(succ, ())))))
                    break
                if succ in on_stack:
                    low[node] = min(low[node], index[succ])
            else:
                work.pop()
                if work:
                    parent = work[-1][0]
                    low[parent] = min(low[parent], low[node])
                if low[node] == index[node]:
                    component = []
                    while True:
                        member = stack.pop()
                        on_stack.discard(member)
                        component.append(member)
                        if member == node:
                            break
                    components.append(sorted(component))
    return components


def _parts(module: str) -> list[str]:
    return module.split("/") if module else []


def _sibling_graphs(edges: Mapping[_Key, _Edge]) -> dict[tuple[str, str], dict[str, dict[str, list[_Key]]]]:
    """(language, scope) -> child -> child -> file edges. Children: "m:<module>" or "f:<file>"."""
    graphs: dict[tuple[str, str], dict[str, dict[str, list[_Key]]]] = {}
    for key, edge in edges.items():
        src, dst = edge.source_file, edge.target_file
        if src.language != dst.language:
            continue
        a, b = _parts(src.module), _parts(dst.module)
        depth = 0
        while depth < min(len(a), len(b)) and a[depth] == b[depth]:
            depth += 1
        child_a = "m:" + "/".join(a[:depth + 1]) if len(a) > depth else "f:" + edge.source
        child_b = "m:" + "/".join(b[:depth + 1]) if len(b) > depth else "f:" + edge.target
        scope = (src.language, "/".join(a[:depth]))
        graphs.setdefault(scope, {}).setdefault(child_a, {}).setdefault(child_b, []).append(key)
    return graphs


def _cycles(graph: Mapping[str, Mapping[str, list[_Key]]]) -> list[frozenset[str]]:
    return [frozenset(c) for c in strongly_connected(graph) if len(c) > 1]


def _cycle_title(scope: str, members: Iterable[str]) -> str:
    prefix = scope + "/" if scope else ""
    names = sorted(m[2:].removeprefix(prefix) for m in members)
    return f"Dependency cycle between {', '.join(names)} in {scope or '(root)'}"


def find_cycles(base_edges: Mapping[_Key, _Edge], head_edges: Mapping[_Key, _Edge]) -> list[Violation]:
    base_graphs = _sibling_graphs(base_edges)
    head_graphs = _sibling_graphs(head_edges)
    violations = []
    for (language, scope), graph in sorted(head_graphs.items()):
        base_graph = base_graphs.get((language, scope), {})
        base_cycles = _cycles(base_graph)
        for cycle in _cycles(graph):
            evidence = []
            for a in sorted(cycle):
                for b, keys in sorted(graph[a].items()):
                    if b in cycle:
                        child_edge_new = b not in base_graph.get(a, {})
                        evidence.extend(Evidence(k[0], k[1], head_edges[k].imports,
                                                 child_edge_new or k not in base_edges) for k in keys)
            if not any(cycle <= old for old in base_cycles):
                state = INTRODUCED
            else:
                state = WORSENED if any(e.new for e in evidence) else PRE_EXISTING
            violations.append(Violation(CYCLE, language, state, _cycle_title(scope, cycle),
                                        sorted(m[2:] for m in cycle), evidence, scope))

    for (language, scope), base_graph in sorted(base_graphs.items()):
        head_cycles = _cycles(head_graphs.get((language, scope), {}))
        for cycle in _cycles(base_graph):
            if any(len(cycle & now) > 1 for now in head_cycles):
                continue
            evidence = [Evidence(k[0], k[1], base_edges[k].imports, False)
                        for a in sorted(cycle) for b, keys in sorted(base_graph[a].items()) if b in cycle
                        for k in keys]
            violations.append(Violation(CYCLE, language, RESOLVED, _cycle_title(scope, cycle),
                                        sorted(m[2:] for m in cycle), evidence, scope))
    return violations


# --- configured layers --------------------------------------------------------------------

def layer_of(path: str, config: Config) -> str | None:
    for layer in config.layers:
        if any(fnmatch.fnmatchcase(path, pattern) for pattern in layer.paths):
            return layer.name
    return None


def is_allowed(source_layer: str, target_layer: str, config: Config) -> bool:
    if source_layer == target_layer or (source_layer, target_layer) in config.allow:
        return True
    order = {layer.name: i for i, layer in enumerate(config.layers)}
    step = order[target_layer] - order[source_layer]
    return step == 1 if config.layer_rule == "adjacent" else step > 0


def _layer_breaches(edges: Mapping[_Key, _Edge], config: Config) -> dict[_Key, dict[_Key, _Edge]]:
    """(from layer, to layer) -> violating file edges. Layers match the path in its own revision."""
    breaches: dict[_Key, dict[_Key, _Edge]] = {}
    for key, edge in edges.items():
        source = layer_of(edge.source_file.path, config)
        target = layer_of(edge.target_file.path, config)
        if source and target and not is_allowed(source, target, config):
            breaches.setdefault((source, target), {})[key] = edge
    return breaches


def _layer_title(pair: _Key, config: Config) -> str:
    rule = "only the next lower layer" if config.layer_rule == "adjacent" else "only lower layers"
    return f"Layer '{pair[0]}' depends on '{pair[1]}' (allowed: {rule})"


def find_layer_violations(base_edges: Mapping[_Key, _Edge], head_edges: Mapping[_Key, _Edge],
                          config: Config) -> list[Violation]:
    base = _layer_breaches(base_edges, config)
    head = _layer_breaches(head_edges, config)
    violations = []
    for pair, edges in sorted(head.items()):
        old = base.get(pair, {})
        evidence = [Evidence(k[0], k[1], e.imports, k not in old) for k, e in sorted(edges.items())]
        state = INTRODUCED if not old else WORSENED if any(e.new for e in evidence) else PRE_EXISTING
        violations.append(Violation(LAYER, edges[min(edges)].source_file.language, state,
                                    _layer_title(pair, config), list(pair), evidence))
    for pair, edges in sorted(base.items()):
        if pair not in head:
            evidence = [Evidence(k[0], k[1], e.imports, False) for k, e in sorted(edges.items())]
            violations.append(Violation(LAYER, edges[min(edges)].source_file.language, RESOLVED,
                                        _layer_title(pair, config), list(pair), evidence))
    return violations
