import pytest

from review_map.cobertura import CoverageData, LineCoverage
from review_map.metrics import NO_COVERAGE, NO_LINES, NOT_IN_REPORT, Metrics, crap, function_metrics, own_lines
from review_map.model import FileModel, Function


def test_crap_formula():
    assert crap(5, 0.0) == 30.0  # complexity^2 * (1 - 0)^3 + complexity
    assert crap(10, 0.5) == 22.5  # 100 * 0.125 + 10
    assert crap(1, 1.0) == 1.0  # fully covered code scores its complexity
    assert crap(4, 0.25) == pytest.approx(10.75)  # 16 * 0.421875 + 4
    for bad in (-0.1, 1.5):
        with pytest.raises(ValueError):
            crap(3, bad)
    with pytest.raises(ValueError):
        crap(-1, 0.5)


def test_own_lines_skip_signature_decorators_and_nested_bodies():
    outer = Function("outer", 2, 12, 4, "a")
    inner = Function("outer.inner", 6, 8, 7, "b")
    other = Function("other", 14, 15, 15, "c")
    assert own_lines(outer, [outer, inner, other]) == {4, 5, 6, 9, 10, 11, 12}


def test_function_metrics_for_each_availability_case():
    file = FileModel("m.py", "python", "", "(root)", 20, [
        Function("f", 1, 5, 2, "a", complexity=5),
        Function("g", 7, 9, 8, "b", complexity=None),
        Function("h", 11, 12, 12, "c", complexity=2),
    ])
    data = CoverageData(["r.xml"], {"m.py": LineCoverage(frozenset({1, 2, 3, 4, 5, 7, 8}), frozenset({1, 7, 8}))})
    metrics = function_metrics(file, data)
    assert metrics["f"] == Metrics(5, 0.0, 30.0, 0, 4)
    assert metrics["g"] == Metrics(None, 1.0, None, 1, 1)
    assert metrics["h"] == Metrics(2, None, None, note=NO_LINES)
    assert function_metrics(file, None)["f"] == Metrics(5, None, None, note=NO_COVERAGE)
    assert function_metrics(file, CoverageData(["r.xml"], {}))["f"].note == NOT_IN_REPORT
    stale = CoverageData(["r.xml"], {}, {"m.py": "report lists line 30, file has 20 lines"})
    assert function_metrics(file, stale)["f"].note.startswith("coverage report does not match this revision")
