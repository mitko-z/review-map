import html as html_lib
import json
import re

from review_map.cli import main
from review_map.report.render import csp_hash, embed_json


def extract(html):
    return json.loads(re.search(r'<script type="application/json" id="review-data">(.*?)</script>', html, re.S).group(1))


def make_branch(repo):
    repo.write("shop/__init__.py", "")
    repo.write("shop/api/__init__.py", "")
    repo.write("shop/api/routes.py", "from shop.services import orders\n\ndef get(x):\n    return orders.place(x)\n")
    repo.write("shop/services/__init__.py", "")
    repo.write("shop/services/orders.py",
               "from shop.db import repo\n\ndef place(x):\n    return repo.save(x)\n\ndef cancel(x):\n    return None\n")
    repo.write("shop/db/__init__.py", "")
    repo.write("shop/db/repo.py", "def save(x):\n    return x\n")
    repo.write("README.md", "shop\n")
    repo.commit("base")
    repo.git("checkout", "-q", "-b", "feature")
    repo.write("shop/db/repo.py", "from shop.api import routes\n\ndef save(x):\n    if x:\n        return routes.get(None)\n    return x\n")
    repo.write("shop/services/orders.py", "from shop.db import repo\n\ndef place(x):\n    return repo.save(x)\n")
    repo.write("README.md", "shop v2\n")
    repo.commit("feature")


def run(repo, tmp_path, *extra):
    out = tmp_path / "report.html"
    code = main(["--repo", str(repo.path), "--base", "main", "--head", "feature", "--out", str(out), *extra])
    return code, out


def test_cli_writes_a_report_with_the_branch_delta(git_repo, tmp_path, capsys):
    make_branch(git_repo)
    code, out = run(git_repo, tmp_path)
    assert code == 0
    assert "1 introduced" in capsys.readouterr().out
    data = extract(out.read_text(encoding="utf-8"))
    nodes = {n["id"]: n for n in data["nodes"]}

    [cycle] = data["violations"]
    assert (cycle["state"], cycle["members"]) == ("introduced", ["shop/api", "shop/db", "shop/services"])
    repo_file = nodes["f:shop/db/repo.py"]
    assert repo_file["status"] == "modified"
    assert [(p["kind"], p["severity"]) for p in repo_file["problems"]] == [("cycle", "problem")]
    edge = next(e for e in data["edges"] if (e["s"], e["t"]) == ("f:shop/db/repo.py", "f:shop/api/routes.py"))
    assert (edge["status"], edge["violation"], edge["imports"]) == ("added", "introduced", [[1, "from shop.api import routes"]])

    save = nodes["fn:shop/db/repo.py::save"]
    assert (save["status"], save["before"]["complexity"], save["after"]["complexity"], save["worse"]) == ("modified", 1, 2, True)
    assert save["after"]["crap"] is None and save["after"]["note"] == "no coverage data"
    assert nodes["fn:shop/services/orders.py::cancel"]["status"] == "removed"
    assert nodes["m:python:shop/db"]["status"] == "modified" and nodes["m:python:shop/api"]["status"] == "unchanged"

    assert data["unanalyzed"] == [{"path": "README.md", "status": "modified",
                                   "reason": "no language adapter for this file type", "oldPath": None}]
    metrics = {m["name"]: m for m in data["availability"][0]["metrics"]}
    assert metrics["complexity"]["available"] and not metrics["coverage (head)"]["available"]
    assert metrics["coverage (head)"]["detail"] == "no coverage data"
    assert metrics["mutation (head)"]["detail"] == "no mutation data"
    assert save["after"]["mutation"] == {"score": None, "detected": None, "valid": None, "note": "no mutation data"}
    assert git_repo.git("status", "--porcelain") == ""


def test_report_is_self_contained_deterministic_and_pinned_by_csp(git_repo, tmp_path):
    make_branch(git_repo)
    html = run(git_repo, tmp_path)[1].read_text(encoding="utf-8")
    assert re.search(r"<(link|img|iframe|object|embed)\b|<script[^>]*\bsrc=|\burl\(\s*['\"]?(?!#)", html) is None
    csp = html_lib.unescape(re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"', html).group(1))
    script = re.findall(r"<script>(.*?)</script>", html, re.S)[-1]
    style = re.search(r"<style>(.*?)</style>", html, re.S).group(1)
    assert f"script-src '{csp_hash(script)}'" in csp and f"style-src '{csp_hash(style)}'" in csp
    assert "default-src 'none'" in csp
    assert run(git_repo, tmp_path)[1].read_text(encoding="utf-8") == html


def test_report_opens_on_the_architecture_map_with_the_tree_as_second_view(git_repo, tmp_path):
    make_branch(git_repo)
    html = run(git_repo, tmp_path)[1].read_text(encoding="utf-8")
    assert '<body data-view="map">' in html
    assert re.search(r'<button id="tab-map"[^>]*aria-selected="true"', html)
    assert re.search(r'<button id="tab-tree"[^>]*aria-selected="false"', html)
    assert '<svg id="graph"' in html and 'id="map-panel" class="tree-only"' in html


def test_embedded_json_cannot_break_out_of_its_script_element():
    payload = {"x": "</script><script>alert(1)</script> & \u2028 \udcff"}
    text = embed_json(payload)
    assert not set(text) & set("<>&\u2028")
    assert json.loads(text) == payload


def test_user_errors_exit_with_code_2(git_repo, tmp_path, capsys):
    make_branch(git_repo)
    assert main(["--repo", str(git_repo.path), "--base", "nope", "--out", str(tmp_path / "x.html")]) == 2
    assert "cannot resolve 'nope'" in capsys.readouterr().err
    bad = tmp_path / "bad.json"
    bad.write_text('{"layers": 1}', encoding="utf-8")
    assert run(git_repo, tmp_path, "--config", str(bad))[0] == 2
    assert run(git_repo, tmp_path, "--coverage", str(tmp_path / "missing.xml"))[0] == 2
    assert "cannot read coverage report" in capsys.readouterr().err
    assert not (tmp_path / "x.html").exists()
