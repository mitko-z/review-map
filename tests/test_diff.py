from review_map.diff import ADDED, MODIFIED, REMOVED, RENAMED, UNCHANGED, diff_models
from review_map.model import CodeModel, FileModel, Function, Import


def fn(name, fingerprint="same", start=1):
    return Function(name, start, start + 1, start + 1, fingerprint, 1)


def fm(path, functions=(), imports=(), module=None):
    module = module if module is not None else path.rpartition("/")[0]
    return FileModel(path, "python", module, module.replace("/", "."), 10, list(functions), list(imports))


def imp(target, line=1):
    return Import(line, f"import {target}", target)


def model(*files):
    return CodeModel("sha", {f.path: f for f in files})


def test_function_statuses():
    base = model(fm("p/a.py", [fn("f", "1"), fn("g", "2"), fn("h", "3")]))
    head = model(fm("p/a.py", [fn("f", "1"), fn("g", "2b"), fn("k", "4")]))
    diff = diff_models(base, head, {}, {"p/a.py": "b1"}, {"p/a.py": "b2"})
    statuses = {d.qualname: d.status for d in diff.files["p/a.py"].functions}
    assert statuses == {"f": UNCHANGED, "g": MODIFIED, "k": ADDED, "h": REMOVED}


def test_file_statuses_with_rename():
    base = model(fm("p/a.py"), fm("p/b.py"), fm("p/old.py", [fn("moved", "m")]), fm("p/gone.py"))
    head = model(fm("p/a.py"), fm("p/b.py"), fm("q/new.py", [fn("moved", "m")]), fm("p/c.py"))
    base_tree = {"p/a.py": "1", "p/b.py": "2", "p/old.py": "3", "p/gone.py": "4"}
    head_tree = {"p/a.py": "1", "p/b.py": "2x", "q/new.py": "3", "p/c.py": "5"}
    diff = diff_models(base, head, {"p/old.py": "q/new.py"}, base_tree, head_tree)

    statuses = {p: d.status for p, d in diff.files.items()}
    assert statuses == {"p/a.py": UNCHANGED, "p/b.py": MODIFIED, "q/new.py": RENAMED,
                        "p/c.py": ADDED, "p/gone.py": REMOVED}
    assert diff.files["q/new.py"].old_path == "p/old.py"
    assert [f.status for f in diff.files["q/new.py"].functions] == [UNCHANGED]
    assert diff.modules["python:q"].status == ADDED
    assert diff.modules["python:p"].status == MODIFIED


def test_rename_to_file_outside_the_model_is_a_removal():
    base = model(fm("p/old.py"))
    head = model()
    diff = diff_models(base, head, {"p/old.py": "p/notes.txt"}, {"p/old.py": "1"}, {"p/notes.txt": "1"})
    assert diff.files["p/old.py"].status == REMOVED
    assert diff.modules["python:p"].status == REMOVED


def test_edges_follow_renames_and_report_changes():
    base = model(fm("p/a.py", imports=[imp("p/old.py"), imp("p/b.py")]), fm("p/old.py"), fm("p/b.py"))
    head = model(fm("p/a.py", imports=[imp("p/new.py"), imp("p/c.py")]), fm("p/new.py"), fm("p/b.py"),
                 fm("p/c.py"))
    diff = diff_models(base, head, {"p/old.py": "p/new.py"}, {}, {})
    edges = {(e.source, e.target): e.status for e in diff.edges}
    assert edges == {("p/a.py", "p/new.py"): UNCHANGED, ("p/a.py", "p/b.py"): REMOVED,
                     ("p/a.py", "p/c.py"): ADDED}


def test_unresolved_and_self_imports_are_not_edges():
    head = model(fm("p/a.py", imports=[Import(1, "import os", None), imp("p/a.py"), imp("p/missing.py")]))
    assert head.file_edges() == {}


def test_unchanged_module_keeps_unchanged_status():
    files = [fm("x/a.py", [fn("f")]), fm("y/b.py")]
    tree = {"x/a.py": "1", "y/b.py": "2"}
    diff = diff_models(model(*files), model(fm("x/a.py", [fn("f")]), fm("y/b.py", [fn("new")])), {},
                       tree, {"x/a.py": "1", "y/b.py": "3"})
    assert diff.modules["python:x"].status == UNCHANGED
    assert diff.modules["python:y"].status == MODIFIED
    assert diff.modules["python:y"].files == ["y/b.py"]
