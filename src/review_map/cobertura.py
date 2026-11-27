"""Cobertura XML reader shared by all languages. It only reads the given reports; it never runs tests.

Report file names are mapped onto repository paths by inferring the checkout root of the machine
that produced the report (the local clone or a CI agent): the root under which most report entries
name an existing repository file wins. Entries that do not map to exactly one file are left out.
"""

from __future__ import annotations

import posixpath
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree.ElementTree import ParseError

import defusedxml.ElementTree as SafeElementTree
from defusedxml import DefusedXmlException

from review_map.gitio import Snapshot

_ABSOLUTE = re.compile(r"^(/|[A-Za-z]:/)")


class CoverageError(ValueError):
    pass


@dataclass(frozen=True)
class LineCoverage:
    valid: frozenset[int]  # executable lines listed in the report
    covered: frozenset[int]  # lines with hits > 0


@dataclass
class CoverageData:
    reports: list[str]
    files: dict[str, LineCoverage]  # repository path -> line coverage
    stale: dict[str, str] = field(default_factory=dict)  # repository path -> why the report does not fit it
    unmatched: list[str] = field(default_factory=list)  # report entries not found in the revision


@dataclass
class CoberturaReport:
    sources: list[str]
    classes: dict[str, dict[int, int]]  # normalized file name as written in the report -> line -> hits


def normalize(path: str) -> str:
    path = path.strip().replace("\\", "/")
    return posixpath.normpath(path) if path else path


def parse_cobertura(path: Path) -> CoberturaReport:
    try:
        root = SafeElementTree.parse(path).getroot()
    except OSError as exc:
        raise CoverageError(f"cannot read coverage report {path}: {exc.strerror or exc}") from None
    except (ParseError, DefusedXmlException) as exc:
        raise CoverageError(f"invalid coverage XML {path}: {exc}") from None
    if root.tag != "coverage":
        raise CoverageError(f"{path} is not a Cobertura report (root element <{root.tag}>)")

    sources = [normalize(s.text) for s in root.iter("source") if s.text and s.text.strip()]
    classes: dict[str, dict[int, int]] = {}
    for cls in root.iter("class"):
        filename = cls.get("filename")
        if not filename:
            continue
        lines = classes.setdefault(normalize(filename), {})
        for line in cls.iter("line"):  # class-level and method-level entries may repeat a line
            number, hits = _number(line.get("number")), _number(line.get("hits"))
            if number is None or hits is None:
                raise CoverageError(f"{path}: invalid <line> entry for {filename}")
            if number > 0:
                lines[number] = max(lines.get(number, 0), hits)
    return CoberturaReport(sources, classes)


def _number(value: str | None) -> int | None:
    try:
        return int(float(value)) if value is not None else None
    except (ValueError, OverflowError):
        return None


def _candidates(name: str, sources: Sequence[str]) -> list[str]:
    if _ABSOLUTE.match(name) or not sources:
        return [name]
    return [normalize(posixpath.join(source, name)) for source in sources]


def _splits(candidate: str, tree_paths: set[str]) -> Iterable[tuple[str, str]]:
    """(root, repository path) pairs such that candidate == root/path."""
    parts = candidate.split("/")
    for k in range(1, len(parts) + 1):
        tail = "/".join(parts[-k:])
        if tail in tree_paths:
            yield "/".join(parts[:-k]), tail


def map_report_paths(names: Iterable[str], sources: Sequence[str], tree_paths: set[str],
                     local_root: str) -> tuple[dict[str, str], list[str]]:
    """Map file names as written in a report (relative to one of ``sources`` or absolute) onto repository paths.

    Returns (report file name -> repository path, unmatched report file names)."""
    splits = {name: {pair for cand in _candidates(name, sources) for pair in _splits(cand, tree_paths)}
              for name in names}
    votes = Counter(root for pairs in splits.values() for root in {r for r, _ in pairs})
    if not votes:
        return {}, sorted(splits)
    local = local_root.casefold()
    best = max(votes, key=lambda r: (votes[r], r.casefold() == local, -len(r), r))
    mapping, unmatched = {}, []
    for name, pairs in sorted(splits.items()):
        targets = {path for root, path in pairs if root == best}
        if len(targets) == 1:
            mapping[name] = targets.pop()
        else:
            unmatched.append(name)
    return mapping, unmatched


def stale_reason(lines: Iterable[int], content: bytes) -> str | None:
    """Detect a report produced from different file contents: no blank line is ever executable."""
    text = content.split(b"\n")
    count = len(text) - 1 if content.endswith(b"\n") or not content else len(text)
    for number in sorted(lines):
        if number > count:
            return f"report lists line {number}, file has {count} lines"
        if not text[number - 1].strip():
            return f"report lists blank line {number} as executable"
    return None


def load_coverage(reports: Sequence[Path], snapshot: Snapshot, analyzed: Iterable[str],
                  local_root: Path) -> CoverageData | None:
    if not reports:
        return None
    tree_paths = set(snapshot.paths)
    root = normalize(str(local_root))
    hits: dict[str, dict[int, int]] = {}
    unmatched: list[str] = []
    for report_path in reports:
        report = parse_cobertura(report_path)
        mapping, missing = map_report_paths(report.classes, report.sources, tree_paths, root)
        unmatched.extend(missing)
        for name, path in mapping.items():
            merged = hits.setdefault(path, {})
            for number, count in report.classes[name].items():
                merged[number] = merged.get(number, 0) + count

    data = CoverageData([str(p) for p in reports], {}, {}, sorted(set(unmatched)))
    for path in sorted(set(analyzed) & set(hits)):
        reason = stale_reason(hits[path], snapshot.read(path))
        if reason:
            data.stale[path] = reason
        else:
            lines = hits[path]
            data.files[path] = LineCoverage(frozenset(lines), frozenset(n for n, c in lines.items() if c > 0))
    return data
