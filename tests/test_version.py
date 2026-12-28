from __future__ import annotations

import pathlib

import tomllib

import reclaim

_PYPROJECT = pathlib.Path(__file__).resolve().parent.parent / "pyproject.toml"


def _project() -> dict:
    return tomllib.loads(_PYPROJECT.read_text(encoding="utf-8"))["project"]


def test_the_packaged_version_matches_the_module():
    """Two places record the version, and a release that disagrees with itself
    cannot be fixed after upload: PyPI never lets a version be reused."""
    assert _project()["version"] == reclaim.__version__


def test_the_command_is_declared():
    assert _project()["scripts"] == {"reclaim": "reclaim.cli:main"}


def test_there_are_no_runtime_dependencies():
    """The promise on the tin. If this ever gains a dependency it should be a
    deliberate decision, not something noticed after release."""
    assert _project()["dependencies"] == []
