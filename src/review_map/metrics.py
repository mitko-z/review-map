"""Per-function metrics: cyclomatic complexity, line coverage and CRAP."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from review_map.cobertura import CoverageData, LineCoverage
from review_map.model import FileModel, Function

NO_COVERAGE = "no coverage data"
NOT_IN_REPORT = "file not in coverage report"
NO_LINES = "no executable lines in coverage report"


def crap(complexity: float, coverage: float) -> float:
    """CRAP = complexity^2 * (1 - coverage)^3 + complexity, with coverage as a fraction in [0, 1]."""
    if not 0.0 <= coverage <= 1.0:
        raise ValueError(f"coverage must be within [0, 1], got {coverage}")
    if complexity < 0:
        raise ValueError(f"complexity must not be negative, got {complexity}")
    return complexity ** 2 * (1.0 - coverage) ** 3 + complexity


@dataclass(frozen=True)
class Metrics:
    complexity: int | None
    coverage: float | None  # fraction of the function's own executable lines that ran
    crap: float | None
    lines_covered: int | None = None
    lines_valid: int | None = None
    note: str | None = None  # why coverage (and therefore CRAP) is unavailable


def own_lines(fn: Function, functions: Sequence[Function]) -> set[int]:
    """Body lines of ``fn`` without the bodies of functions nested inside it."""
    lines = set(range(fn.body_start_line, fn.end_line + 1))
    for other in functions:
        if fn.start_line < other.start_line and other.end_line <= fn.end_line:
            lines.difference_update(range(other.body_start_line, other.end_line + 1))
    return lines


def file_coverage(path: str, coverage: CoverageData | None) -> tuple[LineCoverage | None, str | None]:
    if coverage is None:
        return None, NO_COVERAGE
    if path in coverage.stale:
        return None, f"coverage report does not match this revision: {coverage.stale[path]}"
    if path not in coverage.files:
        return None, NOT_IN_REPORT
    return coverage.files[path], None


def function_metrics(file: FileModel, coverage: CoverageData | None) -> dict[str, Metrics]:
    lines, note = file_coverage(file.path, coverage)
    result = {}
    for fn in file.functions:
        if lines is None:
            result[fn.qualname] = Metrics(fn.complexity, None, None, note=note)
            continue
        own = own_lines(fn, file.functions)
        valid, covered = len(own & lines.valid), len(own & lines.covered)
        if not valid:
            result[fn.qualname] = Metrics(fn.complexity, None, None, note=NO_LINES)
            continue
        ratio = covered / valid
        score = crap(fn.complexity, ratio) if fn.complexity is not None else None
        result[fn.qualname] = Metrics(fn.complexity, ratio, score, covered, valid)
    return result
