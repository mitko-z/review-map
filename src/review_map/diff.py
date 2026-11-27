"""Delta between the merge-base model and the head model.

All paths in a diff live in one "diff path space": head paths for files that exist at
head, merge-base paths for removed files. Renamed files are mapped to their head path.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from review_map.model import CodeModel, FileModel, Function, Import

ADDED = "added"
REMOVED = "removed"
MODIFIED = "modified"
RENAMED = "renamed"
UNCHANGED = "unchanged"


@dataclass
class FunctionDelta:
    qualname: str
    status: str
    before: Function | None
    after: Function | None


@dataclass
class FileDelta:
    path: str
    old_path: str | None  # merge-base path when the file was renamed
    status: str
    before: FileModel | None
    after: FileModel | None
    functions: list[FunctionDelta]

    @property
    def current(self) -> FileModel:
        return self.after or self.before  # type: ignore[return-value]


@dataclass
class ModuleDelta:
    key: str  # "<language>:<module>"
    language: str
    module: str
    name: str
    status: str
    files: list[str] = field(default_factory=list)


@dataclass
class EdgeDelta:
    source: str
    target: str
    status: str
    before: list[Import]
    after: list[Import]


@dataclass
class ModelDiff:
    files: dict[str, FileDelta]
    modules: dict[str, ModuleDelta]
    edges: list[EdgeDelta]
    base_paths: dict[str, str]  # merge-base path -> diff path


def diff_functions(before: FileModel | None, after: FileModel | None) -> list[FunctionDelta]:
    old = {f.qualname: f for f in before.functions} if before else {}
    new = {f.qualname: f for f in after.functions} if after else {}
    deltas = []
    for name, fn in new.items():
        prev = old.get(name)
        if prev is None:
            status = ADDED
        elif prev.fingerprint != fn.fingerprint:
            status = MODIFIED
        else:
            status = UNCHANGED
        deltas.append(FunctionDelta(name, status, prev, fn))
    deltas.extend(FunctionDelta(name, REMOVED, fn, None) for name, fn in old.items() if name not in new)
    return deltas


def _file_status(before: FileModel | None, after: FileModel | None, renamed: bool, same_content: bool) -> str:
    if before is None:
        return ADDED
    if after is None:
        return REMOVED
    if renamed:
        return RENAMED
    return UNCHANGED if same_content else MODIFIED


def diff_models(base: CodeModel, head: CodeModel, renames: dict[str, str],
                base_tree: dict[str, str], head_tree: dict[str, str]) -> ModelDiff:
    """Compare models; ``*_tree`` map path -> blob id so identical content is recognized exactly."""
    effective = {old: new for old, new in renames.items() if old in base.files and new in head.files}
    base_paths = {p: effective.get(p, p) for p in base.files}
    previous = {new: old for old, new in base_paths.items()}

    files: dict[str, FileDelta] = {}
    for path in sorted(set(head.files) | set(base_paths.values())):
        after = head.files.get(path)
        old_path = previous.get(path)
        before = base.files.get(old_path) if old_path is not None else None
        renamed = old_path is not None and old_path != path
        same = old_path is not None and base_tree.get(old_path) == head_tree.get(path)
        files[path] = FileDelta(path, old_path if renamed else None,
                                _file_status(before, after, renamed, same), before, after,
                                diff_functions(before, after))

    return ModelDiff(files, _diff_modules(files), _diff_edges(base, head, base_paths), base_paths)


def _diff_modules(files: dict[str, FileDelta]) -> dict[str, ModuleDelta]:
    sides: dict[str, set[str]] = {}
    info: dict[str, FileModel] = {}
    touched: set[str] = set()
    members: dict[str, list[str]] = {}
    for delta in files.values():
        for side, model in (("before", delta.before), ("after", delta.after)):
            if model is None:
                continue
            sides.setdefault(model.module_key, set()).add(side)
            if side == "after" or model.module_key not in info:
                info[model.module_key] = model
            if delta.status != UNCHANGED:
                touched.add(model.module_key)
        members.setdefault(delta.current.module_key, []).append(delta.path)

    modules = {}
    for key in sorted(sides):
        if "before" not in sides[key]:
            status = ADDED
        elif "after" not in sides[key]:
            status = REMOVED
        else:
            status = MODIFIED if key in touched else UNCHANGED
        model = info[key]
        modules[key] = ModuleDelta(key, model.language, model.module, model.module_name, status,
                                   members.get(key, []))
    return modules


def _diff_edges(base: CodeModel, head: CodeModel, base_paths: dict[str, str]) -> list[EdgeDelta]:
    old = {(base_paths[s], base_paths[t]): imps for (s, t), imps in base.file_edges().items()}
    new = head.file_edges()
    edges = []
    for key in sorted(set(old) | set(new)):
        status = ADDED if key not in old else REMOVED if key not in new else UNCHANGED
        edges.append(EdgeDelta(key[0], key[1], status, old.get(key, []), new.get(key, [])))
    return edges
