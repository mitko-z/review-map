import pytest

from review_map.gitio import (BlobStore, GitError, Snapshot, find_renames, list_tree, load_revisions,
                              merge_base, read_blobs, resolve_commit)


def test_merge_base_is_fork_point_not_base_tip(git_repo):
    git_repo.write("a.py", "x = 1\n")
    fork = git_repo.commit("fork point")
    git_repo.git("switch", "-q", "-c", "feature")
    git_repo.write("b.py", "y = 2\n")
    git_repo.commit("feature work")
    git_repo.git("switch", "-q", "main")
    git_repo.write("c.py", "z = 3\n")
    main_tip = git_repo.commit("main moved on")

    revs = load_revisions(git_repo.path, "main", "feature")

    assert revs.merge_base == fork
    assert revs.base_commit == main_tip
    assert set(revs.base.tree) == {"a.py"}
    assert set(revs.head.tree) == {"a.py", "b.py"}


def test_tree_listing_and_blob_reading_handle_unusual_paths(git_repo):
    git_repo.write("dir with space/ünïcode.py", "print('hi')\n")
    git_repo.write("pkg/__init__.py", "")
    commit = git_repo.commit("init")

    tree = list_tree(git_repo.path, commit)
    blobs = read_blobs(git_repo.path, tree.values())

    assert set(tree) == {"dir with space/ünïcode.py", "pkg/__init__.py"}
    assert blobs[tree["dir with space/ünïcode.py"]] == b"print('hi')\n"
    assert blobs[tree["pkg/__init__.py"]] == b""


def test_snapshot_reads_through_shared_blob_store(git_repo):
    git_repo.write("m.py", "VALUE = 1\n")
    commit = git_repo.commit("init")
    snap = Snapshot(commit, list_tree(git_repo.path, commit), BlobStore(git_repo.path))
    assert snap.paths == ["m.py"]
    assert snap.read("m.py") == b"VALUE = 1\n"


def test_find_renames_maps_old_to_new_path(git_repo):
    body = "".join(f"def f{i}():\n    return {i}\n\n" for i in range(20))
    git_repo.write("old/name.py", body)
    old = git_repo.commit("init")
    git_repo.remove("old/name.py")
    git_repo.write("new/name.py", body + "def extra():\n    return 0\n")
    new = git_repo.commit("move")
    assert find_renames(git_repo.path, old, new) == {"old/name.py": "new/name.py"}


def test_reading_commits_never_touches_working_tree(git_repo):
    git_repo.write("a.py", "x = 1\n")
    git_repo.commit("init")
    git_repo.git("switch", "-q", "-c", "feature")
    git_repo.write("a.py", "x = 2\n")
    git_repo.commit("change")
    git_repo.write("a.py", "uncommitted edit\n")
    git_repo.write("untracked.py", "u = 1\n")
    status_before = git_repo.git("status", "--porcelain=v1")
    head_before = git_repo.git("rev-parse", "HEAD")
    index_mtime = (git_repo.path / ".git" / "index").stat().st_mtime_ns

    revs = load_revisions(git_repo.path, "main", "feature")
    assert revs.head.read("a.py") == b"x = 2\n"
    assert revs.base.read("a.py") == b"x = 1\n"

    assert (git_repo.path / ".git" / "index").stat().st_mtime_ns == index_mtime
    assert git_repo.git("status", "--porcelain=v1") == status_before
    assert git_repo.git("rev-parse", "HEAD") == head_before
    assert (git_repo.path / "a.py").read_text(encoding="utf-8") == "uncommitted edit\n"


@pytest.mark.parametrize("ref", ["--output=evil", "-n", ""])
def test_option_like_refs_are_rejected(git_repo, ref):
    git_repo.write("a.py", "")
    git_repo.commit("init")
    with pytest.raises(GitError):
        resolve_commit(git_repo.path, ref)


def test_unknown_ref_and_unrelated_histories_give_clear_errors(git_repo):
    git_repo.write("a.py", "")
    git_repo.commit("init")
    with pytest.raises(GitError, match="cannot resolve 'nope'"):
        resolve_commit(git_repo.path, "nope")
    git_repo.git("switch", "-q", "--orphan", "other")
    git_repo.write("b.py", "")
    git_repo.commit("unrelated")
    with pytest.raises(GitError, match="no common ancestor"):
        merge_base(git_repo.path, "main", "other")
