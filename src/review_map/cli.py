"""Command line entry point."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from review_map import __version__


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
    parser.add_argument("--config", type=Path, default=None, help="review-map.json configuration file")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    print(f"review-map: {args.head} vs {args.base}: analysis pipeline not implemented yet", file=sys.stderr)
    return 2
