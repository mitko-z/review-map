"""Command line entry point."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from review_map import __version__
from review_map.cobertura import CoverageError
from review_map.config import ConfigError, load_config
from review_map.gitio import GitError
from review_map.mutation import MutationError
from review_map.pipeline import run_analysis
from review_map.report import build_report, render_html


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="review-map",
        description="Compare a git branch against its base and write a self-contained HTML review map.",
    )
    parser.add_argument("--repo", type=Path, default=None,
                        help="path inside the git repository to analyze (default: current directory)")
    parser.add_argument("--base", default="main", help="base branch or commit (default: main)")
    parser.add_argument("--head", default="HEAD", help="head branch or commit (default: HEAD)")
    parser.add_argument("--out", type=Path, default=Path("review-map.html"),
                        help="output HTML file (default: review-map.html)")
    parser.add_argument("--coverage", nargs="+", action="extend", type=Path, default=[], metavar="PATH",
                        help="Cobertura XML coverage report(s) produced for the head commit")
    parser.add_argument("--base-coverage", nargs="+", action="extend", type=Path, default=[], metavar="PATH",
                        help="Cobertura XML coverage report(s) produced for the merge-base commit")
    parser.add_argument("--mutation", nargs="+", action="extend", type=Path, default=[], metavar="PATH",
                        help="optional mutation-testing-elements JSON report(s) (e.g. Stryker) for the head commit")
    parser.add_argument("--base-mutation", nargs="+", action="extend", type=Path, default=[], metavar="PATH",
                        help="optional mutation-testing-elements JSON report(s) for the merge-base commit")
    parser.add_argument("--config", type=Path, default=None, help="review-map.json configuration file")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def _summary_lines(report: dict) -> list[str]:
    meta, s = report["meta"], report["summary"]
    f, fn, e, v = s["files"], s["functions"], s["edges"], s["violations"]
    crap_label = f"CRAP > {meta['crapThreshold']:g}"
    lines = [
        f"review-map: {meta['head']['ref']} vs {meta['base']['ref']} (merge-base {meta['mergeBase'][:10]})",
        f"  files         +{f['added']} ~{f['modified']} -{f['removed']}, {f['renamed']} renamed, {f['unchanged']} unchanged",
        f"  functions     +{fn['added']} ~{fn['modified']} -{fn['removed']}",
        f"  dependencies  +{e['added']} -{e['removed']}",
        f"  layering      {v['introduced']} introduced, {v['worsened']} worsened, "
        f"{v['pre-existing']} pre-existing, {v['resolved']} resolved",
        f"  {crap_label:<14}{s['crapProblems']} function(s) in changed code; "
        f"{s['worseFunctions']} function(s) got worse",
    ]
    for lang in report["availability"]:
        details = {m["name"]: m["detail"] for m in lang["metrics"]}
        if "coverage (head)" in details:
            lines.append(f"  coverage      {lang['language']}: head {details['coverage (head)']}; "
                         f"merge-base {details['coverage (merge-base)']}")
            lines.append(f"  mutation      {lang['language']}: head {details['mutation (head)']}; "
                         f"merge-base {details['mutation (merge-base)']}")
        else:
            lines.append(f"  adapter       {lang['language']}: {details.get('adapter', 'unavailable')}")
    if s["unanalyzed"]:
        lines.append(f"  not analyzed  {s['unanalyzed']} changed file(s) without a language adapter or excluded")
    return lines


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        config = load_config(args.config)
        analysis = run_analysis(args.repo or Path.cwd(), args.base, args.head, config,
                                args.coverage, args.base_coverage, args.mutation, args.base_mutation)
        report = build_report(analysis)
        html = render_html(report)
    except (GitError, ConfigError, CoverageError, MutationError) as exc:
        print(f"review-map: error: {exc}", file=sys.stderr)
        return 2
    try:
        args.out.write_text(html, encoding="utf-8", newline="\n")
    except OSError as exc:
        print(f"review-map: error: cannot write {args.out}: {exc.strerror or exc}", file=sys.stderr)
        return 2
    for line in _summary_lines(report):
        print(line.encode("ascii", "replace").decode("ascii"))
    print(f"wrote {args.out}")
    return 0
