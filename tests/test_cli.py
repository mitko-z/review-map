from pathlib import Path

from review_map.cli import build_parser


def test_defaults_match_documented_usage():
    args = build_parser().parse_args([])
    assert args.base == "main"
    assert args.head == "HEAD"
    assert args.out == Path("review-map.html")
    assert args.coverage == []
    assert args.config is None


def test_coverage_accepts_multiple_paths_and_repeats():
    args = build_parser().parse_args(["--coverage", "a.xml", "b.xml", "--coverage", "c.xml"])
    assert args.coverage == [Path("a.xml"), Path("b.xml"), Path("c.xml")]
