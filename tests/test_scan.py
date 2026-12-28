from __future__ import annotations

import os
from pathlib import Path

import pytest

from conftest import make_deep, write
from reclaim.fsutil import WINDOWS, display, extended, identity
from reclaim.scan import Scanner


def test_totals_match_the_bytes_written(tmp_path: Path):
    write(tmp_path / "a.bin", 1000)
    write(tmp_path / "deep" / "b.bin", 2500)
    write(tmp_path / "deep" / "deeper" / "c.bin", 7)

    result = Scanner().scan(str(tmp_path))
    assert result.total.apparent_bytes == 3507
    assert result.total.files == 3


def test_children_are_measured_separately(tmp_path: Path):
    write(tmp_path / "big" / "x", 5000)
    write(tmp_path / "small" / "y", 10)

    result = Scanner().scan(str(tmp_path))
    sizes = {Path(p).name: s.apparent_bytes for p, s in result.children.items()}
    assert sizes == {"big": 5000, "small": 10}


def test_unreadable_directories_are_reported_not_raised(tmp_path: Path, monkeypatch):
    write(tmp_path / "ok" / "f", 10)
    real = os.scandir

    def fail_on_ok(path):
        if str(path).endswith("ok"):
            raise PermissionError(13, "Access is denied")
        return real(path)

    monkeypatch.setattr(os, "scandir", fail_on_ok)
    result = Scanner().scan(str(tmp_path))
    assert [p.path for p in result.problems] == [str(tmp_path / "ok")]


def test_a_symlink_loop_terminates(tmp_path: Path, can_symlink: bool):
    """The failure this prevents is not a wrong number, it is a walk that
    never ends."""
    if not can_symlink:
        pytest.skip("this process may not create symlinks")
    write(tmp_path / "real" / "f", 100)
    os.symlink(tmp_path, tmp_path / "real" / "loop", target_is_directory=True)

    result = Scanner().scan(str(tmp_path))
    assert result.total.apparent_bytes == 100
    assert any("loop" in p for p in result.links_skipped)


@pytest.mark.skipif(not WINDOWS, reason="junctions are a Windows feature")
def test_a_junction_is_not_followed(tmp_path: Path):
    """``os.path.islink`` returns False for a junction, so a scanner that
    trusts it counts the target twice."""
    import subprocess

    write(tmp_path / "real" / "f", 400)
    (tmp_path / "holder").mkdir()
    link = tmp_path / "holder" / "j"
    completed = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(tmp_path / "real")],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        pytest.skip(f"mklink unavailable: {completed.stderr.strip()}")

    assert not os.path.islink(link), "precondition: a junction does not look like a symlink"
    result = Scanner().scan(str(tmp_path))
    assert result.total.apparent_bytes == 400
    assert any("j" in Path(p).name for p in result.links_skipped)


def test_hard_links_are_counted_once_in_exact_mode(tmp_path: Path):
    target = write(tmp_path / "original.bin", 4096)
    link = tmp_path / "copy.bin"
    try:
        os.link(target, link)
    except (OSError, NotImplementedError, AttributeError):
        pytest.skip("this filesystem does not support hard links")

    loose = Scanner().scan(str(tmp_path))
    exact = Scanner(exact=True).scan(str(tmp_path))

    # Without stat'ing, the two names look like two files of 4096 bytes each.
    assert loose.total.apparent_bytes == 8192
    assert exact.hardlinks_merged == 1
    assert exact.total.apparent_bytes == 4096


def test_exact_mode_reports_size_on_disk(tmp_path: Path):
    write(tmp_path / "f.bin", 10_000)
    exact = Scanner(exact=True).scan(str(tmp_path))
    assert exact.exact
    assert exact.total.disk_bytes > 0


def test_identity_declines_when_links_cannot_be_detected():
    class FakeStat:
        st_nlink = 1
        st_ino = 99
        st_dev = 1

    assert identity(FakeStat()) is None


def test_long_paths_are_reachable(tmp_path: Path):
    """A tree deeper than MAX_PATH is the normal case for node_modules, and a
    scanner that cannot open one silently under-reports."""
    deep = make_deep(tmp_path, payload=321)
    assert len(str(deep)) > 260

    result = Scanner().scan(str(tmp_path))
    assert result.total.apparent_bytes == 321
    assert result.total.deepest > 260
    assert not result.problems


def test_extended_prefix_is_only_added_when_needed():
    short = os.path.abspath("x")
    assert extended(short) == short
    if WINDOWS:
        long_path = "C:\\" + "a" * 300
        assert extended(long_path).startswith("\\\\?\\")
        assert display(extended(long_path)) == long_path


def test_exact_mode_charges_for_cluster_slack(tmp_path: Path):
    """A directory of tiny files costs far more than its contents measure,
    because each one still occupies a whole allocation unit. A tool that
    ignores this under-reports exactly the trees it is meant to find."""
    for i in range(40):
        write(tmp_path / f"tiny{i}.bin", 10)

    loose = Scanner().scan(str(tmp_path))
    exact = Scanner(exact=True).scan(str(tmp_path))

    assert loose.total.apparent_bytes == 400
    assert exact.total.disk_bytes >= 40 * 512
    assert exact.total.disk_bytes > exact.total.apparent_bytes


def test_allocated_size_rounds_up_to_the_allocation_unit(tmp_path: Path):
    from reclaim.fsutil import allocated_size

    target = write(tmp_path / "one-byte.bin", 1)
    st = os.stat(target)
    allocated = allocated_size(str(target), st)
    assert allocated >= 512
    assert allocated % 512 == 0


def test_an_empty_file_occupies_nothing(tmp_path: Path):
    from reclaim.fsutil import allocated_size

    target = write(tmp_path / "empty.bin", 0)
    assert allocated_size(str(target), os.stat(target)) == 0
