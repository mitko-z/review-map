"""Runs the analysis: revisions -> code models -> diff -> layering -> coverage and metrics."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from review_map.adapters.base import AdapterFailure, LanguageAdapter, load_adapters
from review_map.analysis import build_model, is_excluded
from review_map.cobertura import CoverageData, load_coverage
from review_map.config import Config
from review_map.diff import ADDED, MODIFIED, REMOVED, RENAMED, ModelDiff, diff_models
from review_map.gitio import Revisions, load_revisions
from review_map.layering import Violation, check_layering
from review_map.metrics import Metrics, function_metrics
from review_map.model import CodeModel
from review_map.mutation import MutationData, MutationScore, load_mutation, mutation_scores


@dataclass(frozen=True)
class Unanalyzed:
    path: str
    status: str
    reason: str
    old_path: str | None = None


@dataclass
class Analysis:
    revisions: Revisions
    config: Config
    adapters: list[LanguageAdapter]
    adapter_failures: list[AdapterFailure]
    base: CodeModel
    head: CodeModel
    diff: ModelDiff
    violations: list[Violation]
    coverage: CoverageData | None
    base_coverage: CoverageData | None
    base_metrics: dict[str, dict[str, Metrics]]  # merge-base path -> qualname -> metrics
    head_metrics: dict[str, dict[str, Metrics]]  # head path -> qualname -> metrics
    unanalyzed: list[Unanalyzed]  # changed files no adapter analyzed
    mutation: MutationData | None = None
    base_mutation: MutationData | None = None
    # path -> (file score, qualname -> score), for the merge-base and head revisions
    base_mutation_scores: dict[str, tuple[MutationScore, dict[str, MutationScore]]] = field(default_factory=dict)
    head_mutation_scores: dict[str, tuple[MutationScore, dict[str, MutationScore]]] = field(default_factory=dict)


def run_analysis(repo: Path, base_ref: str, head_ref: str, config: Config,
                 coverage: Sequence[Path] = (), base_coverage: Sequence[Path] = (),
                 mutation: Sequence[Path] = (), base_mutation: Sequence[Path] = ()) -> Analysis:
    revs = load_revisions(repo, base_ref, head_ref)
    adapters, failures = load_adapters()
    base = build_model(revs.base, adapters, config.exclude)
    head = build_model(revs.head, adapters, config.exclude)
    diff = diff_models(base, head, revs.renames, revs.base.tree, revs.head.tree)
    violations = check_layering(base, head, diff.base_paths, config)
    head_cov = load_coverage(coverage, revs.head, head.files, revs.root)
    base_cov = load_coverage(base_coverage, revs.base, base.files, revs.root)
    head_mut = load_mutation(mutation, revs.head, head.files, revs.root)
    base_mut = load_mutation(base_mutation, revs.base, base.files, revs.root)
    return Analysis(
        revs, config, adapters, failures, base, head, diff, violations, head_cov, base_cov,
        {path: function_metrics(model, base_cov) for path, model in base.files.items()},
        {path: function_metrics(model, head_cov) for path, model in head.files.items()},
        unanalyzed_changes(revs, base, head, config),
        head_mut, base_mut,
        {path: mutation_scores(model, base_mut) for path, model in base.files.items()},
        {path: mutation_scores(model, head_mut) for path, model in head.files.items()},
    )


def unanalyzed_changes(revs: Revisions, base: CodeModel, head: CodeModel, config: Config) -> list[Unanalyzed]:
    old_tree, new_tree = revs.base.tree, revs.head.tree
    analyzed = set(base.files) | set(head.files)
    previous = {new: old for old, new in revs.renames.items()}
    result = []
    for path in sorted(set(old_tree) | set(new_tree)):
        if path in analyzed or old_tree.get(path) == new_tree.get(path):
            continue
        if path in revs.renames and revs.renames[path] in new_tree and path not in new_tree:
            continue  # reported under its new path
        old_path = previous.get(path) if path not in old_tree else None
        if old_path is not None:
            status = RENAMED
        else:
            status = ADDED if path not in old_tree else REMOVED if path not in new_tree else MODIFIED
        reason = "excluded by config" if is_excluded(path, config.exclude) else "no language adapter for this file type"
        result.append(Unanalyzed(path, status, reason, old_path))
    return result
