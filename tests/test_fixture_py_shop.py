"""End-to-end detection on the py_shop fixture repository (tests/fixtures/py_shop, built by conftest.py).

main: layers api -> services -> db -> util (review-map.json), plus problems that already exist there: an upward
import util -> services, an import cycle between shop/db/models.py and shop/db/repo.py, and the complex untested
function money.parse_amount.
feature: shop/db/repo.py imports shop.api (a new cycle and an upward layer dependency), the complex untested
function discounts.compute_discount is added, the tested function orders.place gets more complex, orders.cancel
and shop/util/legacy.py are removed. Coverage is real: the fixture's own tests run under coverage.py on each branch.
"""
import contextlib
import io
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from review_map.cli import main


def extract(html):
    return json.loads(re.search(r'<script type="application/json" id="review-data">(.*?)</script>', html, re.S).group(1))


def cli_args(shop, out):
    return ["--base", "main", "--head", "feature", "--out", str(out), "--config", str(shop.config),
            "--coverage", str(shop.coverage), "--base-coverage", str(shop.base_coverage)]


@pytest.fixture(scope="module")
def report(py_shop, tmp_path_factory):
    out = tmp_path_factory.mktemp("report") / "review-map.html"
    status = py_shop.repo.git("status", "--porcelain", "--ignored")
    stdout = io.StringIO()
    with contextlib.redirect_stdout(stdout):
        code = main(["--repo", str(py_shop.repo.path), *cli_args(py_shop, out)])
    data = extract(out.read_text(encoding="utf-8"))
    return SimpleNamespace(code=code, stdout=stdout.getvalue(), status=status, data=data,
                           nodes={n["id"]: n for n in data["nodes"]},
                           edges={(e["s"], e["t"]): e for e in data["edges"]})


def violations(report, **match):
    return [v for v in report.data["violations"] if all(v[k] == value for k, value in match.items())]


def test_run_succeeds_and_leaves_the_repository_untouched(report, py_shop):
    assert report.code == 0
    assert "layering      2 introduced, 0 worsened, 2 pre-existing, 0 resolved" in report.stdout
    assert py_shop.repo.git("status", "--porcelain", "--ignored") == report.status
    assert py_shop.repo.git("symbolic-ref", "HEAD").strip() == "refs/heads/feature"


def test_db_importing_api_is_an_introduced_cycle_and_layer_violation(report):
    [cycle] = violations(report, kind="cycle", state="introduced")
    assert cycle["members"] == ["shop/api", "shop/db", "shop/services"]
    assert cycle["title"] == "Dependency cycle between api, db, services in shop"
    # Both imports added by the branch inside the cycle are new evidence: db -> api and the new api -> services import.
    assert [(e["s"], e["t"]) for e in cycle["evidence"] if e["new"]] == [
        ("f:shop/api/routes.py", "f:shop/services/discounts.py"), ("f:shop/db/repo.py", "f:shop/api/routes.py")]

    [layer] = violations(report, kind="layer", state="introduced")
    assert layer["members"] == ["db", "api"]
    assert layer["title"] == "Layer 'db' depends on 'api' (allowed: only lower layers)"
    assert [(e["s"], e["t"], e["new"], e["imports"]) for e in layer["evidence"]] == [
        ("f:shop/db/repo.py", "f:shop/api/routes.py", True, [[1, "from shop.api import routes"]])]

    edge = report.edges[("f:shop/db/repo.py", "f:shop/api/routes.py")]
    assert (edge["status"], edge["violation"]) == ("added", "introduced")
    problems = report.nodes["f:shop/db/repo.py"]["problems"]
    # repo.py is also part of the pre-existing models <-> repo cycle, which keeps its own severity.
    assert sorted((p["kind"], p["severity"]) for p in problems) == [
        ("cycle", "pre-existing"), ("cycle", "problem"), ("layer", "problem")]


def test_pre_existing_violations_are_not_reported_as_introduced(report):
    pre = sorted((v["kind"], v["members"]) for v in violations(report, state="pre-existing"))
    # repo.py is modified on the branch, but the imports forming the shop/db cycle are not.
    assert pre == [("cycle", ["shop/db/models.py", "shop/db/repo.py"]), ("layer", ["util", "services"])]
    assert report.edges[("f:shop/util/money.py", "f:shop/services/pricing.py")]["violation"] == "pre-existing"
    assert report.edges[("f:shop/db/models.py", "f:shop/db/repo.py")]["violation"] == "pre-existing"
    for path in ("shop/util/money.py", "shop/db/models.py"):
        assert {p["severity"] for p in report.nodes["f:" + path]["problems"]} == {"pre-existing"}
    assert report.data["summary"]["violations"] == {"introduced": 2, "worsened": 0, "pre-existing": 2, "resolved": 0}


def test_new_complex_untested_function_is_flagged_by_crap(report):
    fn = report.nodes["fn:shop/services/discounts.py::compute_discount"]
    after = fn["after"]
    assert (fn["status"], fn["before"], report.nodes["f:shop/services/discounts.py"]["status"]) == ("added", None, "added")
    assert after["complexity"] >= 10
    assert (after["coverage"], after["covered"]) == (0.0, 0) and after["valid"] > 0
    assert after["crap"] == after["complexity"] ** 2 + after["complexity"]  # CRAP at 0% coverage
    assert fn["problems"] == [{"kind": "crap", "severity": "problem", "text": f"CRAP {after['crap']:.1f} > 30"}]
    assert report.data["summary"]["crapProblems"] == 1


def test_tested_function_that_got_more_complex_is_marked_worse(report):
    place = report.nodes["fn:shop/services/orders.py::place"]
    before, after = place["before"], place["after"]
    assert (place["status"], place["worse"]) == ("modified", True)
    assert (before["complexity"], before["coverage"], before["crap"]) == (2, 1.0, 2.0)
    assert after["complexity"] > before["complexity"]
    assert 0 < after["coverage"] < 1 and after["crap"] > before["crap"]
    assert place["problems"] == []  # worse, but still below the CRAP threshold
    assert report.data["summary"]["worseFunctions"] == 1


def test_unchanged_complex_untested_function_is_only_a_pre_existing_problem(report):
    fn = report.nodes["fn:shop/util/money.py::parse_amount"]
    assert fn["status"] == "unchanged" and fn["after"]["coverage"] == 0.0 and fn["after"]["crap"] > 30
    assert [p["severity"] for p in fn["problems"]] == ["pre-existing"]


def test_removed_code_and_dependencies_are_reported(report):
    nodes, edges = report.nodes, report.edges
    assert nodes["fn:shop/services/orders.py::cancel"]["status"] == "removed"
    assert nodes["f:shop/util/legacy.py"]["status"] == "removed"
    assert nodes["fn:shop/util/legacy.py::old_discount"]["status"] == "removed"
    assert edges[("f:shop/api/routes.py", "f:shop/util/legacy.py")]["status"] == "removed"
    assert edges[("f:shop/api/routes.py", "f:shop/services/discounts.py")]["status"] == "added"


def test_coverage_is_available_for_both_revisions_and_mutation_is_not(report):
    [python] = report.data["availability"]
    metrics = {m["name"]: m for m in python["metrics"]}
    assert metrics["coverage (head)"]["available"] and metrics["coverage (merge-base)"]["available"]
    for row in ("mutation (head)", "mutation (merge-base)"):
        assert (metrics[row]["available"], metrics[row]["detail"]) == (False, "no mutation data")


def test_console_script_produces_the_same_report(py_shop, report, tmp_path):
    script = shutil.which("review-map", path=str(Path(sys.executable).parent))
    if script is None:
        pytest.skip("the review-map console script is not installed next to this interpreter")
    out = tmp_path / "cli.html"
    proc = subprocess.run([script, *cli_args(py_shop, out)], cwd=py_shop.repo.path, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    assert extract(out.read_text(encoding="utf-8")) == report.data
