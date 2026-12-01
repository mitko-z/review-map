"""Mutation-testing input: mutation-testing-elements JSON reports are read, never produced."""
import contextlib
import io
import json
import re

import pytest

from review_map.cli import main
from review_map.model import FileModel, Function
from review_map.mutation import NO_VALID_MUTANTS, MutationData, MutationError, Mutant, mutation_scores, parse_mutation_report


def extract(html):
    return json.loads(re.search(r'<script type="application/json" id="review-data">(.*?)</script>', html, re.S).group(1))


def mutant(line, status, mutator="ArithmeticOperator", column=5):
    return {"id": f"{line}-{mutator}-{status}", "mutatorName": mutator, "status": status,
            "location": {"start": {"line": line, "column": column}, "end": {"line": line, "column": column + 1}}}


def write(tmp_path, files, name="mutation.json", root=None):
    raw = {"schemaVersion": "1.0", "thresholds": {"high": 80, "low": 60}, "files": files}
    if root:
        raw["projectRoot"] = root
    path = tmp_path / name
    path.write_text(json.dumps(raw), encoding="utf-8")
    return path


def test_score_counts_detected_over_valid_and_attributes_mutants_to_the_innermost_function():
    outer = Function("outer", 1, 8, 2, "a", 1)
    inner = Function("outer.inner", 3, 5, 4, "b", 1)
    file = FileModel("a.py", "python", "", "a", 10, [outer, inner])
    statuses = [(2, "Killed"), (2, "Timeout"), (2, "Survived"), (6, "NoCoverage"), (7, "CompileError"),
                (7, "RuntimeError"), (7, "Ignored"), (7, "Pending"), (4, "Killed"), (9, "Survived")]
    mutants = [Mutant(line, 1, f"m{i}", None, status) for i, (line, status) in enumerate(statuses)]
    file_score, scores = mutation_scores(file, MutationData(["r.json"], {"a.py": mutants}))
    # Killed + Timeout are detected; Survived + NoCoverage are not; the other statuses do not count at all.
    assert (file_score.detected, file_score.valid, file_score.score) == (3, 6, 0.5)
    assert (scores["outer"].detected, scores["outer"].valid, scores["outer"].score) == (2, 4, 0.5)
    assert (scores["outer.inner"].detected, scores["outer.inner"].valid) == (1, 1)


def test_function_without_valid_mutants_has_no_score():
    file = FileModel("a.py", "python", "", "a", 3, [Function("f", 1, 3, 2, "a", 1)])
    data = MutationData(["r.json"], {"a.py": [Mutant(2, 1, "m", None, "CompileError")]})
    _, scores = mutation_scores(file, data)
    assert (scores["f"].score, scores["f"].note) == (None, NO_VALID_MUTANTS)


@pytest.mark.parametrize("text, message", [
    ("{oops", "invalid mutation report JSON"),
    ('{"files": {}}', "not a mutation-testing-elements report"),
    ('{"schemaVersion": "3", "files": {}}', "not a mutation-testing-elements report"),
    ('{"schemaVersion": "2", "files": {"a.py": {"source": ""}}}', "has no mutants list"),
    ('{"schemaVersion": "2", "files": {"a.py": {"mutants": [{"status": "Killed"}]}}}', "lacks location"),
    ('{"schemaVersion": "2", "files": {"a.py": {"mutants": [{"status": "Dead", "location": {"start": {"line": 1}}}]}}}',
     "unknown status"),
    ('{"schemaVersion": "2", "files": {"a.py": {"mutants": [{"status": "Killed", "location": {"start": {"line": 0}}}]}}}',
     "invalid location"),
])
def test_invalid_reports_are_rejected(tmp_path, text, message):
    path = tmp_path / "bad.json"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(MutationError, match=message):
        parse_mutation_report(path)


def run(shop, tmp_path, *mutation_args):
    out = tmp_path / "review-map.html"
    stdout = io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(io.StringIO()):
        code = main(["--repo", str(shop.repo.path), "--base", "main", "--head", "feature", "--out", str(out),
                     "--config", str(shop.config), *mutation_args])
    return code, stdout.getvalue(), out


def test_mutation_reports_are_mapped_merged_and_checked_for_staleness(py_shop, tmp_path):
    source = py_shop.repo.git("show", "feature:shop/services/orders.py")
    line = next(i for i, text in enumerate(source.splitlines(), 1) if text.startswith("def place(")) + 1
    # A CI report with absolute paths under projectRoot, plus a second report (relative paths) of another test run.
    first = write(tmp_path, {
        "/ci/build/shop/services/orders.py": {"language": "python", "source": source, "mutants": [
            mutant(line, "Killed", "A"), mutant(line, "Survived", "B"), mutant(line, "CompileError", "C"),
            mutant(line, "NoCoverage", "D")]},
        "/ci/build/shop/services/discounts.py": {"language": "python", "source": "an older version\n",
                                                 "mutants": [mutant(1, "Killed")]},
        "/ci/build/elsewhere/x.py": {"language": "python", "source": "", "mutants": []},
    }, name="first.json", root="/ci/build")
    second = write(tmp_path, {"shop/services/orders.py": {"language": "python", "source": source,
                                                          "mutants": [mutant(line, "Killed", "D")]}}, name="second.json")
    code, stdout, out = run(py_shop, tmp_path, "--mutation", str(first), str(second))
    assert code == 0
    data = extract(out.read_text(encoding="utf-8"))
    nodes = {n["id"]: n for n in data["nodes"]}

    # D was not covered in one run but killed in the other: detected. C does not count.
    place = nodes["fn:shop/services/orders.py::place"]
    assert place["after"]["mutation"] == {"score": 0.6667, "detected": 2, "valid": 3, "note": None}
    assert place["before"]["mutation"]["note"] == "no mutation data"
    stale = nodes["f:shop/services/discounts.py"]["after"]["mutation"]
    assert stale["score"] is None and stale["note"].startswith("mutation report does not match this revision")
    assert nodes["f:shop/api/routes.py"]["after"]["mutation"]["note"] == "file not in mutation report"

    metrics = {m["name"]: m for m in data["availability"][0]["metrics"]}
    assert metrics["mutation (head)"]["available"]
    assert metrics["mutation (head)"]["detail"].startswith("1 of ") and "1 stale" in metrics["mutation (head)"]["detail"]
    assert metrics["mutation (merge-base)"] == {"name": "mutation (merge-base)", "available": False,
                                                "detail": "no mutation data"}
    assert data["meta"]["mutation"]["unmatched"] == ["/ci/build/elsewhere/x.py"]
    assert "  mutation      python: head 1 of " in stdout


def test_invalid_mutation_report_fails_the_run(py_shop, tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("[]", encoding="utf-8")
    assert run(py_shop, tmp_path, "--mutation", str(bad))[0] == 2
