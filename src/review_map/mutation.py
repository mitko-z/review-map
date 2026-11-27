"""Optional mutation-testing input, shared by all languages. It only reads the given reports; it never runs mutants.

Reports use the mutation-testing-elements JSON schema (https://github.com/stryker-mutator/mutation-testing-elements),
written by Stryker, Stryker.NET, Stryker4s, Infection and other tools. Mutation score, as defined by that schema:
detected / valid = (Killed + Timeout) / (Killed + Timeout + Survived + NoCoverage); CompileError, RuntimeError,
Ignored and Pending mutants do not count.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from review_map.cobertura import map_report_paths, normalize
from review_map.gitio import Snapshot
from review_map.metrics import own_lines
from review_map.model import FileModel

NO_MUTATION = "no mutation data"
NOT_IN_REPORT = "file not in mutation report"
NO_VALID_MUTANTS = "no valid mutants in the report"

DETECTED = frozenset({"Killed", "Timeout"})
UNDETECTED = frozenset({"Survived", "NoCoverage"})
STATUSES = DETECTED | UNDETECTED | {"CompileError", "RuntimeError", "Ignored", "Pending"}


class MutationError(ValueError):
    pass


@dataclass(frozen=True)
class Mutant:
    line: int
    column: int
    mutator: str
    replacement: str | None
    status: str

    @property
    def key(self) -> tuple[int, int, str, str | None]:
        return self.line, self.column, self.mutator, self.replacement


@dataclass
class FileMutants:
    source: str | None  # original file content as recorded in the report
    mutants: list[Mutant]


@dataclass
class MutationReport:
    project_root: str | None
    files: dict[str, FileMutants]  # normalized file name as written in the report -> mutants


@dataclass
class MutationData:
    reports: list[str]
    files: dict[str, list[Mutant]]  # repository path -> mutants
    stale: dict[str, str] = field(default_factory=dict)  # repository path -> why the report does not fit it
    unmatched: list[str] = field(default_factory=list)  # report entries not found in the revision


@dataclass(frozen=True)
class MutationScore:
    detected: int | None = None
    valid: int | None = None
    note: str | None = None  # why there is no score

    @property
    def score(self) -> float | None:
        return self.detected / self.valid if self.valid else None


def _mutant(path: Path, name: str, raw: dict) -> Mutant:
    try:
        start, status = raw["location"]["start"], raw["status"]
        line, column = start["line"], start.get("column", 1)
    except (TypeError, KeyError, AttributeError):
        raise MutationError(f"{path}: a mutant in {name} lacks location.start.line or status") from None
    if not all(isinstance(v, int) and not isinstance(v, bool) and v >= 1 for v in (line, column)):
        raise MutationError(f"{path}: a mutant in {name} has an invalid location {start!r}")
    if status not in STATUSES:
        raise MutationError(f"{path}: a mutant in {name} has an unknown status {status!r}")
    replacement = raw.get("replacement")
    return Mutant(line, column, str(raw.get("mutatorName")), replacement if isinstance(replacement, str) else None,
                  status)


def parse_mutation_report(path: Path) -> MutationReport:
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise MutationError(f"cannot read mutation report {path}: {exc.strerror or exc}") from None
    except ValueError as exc:  # JSON or UTF-8 decoding
        raise MutationError(f"invalid mutation report JSON {path}: {exc}") from None
    if (not isinstance(raw, dict) or not isinstance(raw.get("files"), dict)
            or str(raw.get("schemaVersion", "")).split(".")[0] not in ("1", "2")):
        raise MutationError(f"{path} is not a mutation-testing-elements report (needs schemaVersion 1 or 2 and files)")
    root = raw.get("projectRoot")
    files = {}
    for name, entry in raw["files"].items():
        if not isinstance(entry, dict) or not isinstance(entry.get("mutants"), list):
            raise MutationError(f"{path}: file entry {name} has no mutants list")
        source = entry.get("source")
        files[normalize(name)] = FileMutants(source if isinstance(source, str) else None,
                                             [_mutant(path, name, m) for m in entry["mutants"]])
    return MutationReport(normalize(root) if isinstance(root, str) and root.strip() else None, files)


def _rank(status: str) -> int:
    return 2 if status in DETECTED else 1 if status in UNDETECTED else 0


def stale_reason(entry: FileMutants, content: bytes) -> str | None:
    text = content.decode("utf-8", errors="replace").replace("\r\n", "\n")
    if entry.source is not None:
        return None if entry.source.replace("\r\n", "\n") == text else "the source recorded in the report differs"
    count = len(text.split("\n")) - (1 if text.endswith("\n") else 0)
    last = max((m.line for m in entry.mutants), default=0)
    return f"report has a mutant on line {last}, file has {count} lines" if last > count else None


def load_mutation(reports: Sequence[Path], snapshot: Snapshot, analyzed: Iterable[str],
                  local_root: Path) -> MutationData | None:
    if not reports:
        return None
    tree_paths, wanted = set(snapshot.paths), set(analyzed)
    root = normalize(str(local_root))
    data = MutationData([str(p) for p in reports], {})
    merged: dict[str, dict[tuple, Mutant]] = {}
    unmatched: set[str] = set()
    for report_path in reports:
        report = parse_mutation_report(report_path)
        sources = [report.project_root] if report.project_root else []
        mapping, missing = map_report_paths(report.files, sources, tree_paths, root)
        unmatched.update(missing)
        for name, path in mapping.items():
            if path not in wanted:
                continue
            entry = report.files[name]
            reason = stale_reason(entry, snapshot.read(path))
            if reason:
                data.stale.setdefault(path, reason)
                continue
            # The same mutant in several reports (e.g. separate test projects) counts as detected if any run detected it.
            slots = merged.setdefault(path, {})
            for mutant in entry.mutants:
                known = slots.get(mutant.key)
                if known is None or _rank(mutant.status) > _rank(known.status):
                    slots[mutant.key] = mutant
    data.files = {path: sorted(slots.values(), key=lambda m: m.key) for path, slots in sorted(merged.items())}
    data.stale = {path: reason for path, reason in sorted(data.stale.items()) if path not in data.files}
    data.unmatched = sorted(unmatched)
    return data


def _score(mutants: Iterable[Mutant]) -> MutationScore:
    statuses = [m.status for m in mutants]
    detected = sum(s in DETECTED for s in statuses)
    valid = detected + sum(s in UNDETECTED for s in statuses)
    return MutationScore(detected, valid, None if valid else NO_VALID_MUTANTS)


def mutation_scores(file: FileModel, data: MutationData | None) -> tuple[MutationScore, dict[str, MutationScore]]:
    """(file score, qualname -> score). A function owns the mutants on its body lines, not those of nested functions."""
    if data is None:
        note = NO_MUTATION
    elif file.path in data.stale:
        note = f"mutation report does not match this revision: {data.stale[file.path]}"
    elif file.path not in data.files:
        note = NOT_IN_REPORT
    else:
        mutants = data.files[file.path]
        scores = {}
        for fn in file.functions:
            lines = own_lines(fn, file.functions)
            scores[fn.qualname] = _score(m for m in mutants if m.line in lines)
        return _score(mutants), scores
    missing = MutationScore(note=note)
    return missing, {fn.qualname: missing for fn in file.functions}
