import hashlib
import textwrap

from review_map.adapters.base import COMPLEXITY, load_adapters
from review_map.adapters.python import PythonAdapter
from review_map.analysis import build_model
from review_map.gitio import load_revisions


class FakeTree:
    def __init__(self, files):
        self.files = {path: textwrap.dedent(text).encode("utf-8") for path, text in files.items()}

    def blob_id(self, path):
        return hashlib.sha1(self.files[path]).hexdigest()

    def read(self, path):
        return self.files[path]


def analyze(files):
    return PythonAdapter().analyze(FakeTree(files), sorted(files))


def targets(model):
    return sorted({(i.text, i.target) for i in model.imports})


def test_qualified_names_cover_methods_nested_and_duplicates():
    model = analyze({"m.py": """\
        def top():
            def inner():
                pass
            return inner

        class C:
            @property
            def x(self):
                return 1

            @x.setter
            def x(self, value):
                pass

            class Nested:
                async def run(self):
                    pass
        """})["m.py"]
    assert [f.qualname for f in model.functions] == ["top", "top.inner", "C.x", "C.x#2", "C.Nested.run"]


def test_lines_exclude_decorators_and_signature_from_body():
    fn = analyze({"m.py": """\
        import functools

        @functools.lru_cache
        def f(
            a,
            b,
        ):
            return a + b
        """})["m.py"].functions[0]
    assert (fn.start_line, fn.body_start_line, fn.end_line) == (4, 8, 8)


def test_complexity_from_lizard_excludes_nested_functions():
    funcs = {f.qualname: f for f in analyze({"m.py": """\
        def outer(x):
            def inner(y):
                if y:
                    return 1
                return 0
            if x and x > 1:
                return inner(x)
            for i in range(3):
                pass
            return 2
        """})["m.py"].functions}
    assert funcs["outer.inner"].complexity == 2
    assert funcs["outer"].complexity == 4


def test_fingerprint_ignores_formatting_and_comments_but_not_code():
    base = analyze({"m.py": "def f(a):\n    return a+1\n"})["m.py"].functions[0]
    reformatted = analyze({"m.py": "# note\ndef f(a):\n\n    # why\n    return (a + 1)\n"})["m.py"].functions[0]
    changed = analyze({"m.py": "def f(a):\n    return a + 2\n"})["m.py"].functions[0]
    assert base.fingerprint == reformatted.fingerprint
    assert base.fingerprint != changed.fingerprint


def test_absolute_relative_and_submodule_imports_resolve_to_files():
    models = analyze({
        "shop/__init__.py": "",
        "shop/api/__init__.py": "",
        "shop/api/routes.py": """\
            import os
            import shop.db.repo
            from shop.db import repo, CONSTANT
            from . import schemas
            from .schemas import Order
            from ..services.orders import place
            from ..db import *
            """,
        "shop/api/schemas.py": "",
        "shop/db/__init__.py": "CONSTANT = 1\n",
        "shop/db/repo.py": "",
        "shop/services/__init__.py": "",
        "shop/services/orders.py": "",
    })
    assert targets(models["shop/api/routes.py"]) == [
        ("from . import schemas", "shop/api/schemas.py"),
        ("from ..db import *", "shop/db/__init__.py"),
        ("from ..services.orders import place", "shop/services/orders.py"),
        ("from .schemas import Order", "shop/api/schemas.py"),
        ("from shop.db import repo, CONSTANT", "shop/db/__init__.py"),
        ("from shop.db import repo, CONSTANT", "shop/db/repo.py"),
        ("import os", None),
        ("import shop.db.repo", "shop/db/repo.py"),
    ]


def test_src_layout_namespace_packages_and_module_names():
    models = analyze({
        "src/shop/__init__.py": "",
        "src/shop/core.py": "",
        "src/plugins/extra.py": "import shop.core\n",
        "tests/test_core.py": "from shop import core\nfrom plugins import extra\n",
        "setup.py": "",
    })
    assert targets(models["tests/test_core.py"]) == [
        ("from plugins import extra", "src/plugins/extra.py"),
        ("from shop import core", "src/shop/core.py"),
    ]
    assert targets(models["src/plugins/extra.py"]) == [("import shop.core", "src/shop/core.py")]
    names = {path: (m.module, m.module_name) for path, m in models.items()}
    assert names["src/shop/core.py"] == ("src/shop", "shop")
    assert names["src/plugins/extra.py"] == ("src/plugins", "plugins")
    assert names["tests/test_core.py"] == ("tests", "tests")
    assert names["setup.py"] == ("", "(root)")


def test_syntax_errors_are_reported_not_raised():
    model = analyze({"bad.py": "def broken(:\n    pass\n"})["bad.py"]
    assert model.error and "SyntaxError" in model.error
    assert model.functions == [] and model.line_count == 2


def test_adapter_is_discovered_through_entry_point():
    adapters, failures = load_adapters()
    assert failures == []
    python = next(a for a in adapters if a.name == "python")
    assert python.claims("a/b.py") and not python.claims("a/b.pyc")
    assert python.availability()[COMPLEXITY].available


def test_build_model_from_git_revisions(git_repo):
    git_repo.write("pkg/__init__.py", "")
    git_repo.write("pkg/a.py", "from pkg import b\n\ndef f(x):\n    return b.g(x)\n")
    git_repo.write("pkg/b.py", "def g(x):\n    return x\n")
    git_repo.write("README.md", "docs")
    git_repo.commit("init")
    revs = load_revisions(git_repo.path, "main", "HEAD")
    model = build_model(revs.head, [PythonAdapter()], exclude=["pkg/__init__.py"])
    assert sorted(model.files) == ["pkg/a.py", "pkg/b.py"]
    assert model.file_edges().keys() == {("pkg/a.py", "pkg/b.py")}
