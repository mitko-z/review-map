"""Read-only git plumbing.

Commits are read through git's object database (``ls-tree`` / ``cat-file``), so the
working tree, the index and HEAD of the analyzed repository are never touched.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path


class GitError(RuntimeError):
    """A git command failed or the repository state does not allow the analysis."""


def _run(repo: Path, args: list[str], stdin: bytes | None = None) -> bytes:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"}
    try:
        proc = subprocess.run(["git", "-C", str(repo), *args], input=stdin,
                              capture_output=True, env=env, check=False)
    except FileNotFoundError as exc:
        raise GitError("git executable not found on PATH") from exc
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip()
        raise GitError(f"`git {args[0]}` failed: {detail or f'exit code {proc.returncode}'}")
    return proc.stdout


def repo_root(path: Path) -> Path:
    return Path(_run(path, ["rev-parse", "--show-toplevel"]).decode("utf-8").strip())


def resolve_commit(repo: Path, ref: str) -> str:
    if not ref or ref.startswith("-"):
        raise GitError(f"invalid ref {ref!r}")
    try:
        out = _run(repo, ["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"])
    except GitError:
        raise GitError(f"cannot resolve {ref!r} to a commit") from None
    return out.decode("ascii").strip()


def merge_base(repo: Path, base: str, head: str) -> str:
    try:
        out = _run(repo, ["merge-base", base, head])
    except GitError:
        raise GitError(f"{base} and {head} have no common ancestor") from None
    return out.decode("ascii").strip()


def list_tree(repo: Path, commit: str) -> dict[str, str]:
    """Map repository-relative path -> blob id for every regular file of a commit."""
    out = _run(repo, ["ls-tree", "-r", "-z", "--full-tree", commit])
    tree: dict[str, str] = {}
    for record in out.split(b"\0"):
        if not record:
            continue
        meta, _, raw_path = record.partition(b"\t")
        mode, kind, obj = meta.split(b" ")
        # Symlinks (120000) and submodules (commit entries) are not source files.
        if kind == b"blob" and mode in (b"100644", b"100755"):
            tree[raw_path.decode("utf-8", "surrogateescape")] = obj.decode("ascii")
    return tree


def read_blobs(repo: Path, blob_ids: Iterable[str]) -> dict[str, bytes]:
    ids = sorted(set(blob_ids))
    if not ids:
        return {}
    out = _run(repo, ["cat-file", "--batch"], stdin="".join(f"{i}\n" for i in ids).encode("ascii"))
    blobs: dict[str, bytes] = {}
    pos = 0
    for _ in ids:
        eol = out.index(b"\n", pos)
        header = out[pos:eol].split()
        if len(header) != 3:
            raise GitError(f"cannot read git object: {out[pos:eol].decode('utf-8', 'replace')}")
        start = eol + 1
        size = int(header[2])
        blobs[header[0].decode("ascii")] = out[start:start + size]
        pos = start + size + 1
    return blobs


def find_renames(repo: Path, old: str, new: str) -> dict[str, str]:
    """Map old path -> new path for files git detects as renamed between two commits."""
    out = _run(repo, ["diff", "--no-ext-diff", "--no-color", "-z", "--name-status",
                      "--find-renames", "--diff-filter=R", old, new])
    fields = out.split(b"\0")
    renames: dict[str, str] = {}
    for i in range(0, len(fields) - 2, 3):
        if fields[i].startswith(b"R"):
            renames[fields[i + 1].decode("utf-8", "surrogateescape")] = \
                fields[i + 2].decode("utf-8", "surrogateescape")
    return renames


class BlobStore:
    """Caches blob contents by id so files unchanged between two commits are read once."""

    def __init__(self, repo: Path):
        self._repo = repo
        self._blobs: dict[str, bytes] = {}

    def fetch(self, blob_ids: Iterable[str]) -> None:
        missing = {b for b in blob_ids if b not in self._blobs}
        self._blobs.update(read_blobs(self._repo, missing))

    def get(self, blob_id: str) -> bytes:
        if blob_id not in self._blobs:
            self.fetch([blob_id])
        return self._blobs[blob_id]


class Snapshot:
    """Read-only view of the files of one commit."""

    def __init__(self, commit: str, tree: dict[str, str], store: BlobStore):
        self.commit = commit
        self.tree = tree
        self._store = store

    @property
    def paths(self) -> list[str]:
        return sorted(self.tree)

    def blob_id(self, path: str) -> str:
        return self.tree[path]

    def read(self, path: str) -> bytes:
        return self._store.get(self.tree[path])

    def prefetch(self, paths: Iterable[str]) -> None:
        self._store.fetch(self.tree[p] for p in paths)


@dataclass(frozen=True)
class Revisions:
    root: Path
    base_ref: str
    head_ref: str
    base_commit: str
    head_commit: str
    merge_base: str
    base: Snapshot  # files at the merge-base, not at the base branch tip
    head: Snapshot
    renames: dict[str, str]  # merge-base path -> head path


def load_revisions(path: Path, base_ref: str, head_ref: str) -> Revisions:
    root = repo_root(path)
    base_commit = resolve_commit(root, base_ref)
    head_commit = resolve_commit(root, head_ref)
    mb = merge_base(root, base_commit, head_commit)
    store = BlobStore(root)
    return Revisions(
        root=root, base_ref=base_ref, head_ref=head_ref,
        base_commit=base_commit, head_commit=head_commit, merge_base=mb,
        base=Snapshot(mb, list_tree(root, mb), store),
        head=Snapshot(head_commit, list_tree(root, head_commit), store),
        renames=find_renames(root, mb, head_commit),
    )
