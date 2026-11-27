import pytest

from review_map.cobertura import (CoverageError, LineCoverage, load_coverage, map_report_paths, parse_cobertura,
                                  stale_reason)
from review_map.gitio import load_revisions


def cobertura(sources, classes, methods=None):
    source_xml = "".join(f"<source>{s}</source>" for s in sources)
    method_xml = "".join(f'<method name="m"><lines><line number="{n}" hits="{h}"/></lines></method>'
                         for n, h in (methods or {}).items())
    class_xml = "".join(
        f'<class name="c" filename="{name}"><methods>{method_xml}</methods><lines>'
        + "".join(f'<line number="{n}" hits="{h}"/>' for n, h in lines.items())
        + "</lines></class>" for name, lines in classes.items())
    return ('<?xml version="1.0" ?><coverage version="7.0"><sources>' + source_xml
            + '</sources><packages><package name="p"><classes>' + class_xml + "</classes></package></packages></coverage>")


def write(tmp_path, xml, name="coverage.xml"):
    path = tmp_path / name
    path.write_text(xml, encoding="utf-8")
    return path


def test_ci_checkout_root_is_inferred_for_relative_file_names(tmp_path):
    report = parse_cobertura(write(tmp_path, cobertura(["/home/ci/work/repo/src"], {
        "pkg/a.py": {1: 1}, "pkg/b.py": {1: 0}, "pkg/gone.py": {1: 1}})))
    tree = {"src/pkg/a.py", "src/pkg/b.py", "gone.py"}
    mapping, unmatched = map_report_paths(report.classes, report.sources, tree, "C:/local/clone")
    assert mapping == {"pkg/a.py": "src/pkg/a.py", "pkg/b.py": "src/pkg/b.py"}
    assert unmatched == ["pkg/gone.py"]


def test_absolute_windows_file_names_and_method_level_duplicates(tmp_path):
    report = parse_cobertura(write(tmp_path, cobertura(
        ["D:\\a\\1\\s\\"], {"D:\\a\\1\\s\\Lib\\Calc.cs": {3: 2, 4: 0}}, methods={3: 2})))
    assert report.classes == {"D:/a/1/s/Lib/Calc.cs": {3: 2, 4: 0}}
    assert map_report_paths(report.classes, report.sources, {"Lib/Calc.cs"}, "C:/x") == (
        {"D:/a/1/s/Lib/Calc.cs": "Lib/Calc.cs"}, [])


def test_ambiguous_entries_are_not_guessed(tmp_path):
    report = parse_cobertura(write(tmp_path, cobertura(["/r/src", "/r/tests"], {"conftest.py": {1: 1}, "app.py": {1: 1}})))
    mapping, unmatched = map_report_paths(report.classes, report.sources,
                                          {"src/conftest.py", "tests/conftest.py", "src/app.py"}, "/r")
    assert mapping == {"app.py": "src/app.py"} and unmatched == ["conftest.py"]


@pytest.mark.parametrize("xml, message", [
    ("<coverage><oops", "invalid coverage XML"),
    ("<report/>", "not a Cobertura report"),
    ('<?xml version="1.0"?><!DOCTYPE c [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;">]><coverage>&b;</coverage>',
     "invalid coverage XML"),
    ('<coverage><packages><package><classes><class filename="a.py"><lines><line number="x" hits="1"/>'
     "</lines></class></classes></package></packages></coverage>", "invalid <line> entry"),
])
def test_bad_reports_are_rejected(tmp_path, xml, message):
    with pytest.raises(CoverageError, match=message):
        parse_cobertura(write(tmp_path, xml))


def test_missing_report_is_an_error(tmp_path):
    with pytest.raises(CoverageError, match="cannot read coverage report"):
        parse_cobertura(tmp_path / "nope.xml")


def test_stale_reports_are_detected():
    content = b"def f():\n\n    return 1\n"
    assert stale_reason([1, 3], content) is None
    assert stale_reason([2], content) == "report lists blank line 2 as executable"
    assert stale_reason([4], content) == "report lists line 4, file has 3 lines"


def test_load_coverage_merges_reports_and_checks_against_the_revision(git_repo, tmp_path):
    git_repo.write("pkg/a.py", "def f(x):\n    if x:\n        return 1\n    return 2\n")
    git_repo.write("pkg/b.py", "import os\n\nX = 1\n")
    git_repo.commit("init")
    revs = load_revisions(git_repo.path, "main", "HEAD")
    root = str(git_repo.path)
    unit = write(tmp_path, cobertura([root], {"pkg/a.py": {1: 1, 2: 1, 3: 0, 4: 1}, "pkg/b.py": {1: 1, 2: 1},
                                              "site-packages/x.py": {1: 1}}), "unit.xml")
    integration = write(tmp_path, cobertura([root], {"pkg/a.py": {3: 4}}), "integration.xml")
    data = load_coverage([unit, integration], revs.head, ["pkg/a.py", "pkg/b.py"], git_repo.path)
    assert data.files == {"pkg/a.py": LineCoverage(frozenset({1, 2, 3, 4}), frozenset({1, 2, 3, 4}))}
    assert data.stale == {"pkg/b.py": "report lists blank line 2 as executable"}
    assert data.unmatched == ["site-packages/x.py"]
    assert load_coverage([], revs.head, [], git_repo.path) is None
