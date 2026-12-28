from __future__ import annotations

import pathlib
import sys

# tomllib arrived in 3.11, and this package supports 3.10, so the backport is a
# dev dependency there. Only the tests need it: nothing at runtime reads TOML.
if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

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
