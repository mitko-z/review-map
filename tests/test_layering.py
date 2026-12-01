import posixpath

import pytest

from review_map.config import Config, Layer, parse_config
from review_map.layering import (CYCLE, INTRODUCED, LAYER, PRE_EXISTING, RESOLVED, WORSENED, check_layering,
                                 strongly_connected)
from review_map.model import CodeModel, FileModel, Import


def code(files):
    """files: path -> imported paths."""
    models = {}
    for path, targets in files.items():
        module = posixpath.dirname(path)
        imports = [Import(n + 1, f"import {t}", t) for n, t in enumerate(targets)]
        models[path] = FileModel(path, "python", module, module.replace("/", "."), 10, [], imports)
    return CodeModel("c", models)


LAYERED = {
    "shop/api/routes.py": ["shop/services/orders.py"],
    "shop/services/orders.py": ["shop/db/repo.py"],
    "shop/db/repo.py": [],
}


def check(base, head, config=Config(), base_paths=None):
    base_model, head_model = code(base), code(head)
    return check_layering(base_model, head_model, base_paths or {p: p for p in base_model.files}, config)


def with_imports(files, **extra):
    result = {path: list(targets) for path, targets in files.items()}
    for path, targets in extra.items():
        result.setdefault(path.replace("__", "/") + ".py", []).extend(targets)
    return result


def test_strongly_connected_components_without_recursion_limit():
    assert strongly_connected({"a": ["b"], "b": ["a", "c"], "c": []}) == [["c"], ["a", "b"]]
    ring = {str(i): [str((i + 1) % 20000)] for i in range(20000)}
    assert len(strongly_connected(ring)) == 1


def test_branch_closing_a_cycle_between_sibling_packages_is_introduced():
    head = with_imports(LAYERED, shop__db__repo=["shop/api/routes.py"])
    [violation] = check(LAYERED, head)
    assert (violation.kind, violation.state, violation.scope) == (CYCLE, INTRODUCED, "shop")
    assert violation.members == ["shop/api", "shop/db", "shop/services"]
    assert [(e.source, e.target) for e in violation.evidence if e.new] == [("shop/db/repo.py", "shop/api/routes.py")]
    assert len(violation.evidence) == 3


def test_pre_existing_cycle_is_reported_but_not_as_introduced():
    files = {"pkg/a.py": ["pkg/b.py"], "pkg/b.py": ["pkg/a.py"]}
    [violation] = check(files, files)
    assert (violation.state, violation.scope, violation.members) == (PRE_EXISTING, "pkg", ["pkg/a.py", "pkg/b.py"])
    assert not any(e.new for e in violation.evidence)


def test_more_dependencies_inside_an_existing_cycle_worsen_it():
    base = {"x/a/one.py": ["x/b/one.py"], "x/b/one.py": ["x/a/one.py"], "x/b/two.py": []}
    head = with_imports(base, x__a__one=["x/b/two.py"])
    [violation] = check(base, head)
    assert violation.state == WORSENED
    assert [(e.target, e.new) for e in violation.evidence if e.source == "x/a/one.py"] == [
        ("x/b/one.py", False), ("x/b/two.py", True)]


def test_growing_an_existing_cycle_is_introduced():
    base = {"x/a/m.py": ["x/b/m.py"], "x/b/m.py": ["x/a/m.py"], "x/c/m.py": []}
    head = with_imports(base, x__b__m=["x/c/m.py"], x__c__m=["x/a/m.py"])
    [violation] = check(base, head)
    assert (violation.state, violation.members) == (INTRODUCED, ["x/a", "x/b", "x/c"])


def test_removed_cycle_is_reported_as_resolved():
    base = with_imports(LAYERED, shop__db__repo=["shop/api/routes.py"])
    [violation] = check(base, LAYERED)
    assert (violation.state, violation.members) == (RESOLVED, ["shop/api", "shop/db", "shop/services"])


def test_files_in_a_package_and_its_subpackages_are_siblings():
    head = {"shop/config.py": ["shop/api/routes.py"], "shop/api/routes.py": ["shop/config.py"]}
    [violation] = check({}, head)
    assert (violation.scope, violation.members) == ("shop", ["shop/api", "shop/config.py"])
    assert violation.title == "Dependency cycle between api, config.py in shop"


def test_moving_a_file_into_another_package_can_introduce_a_cycle():
    base = {**LAYERED, "shop/api/helper.py": ["shop/api/routes.py"]}
    head = {**with_imports(LAYERED, shop__db__repo=["shop/db/helper.py"]), "shop/db/helper.py": ["shop/api/routes.py"]}
    renames = {p: p for p in base} | {"shop/api/helper.py": "shop/db/helper.py"}
    [violation] = check(base, head, base_paths=renames)
    assert violation.state == INTRODUCED
    assert ("shop/db/helper.py", "shop/api/routes.py", True) in [(e.source, e.target, e.new) for e in violation.evidence]


LAYERS = parse_config({"layers": [
    {"name": "api", "paths": ["shop/api/*"]},
    {"name": "services", "paths": ["shop/services/*"]},
    {"name": "db", "paths": ["shop/db/*"]},
]})


def test_configured_layers_flag_upward_dependencies_and_keep_pre_existing_ones_apart():
    base = {**LAYERED, "shop/services/audit.py": ["shop/api/routes.py"]}
    head = with_imports(base, shop__db__repo=["shop/api/routes.py"])
    layer = {(v.members[0], v.members[1]): v for v in check(base, head, LAYERS) if v.kind == LAYER}
    assert layer.keys() == {("db", "api"), ("services", "api")}
    assert layer["db", "api"].state == INTRODUCED
    assert layer["services", "api"].state == PRE_EXISTING
    assert layer["db", "api"].title == "Layer 'db' depends on 'api' (allowed: only lower layers)"


def test_adjacent_rule_and_allow_list():
    head = {"shop/api/routes.py": ["shop/db/repo.py"], "shop/db/repo.py": [], "shop/other.py": ["shop/api/routes.py"]}
    adjacent = Config(layers=LAYERS.layers, layer_rule="adjacent")
    [violation] = [v for v in check({}, head, adjacent) if v.kind == LAYER]
    assert violation.members == ["api", "db"] and violation.state == INTRODUCED
    allowed = Config(layers=LAYERS.layers, layer_rule="adjacent", allow=frozenset({("api", "db")}))
    assert [v for v in check({}, head, allowed) if v.kind == LAYER] == []


def test_layer_assignment_uses_first_matching_layer():
    config = Config(layers=(Layer("core", ("lib/core/*",)), Layer("lib", ("lib/*",))))
    head = {"lib/util.py": ["lib/core/base.py"], "lib/core/base.py": ["lib/util.py"]}
    found = sorted((v.kind, v.members) for v in check({}, head, config))
    assert found == [(CYCLE, ["lib/core", "lib/util.py"]), (LAYER, ["lib", "core"])]


@pytest.mark.parametrize("state_files", [LAYERED])
def test_acyclic_code_has_no_violations(state_files):
    assert check(state_files, state_files) == []
