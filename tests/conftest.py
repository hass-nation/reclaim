from __future__ import annotations

import os
from pathlib import Path

import pytest


def write(path: Path, size: int = 0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    return path


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A node project with the usual reclaimable clutter."""
    root = tmp_path / "app"
    write(root / "package.json", 40)
    write(root / "src" / "index.js", 100)
    write(root / "node_modules" / "left-pad" / "index.js", 1000)
    write(root / "node_modules" / ".bin" / "tsc", 2000)
    # A nested copy, exactly as npm produces: it must not be reported on its
    # own, because its bytes are already inside the outer total.
    write(root / "node_modules" / "a" / "node_modules" / "b" / "index.js", 500)
    return root


@pytest.fixture
def can_symlink(tmp_path: Path) -> bool:
    """Whether this process may create symlinks, which Windows restricts."""
    target = tmp_path / "_symlink_probe_target"
    target.mkdir()
    link = tmp_path / "_symlink_probe"
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        return False
    link.unlink()
    return True


def make_deep(root: Path, *, segments: int = 12, payload: int = 10) -> Path:
    """Build a tree past MAX_PATH and return the deepest directory.

    ``pathlib`` cannot do this on Windows: ``Path.mkdir`` goes through the
    plain API and fails with "cannot find the path" partway down. The helper
    therefore uses the same extended-path handling the scanner does, which is
    also what proves the problem is real rather than theoretical.
    """
    from reclaim.fsutil import extended

    path = str(root)
    for _ in range(segments):
        path = os.path.join(path, "segment" * 4)
        os.mkdir(extended(path))
    with open(extended(os.path.join(path, "payload.bin")), "wb") as handle:
        handle.write(b"x" * payload)
    return Path(path)


def exists_deep(path: Path) -> bool:
    """Whether *path* exists, working past MAX_PATH.

    ``Path.exists()`` answers False for a long path on Windows whether or not
    anything is there, which turns "the tool refused to delete this" and "the
    tool deleted this" into the same observation.
    """
    from reclaim.fsutil import extended

    return os.path.exists(extended(str(path)))
