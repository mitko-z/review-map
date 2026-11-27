"""The interface every language adapter implements.

Adapters are registered under the ``review_map.adapters`` entry point group, so a new
language can be added by an installed package without touching the core.
"""

from __future__ import annotations

import fnmatch
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from importlib.metadata import entry_points
from pathlib import PurePosixPath
from typing import Protocol

from review_map.model import FileModel

ENTRY_POINT_GROUP = "review_map.adapters"

STRUCTURE = "structure"
DEPENDENCIES = "dependencies"
COMPLEXITY = "complexity"


@dataclass(frozen=True)
class Availability:
    available: bool
    detail: str  # tool and version when available, otherwise the reason it is not


class SourceTree(Protocol):
    """Read access to the files of one commit."""

    def blob_id(self, path: str) -> str: ...

    def read(self, path: str) -> bytes: ...


class LanguageAdapter(ABC):
    name: str = ""
    file_globs: tuple[str, ...] = ()

    def claims(self, path: str) -> bool:
        filename = PurePosixPath(path).name
        return any(fnmatch.fnmatchcase(filename, pattern) for pattern in self.file_globs)

    @abstractmethod
    def availability(self) -> dict[str, Availability]:
        """Availability of the STRUCTURE, DEPENDENCIES and COMPLEXITY metrics."""

    @abstractmethod
    def analyze(self, tree: SourceTree, paths: Sequence[str]) -> dict[str, FileModel]:
        """Model every file in ``paths``; imports may only resolve to files in ``paths``."""


@dataclass(frozen=True)
class AdapterFailure:
    name: str
    reason: str


def load_adapters() -> tuple[list[LanguageAdapter], list[AdapterFailure]]:
    adapters: dict[str, LanguageAdapter] = {}
    failures = []
    for ep in sorted(entry_points(group=ENTRY_POINT_GROUP), key=lambda e: e.name):
        if ep.name in adapters:
            continue
        try:
            adapters[ep.name] = ep.load()()
        except Exception as exc:  # a broken plugin must not abort the whole review
            failures.append(AdapterFailure(ep.name, f"{type(exc).__name__}: {exc}"))
    return list(adapters.values()), failures
