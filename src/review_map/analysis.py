"""Builds the code model of a revision by dispatching its files to language adapters."""

from __future__ import annotations

import fnmatch
from collections.abc import Iterable, Sequence

from review_map.adapters.base import LanguageAdapter
from review_map.gitio import Snapshot
from review_map.model import CodeModel


def is_excluded(path: str, exclude: Sequence[str]) -> bool:
    return any(fnmatch.fnmatchcase(path, pattern) for pattern in exclude)


def partition(paths: Iterable[str], adapters: Sequence[LanguageAdapter],
              exclude: Sequence[str] = ()) -> dict[str, list[str]]:
    """Assign each path to the first adapter that claims it; unclaimed paths are dropped."""
    groups: dict[str, list[str]] = {adapter.name: [] for adapter in adapters}
    for path in paths:
        if is_excluded(path, exclude):
            continue
        for adapter in adapters:
            if adapter.claims(path):
                groups[adapter.name].append(path)
                break
    return groups


def build_model(snapshot: Snapshot, adapters: Sequence[LanguageAdapter], exclude: Sequence[str] = ()) -> CodeModel:
    groups = partition(snapshot.paths, adapters, exclude)
    files = {}
    for adapter in adapters:
        paths = groups[adapter.name]
        if paths:
            snapshot.prefetch(paths)
            files.update(adapter.analyze(snapshot, paths))
    return CodeModel(snapshot.commit, dict(sorted(files.items())))
