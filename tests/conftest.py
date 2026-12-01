from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"

# Fixture repositories carry their own test suites; those run only inside the generated repos.
collect_ignore = ["fixtures"]

# Identity and dates via environment so tests never depend on (or change) user git config.
GIT_ENV = {
    "GIT_AUTHOR_NAME": "review-map tests",
    "GIT_AUTHOR_EMAIL": "tests@example.invalid",
    "GIT_COMMITTER_NAME": "review-map tests",
    "GIT_COMMITTER_EMAIL": "tests@example.invalid",
    "GIT_AUTHOR_DATE": "2026-01-01T00:00:00+00:00",
    "GIT_COMMITTER_DATE": "2026-01-01T00:00:00+00:00",
}


class GitRepo:
    def __init__(self, path: Path):
        self.path = path

    def git(self, *args: str) -> str:
        proc = subprocess.run(["git", "-C", str(self.path), *args], capture_output=True, text=True,
                              env={**os.environ, **GIT_ENV}, check=True)
        return proc.stdout

    def write(self, rel: str, content: str) -> None:
        target = self.path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")

    def remove(self, rel: str) -> None:
        (self.path / rel).unlink()

    def commit(self, message: str) -> str:
        self.git("add", "-A")
        self.git("-c", "commit.gpgsign=false", "commit", "-q", "--no-verify", "-m", message)
        return self.git("rev-parse", "HEAD").strip()


def init_repo(path: Path) -> GitRepo:
    path.mkdir(parents=True, exist_ok=True)
    repo = GitRepo(path)
    repo.git("init", "-q", "-b", "main")
    repo.git("config", "core.autocrlf", "false")
    return repo


@pytest.fixture
def git_repo(tmp_path: Path) -> GitRepo:
    return init_repo(tmp_path / "repo")


def _copy_tree(source: Path, repo: GitRepo) -> None:
    for file in sorted(p for p in source.rglob("*") if p.is_file()):
        repo.write(file.relative_to(source).as_posix(), file.read_text(encoding="utf-8"))


def build_fixture_repo(name: str, dest: Path) -> GitRepo:
    """Commit fixtures/<name>/base on main, then overlay fixtures/<name>/feature and delete the paths listed in
    fixtures/<name>/feature.removed as one commit on the branch 'feature', which stays checked out."""
    source = FIXTURES / name
    repo = init_repo(dest)
    _copy_tree(source / "base", repo)
    repo.commit("base")
    repo.git("checkout", "-q", "-b", "feature")
    _copy_tree(source / "feature", repo)
    removed = source / "feature.removed"
    for rel in removed.read_text(encoding="utf-8").split() if removed.exists() else []:
        repo.remove(rel)
    repo.commit("feature")
    return repo


def measure_coverage(repo: GitRepo, package: str, xml: Path) -> Path:
    """Run the checked-out fixture's own tests under coverage.py; the Cobertura report is written outside the repo."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "COV_CORE_", "COVERAGE_"))}
    env.update(PYTHONDONTWRITEBYTECODE="1", COVERAGE_FILE=str(xml.with_suffix(".coverage")))
    for args in (["run", f"--source={package}", "-m", "pytest", "-q", "-p", "no:cacheprovider"],
                 ["xml", "-o", str(xml)]):
        proc = subprocess.run([sys.executable, "-m", "coverage", *args], cwd=repo.path, env=env,
                              capture_output=True, text=True)
        assert proc.returncode == 0, proc.stdout + proc.stderr
    return xml


@dataclass
class FixtureRepo:
    repo: GitRepo
    config: Path
    coverage: Path
    base_coverage: Path


@pytest.fixture(scope="session")
def py_shop(tmp_path_factory: pytest.TempPathFactory) -> FixtureRepo:
    work = tmp_path_factory.mktemp("py_shop")
    repo = build_fixture_repo("py_shop", work / "repo")
    repo.git("checkout", "-q", "main")
    base_coverage = measure_coverage(repo, "shop", work / "base.xml")
    repo.git("checkout", "-q", "feature")
    coverage = measure_coverage(repo, "shop", work / "head.xml")
    return FixtureRepo(repo, repo.path / "review-map.json", coverage, base_coverage)
