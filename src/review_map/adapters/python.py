"""Python adapter: stdlib ``ast`` for structure and imports, lizard for cyclomatic complexity."""

from __future__ import annotations

import ast
import hashlib
import io
import platform
import posixpath
import tokenize
import warnings
from collections.abc import Sequence
from dataclasses import dataclass, replace

from review_map.adapters.base import (COMPLEXITY, DEPENDENCIES, STRUCTURE, Availability, LanguageAdapter,
                                      SourceTree)
from review_map.model import FileModel, Function, Import

try:
    import lizard
except ImportError:  # complexity is then reported as unavailable
    lizard = None

_FUNCTION_NODES = (ast.FunctionDef, ast.AsyncFunctionDef)


@dataclass(frozen=True)
class _ImportSpec:
    line: int
    text: str
    level: int  # 0 for absolute imports
    module: str  # "" for "from . import x"
    names: tuple[str, ...]  # names of a "from" import; empty for "import a.b"


@dataclass(frozen=True)
class _Parsed:
    functions: tuple[Function, ...]
    imports: tuple[_ImportSpec, ...]
    line_count: int
    error: str | None


class PythonAdapter(LanguageAdapter):
    name = "python"
    file_globs = ("*.py",)

    def __init__(self) -> None:
        self._parsed: dict[str, _Parsed] = {}  # by blob id, so unchanged files are parsed once per run

    def availability(self) -> dict[str, Availability]:
        complexity = (Availability(True, f"lizard {lizard.version} cyclomatic complexity") if lizard
                      else Availability(False, "lizard is not installed"))
        return {
            STRUCTURE: Availability(True, f"python ast (Python {platform.python_version()} grammar)"),
            DEPENDENCIES: Availability(True, "static import statements resolved to repository files"),
            COMPLEXITY: complexity,
        }

    def analyze(self, tree: SourceTree, paths: Sequence[str]) -> dict[str, FileModel]:
        index = _ModuleIndex(paths)
        models = {}
        for path in paths:
            blob = tree.blob_id(path)
            parsed = self._parsed.get(blob)
            if parsed is None:
                parsed = self._parsed[blob] = _parse(path, tree.read(path))
            module, module_name = index.module_of(path)
            models[path] = FileModel(path, self.name, module, module_name, parsed.line_count,
                                     list(parsed.functions), index.resolve(path, parsed.imports), parsed.error)
        return models


def _parse(path: str, data: bytes) -> _Parsed:
    line_count = data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # e.g. invalid escape sequences in analyzed code
            tree = ast.parse(data, filename=path)
        functions = _functions(tree)
        imports = _imports(tree)
    except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
        return _Parsed((), (), line_count, f"cannot parse: {type(exc).__name__}: {exc}")
    complexity = _complexity(path, data)
    if complexity is not None:
        functions = [replace(f, complexity=complexity.get(f.start_line)) for f in functions]
    return _Parsed(tuple(functions), tuple(imports), line_count, None)


def _functions(tree: ast.Module) -> list[Function]:
    found: list[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]] = []
    stack: list[tuple[ast.AST, str]] = [(tree, "")]
    while stack:
        node, prefix = stack.pop()
        for child in ast.iter_child_nodes(node):
            if isinstance(child, _FUNCTION_NODES):
                found.append((prefix + child.name, child))
                stack.append((child, f"{prefix}{child.name}."))
            elif isinstance(child, ast.ClassDef):
                stack.append((child, f"{prefix}{child.name}."))
            else:
                stack.append((child, prefix))

    functions = []
    seen: dict[str, int] = {}
    for name, node in sorted(found, key=lambda item: (item[1].lineno, item[1].col_offset)):
        seen[name] = seen.get(name, 0) + 1
        functions.append(Function(
            qualname=name if seen[name] == 1 else f"{name}#{seen[name]}",
            start_line=node.lineno,
            end_line=node.end_lineno or node.lineno,
            body_start_line=node.body[0].lineno,
            fingerprint=hashlib.blake2b(ast.dump(node).encode("utf-8"), digest_size=8).hexdigest(),
        ))
    return functions


def _imports(tree: ast.Module) -> list[_ImportSpec]:
    specs = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            specs.extend(_ImportSpec(node.lineno, ast.unparse(node), 0, alias.name, ()) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            specs.append(_ImportSpec(node.lineno, ast.unparse(node), node.level or 0, node.module or "",
                                     tuple(alias.name for alias in node.names)))
    return sorted(specs, key=lambda s: (s.line, s.module, s.names))


def _complexity(path: str, data: bytes) -> dict[int, int] | None:
    """Cyclomatic complexity keyed by the line of the ``def`` keyword."""
    if lizard is None:
        return None
    try:
        encoding, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
        result = lizard.analyze_file.analyze_source_code(path, data.decode(encoding))
    except Exception:  # lizard is a heuristic tokenizer; a failure only drops this file's metric
        return None
    return {f.start_line: f.cyclomatic_complexity for f in result.function_list}


class _ModuleIndex:
    """Maps files to packages and resolves import statements to repository files."""

    def __init__(self, paths: Sequence[str]):
        self._files = set(paths)
        self._packages = {posixpath.dirname(p) for p in paths if posixpath.basename(p) == "__init__.py"}
        roots = {self._package_root(posixpath.dirname(p)) for p in paths} - {None}
        self._roots: list[str] = sorted(roots) + [r for r in ("src", "") if r not in roots]  # type: ignore[arg-type]

    def _package_root(self, directory: str) -> str | None:
        """The directory a regular package chain is imported from (None outside such a chain)."""
        if directory not in self._packages:
            return None
        while directory and posixpath.dirname(directory) in self._packages:
            directory = posixpath.dirname(directory)
        return posixpath.dirname(directory)

    def module_of(self, path: str) -> tuple[str, str]:
        directory = posixpath.dirname(path)
        root = self._package_root(directory)
        if root is None:  # namespace package or plain directory of scripts
            root = "src" if directory == "src" or directory.startswith("src/") else ""
        relative = directory[len(root):].lstrip("/") if root else directory
        return directory, relative.replace("/", ".") or directory or "(root)"

    def resolve(self, path: str, specs: Sequence[_ImportSpec]) -> list[Import]:
        imports: list[Import] = []
        seen = set()
        for spec in specs:
            for target in self._targets(path, spec):
                if (spec.line, spec.text, target) not in seen:
                    seen.add((spec.line, spec.text, target))
                    imports.append(Import(spec.line, spec.text, target))
        return imports

    def _targets(self, path: str, spec: _ImportSpec) -> list[str | None]:
        parts = spec.module.split(".") if spec.module else []
        if spec.level:
            directory = posixpath.dirname(path)
            for _ in range(spec.level - 1):
                if not directory:
                    return [None]
                directory = posixpath.dirname(directory)
            roots = [directory]
        else:
            own = self._package_root(posixpath.dirname(path))
            roots = ([own] if own is not None else []) + [r for r in self._roots if r != own]
        relative = spec.level > 0
        if not spec.names:
            return [self._find(roots, parts, relative)]
        # "from a import b": b is a submodule if such a file exists, otherwise a name defined in a.
        return [self._find(roots, parts if name == "*" else [*parts, name], relative) for name in spec.names]

    def _find(self, roots: list[str], parts: list[str], relative: bool) -> str | None:
        """Longest prefix of ``parts`` that names a module, trying roots in priority order."""
        for n in range(len(parts), -1 if relative else 0, -1):
            stem = "/".join(parts[:n])
            for root in roots:
                base = posixpath.join(root, stem) if stem else root
                candidates = (f"{base}.py", posixpath.join(base, "__init__.py")) if stem \
                    else (posixpath.join(base, "__init__.py"),)
                for candidate in candidates:
                    if candidate in self._files:
                        return candidate
        return None
