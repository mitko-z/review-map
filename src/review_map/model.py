"""Language-agnostic code model produced by language adapters."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Function:
    qualname: str  # unique within its file, e.g. "Cart.total" or "outer.inner#2"
    start_line: int
    end_line: int
    body_start_line: int  # first line that counts for coverage (skips signature and decorators)
    fingerprint: str  # changes iff the code changed; formatting and comments are ignored
    complexity: int | None = None


@dataclass(frozen=True)
class Import:
    line: int
    text: str
    target: str | None  # repository path of the internal file it resolves to; None if external


@dataclass
class FileModel:
    path: str
    language: str
    module: str  # hierarchical module key, "/"-separated ("" is the repository root)
    module_name: str  # display name, e.g. a dotted package name
    line_count: int
    functions: list[Function] = field(default_factory=list)
    imports: list[Import] = field(default_factory=list)
    error: str | None = None

    @property
    def module_key(self) -> str:
        return f"{self.language}:{self.module}"


@dataclass
class CodeModel:
    commit: str
    files: dict[str, FileModel]

    def file_edges(self) -> dict[tuple[str, str], list[Import]]:
        """Internal dependencies as (importing file, imported file) -> import statements."""
        edges: dict[tuple[str, str], list[Import]] = {}
        for path, model in self.files.items():
            for imp in model.imports:
                if imp.target and imp.target != path and imp.target in self.files:
                    edges.setdefault((path, imp.target), []).append(imp)
        return edges
