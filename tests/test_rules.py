from __future__ import annotations

from reclaim.rules import Cost, classify, ecosystems, is_nested


def test_node_modules_needs_a_package_json():
    assert classify("node_modules", ["package.json", "src"]) is not None
    assert classify("node_modules", ["src"]) is None


def test_target_is_only_rust_beside_a_cargo_toml():
    """``target`` is an ordinary word. Someone's archery photos live in a
    directory called target, and deleting those would be unforgivable."""
    rule = classify("target", ["Cargo.toml", "src"])
    assert rule is not None and rule.ecosystem == "rust"
    assert classify("target", ["photos.txt"]) is None


def test_build_needs_a_build_system_beside_it():
    assert classify("build", ["CMakeLists.txt"]) is not None
    assert classify("build", ["pom.xml"]) is not None
    assert classify("build", ["README.md"]) is None


def test_dotnet_markers_match_by_extension():
    """A .NET project file is named after the project, so the marker can only
    be recognised by its extension."""
    assert classify("obj", ["Thing.csproj"]) is not None
    assert classify("bin", ["Thing.fsproj"]) is not None
    assert classify("obj", ["notes.txt"]) is None


def test_pure_caches_need_no_marker():
    for name in ("__pycache__", ".mypy_cache", ".ruff_cache", ".pytest_cache"):
        rule = classify(name, [])
        assert rule is not None, name
        assert rule.cost is Cost.FREE


def test_matching_ignores_case():
    """Windows paths are case-insensitive, so a directory created as
    ``Node_Modules`` is the same directory."""
    assert classify("NODE_MODULES", ["PACKAGE.JSON"]) is not None


def test_egg_info_matches_by_suffix():
    rule = classify("reclaim.egg-info", [])
    assert rule is not None and rule.cost is Cost.BUILD


def test_cost_ranks_order_from_cheapest_to_dearest():
    assert Cost.FREE.rank < Cost.BUILD.rank < Cost.DOWNLOAD.rank


def test_ecosystems_are_reported_for_the_cli():
    names = ecosystems()
    assert "javascript" in names and "rust" in names
    assert "" not in names


def test_nested_paths_are_recognised():
    claimed = ["/a/node_modules"]
    assert is_nested("/a/node_modules/b/build", claimed)
    assert not is_nested("/a/src/build", claimed)
    # A sibling whose name merely starts the same way is not inside it.
    assert not is_nested("/a/node_modules_old", claimed)
