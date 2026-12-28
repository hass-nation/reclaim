from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from conftest import exists_deep, make_deep, write
from reclaim.remove import Method, RefusedError, guard, remove


def test_refuses_a_path_outside_the_root(tmp_path: Path):
    inside = tmp_path / "root"
    inside.mkdir()
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    with pytest.raises(RefusedError, match="outside"):
        guard(str(outside), str(inside))


def test_refuses_a_sibling_whose_name_shares_a_prefix(tmp_path: Path):
    """A plain string comparison would accept ``/x/root-backup`` as being
    inside ``/x/root``, and delete the wrong directory."""
    (tmp_path / "root").mkdir()
    decoy = tmp_path / "root-backup"
    decoy.mkdir()
    with pytest.raises(RefusedError, match="outside"):
        guard(str(decoy), str(tmp_path / "root"))


def test_refuses_the_root_itself(tmp_path: Path):
    with pytest.raises(RefusedError, match="being scanned"):
        guard(str(tmp_path), str(tmp_path))


def test_refuses_a_filesystem_root():
    drive = os.path.abspath(os.sep)
    with pytest.raises(RefusedError, match="filesystem root"):
        guard(drive, drive)


def test_refuses_a_directory_holding_a_git_repository(tmp_path: Path):
    """Whatever it is called, a directory with a .git inside is somebody's
    checkout, not build output."""
    candidate = tmp_path / "build"
    (candidate / ".git").mkdir(parents=True)
    with pytest.raises(RefusedError, match="git repository"):
        guard(str(candidate), str(tmp_path))


def test_removes_a_tree_permanently(tmp_path: Path):
    victim = tmp_path / "node_modules"
    write(victim / "a" / "b.txt", 10)
    outcome = remove(str(victim), str(tmp_path), method=Method.PERMANENT)
    assert outcome.removed and outcome.method is Method.PERMANENT
    assert not victim.exists()


def test_read_only_files_do_not_stop_the_delete(tmp_path: Path):
    """npm and pip both leave read-only files behind; on Windows read-only
    means undeletable, which strands a half-deleted tree."""
    victim = tmp_path / "node_modules"
    locked = write(victim / "pkg" / "locked.txt", 10)
    os.chmod(locked, stat.S_IREAD)
    try:
        outcome = remove(str(victim), str(tmp_path), method=Method.PERMANENT)
        assert outcome.removed, outcome.error
        assert not victim.exists()
    finally:
        if locked.exists():
            os.chmod(locked, stat.S_IWRITE)


def test_a_refused_path_returns_an_outcome_rather_than_raising(tmp_path: Path):
    outcome = remove(str(tmp_path / "missing"), str(tmp_path), method=Method.PERMANENT)
    assert not outcome.removed
    assert "not a directory" in outcome.error


def test_recycling_a_long_path_is_refused_not_faked(tmp_path: Path):
    """The shell API takes no extended-path prefix, so a deep tree cannot be
    recycled. Reporting that is the point: the alternative is claiming a tree
    went to the Recycle Bin when it did not."""
    deep = make_deep(tmp_path)
    assert len(str(deep)) > 260

    outcome = remove(str(deep), str(tmp_path), method=Method.RECYCLE)
    assert not outcome.removed
    assert outcome.error
    assert exists_deep(deep), "a refused delete must leave the tree in place"


def test_fallback_deletes_permanently_and_says_so(tmp_path: Path):
    deep = make_deep(tmp_path)

    outcome = remove(str(deep), str(tmp_path), method=Method.RECYCLE, allow_fallback=True)
    assert outcome.removed
    assert outcome.method is Method.PERMANENT
    assert outcome.fell_back, "the caller asked for undo and must be told it did not get it"
    assert not exists_deep(deep)
