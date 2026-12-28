from __future__ import annotations

import os
import time
from pathlib import Path

from conftest import write
from reclaim.find import find
from reclaim.rules import Cost


def test_finds_node_modules_and_measures_it(project: Path):
    result = find(str(project))
    paths = {Path(c.path).name for c in result.candidates}
    assert paths == {"node_modules"}
    [candidate] = result.candidates
    assert candidate.bytes == 3500
    assert candidate.rule.cost is Cost.DOWNLOAD
    assert candidate.rule.recreate == "npm install"


def test_nested_matches_are_not_reported_twice(project: Path):
    """npm nests node_modules inside node_modules. Reporting each one would
    both bury the useful line and count the same bytes more than once."""
    result = find(str(project))
    assert len(result.candidates) == 1
    assert result.total_bytes == 3500


def test_source_directories_are_left_alone(project: Path):
    result = find(str(project))
    assert all("src" not in c.path for c in result.candidates)


def test_a_directory_without_its_marker_is_not_claimed(tmp_path: Path):
    write(tmp_path / "holiday" / "target" / "photo.jpg", 9000)
    result = find(str(tmp_path))
    assert result.candidates == []


def test_the_same_name_with_a_marker_is_claimed(tmp_path: Path):
    write(tmp_path / "crate" / "Cargo.toml", 50)
    write(tmp_path / "crate" / "target" / "debug" / "app.exe", 9000)
    result = find(str(tmp_path))
    [candidate] = result.candidates
    assert candidate.rule.ecosystem == "rust"
    assert candidate.bytes == 9000


def test_cost_ceiling_excludes_dearer_rules(project: Path):
    write(project / "__pycache__" / "m.pyc", 70)
    free_only = find(str(project), max_cost=Cost.FREE)
    assert {Path(c.path).name for c in free_only.candidates} == {"__pycache__"}
    assert free_only.total_bytes == 70


def test_ecosystem_filter(tmp_path: Path):
    write(tmp_path / "js" / "package.json", 10)
    write(tmp_path / "js" / "node_modules" / "a", 100)
    write(tmp_path / "rs" / "Cargo.toml", 10)
    write(tmp_path / "rs" / "target" / "a", 200)

    result = find(str(tmp_path), ecosystems=frozenset({"rust"}))
    assert [c.rule.ecosystem for c in result.candidates] == ["rust"]


def test_age_filter_keeps_only_stale_trees(project: Path):
    fresh = find(str(project), min_age_days=0.0)
    assert fresh.candidates

    stale = find(str(project), min_age_days=1.0)
    assert stale.candidates == []

    old = time.time() - 60 * 86400
    os.utime(project / "node_modules", (old, old))
    assert find(str(project), min_age_days=30.0).candidates


def test_multiple_projects_are_found_under_one_root(tmp_path: Path):
    for name in ("one", "two", "three"):
        write(tmp_path / name / "package.json", 10)
        write(tmp_path / name / "node_modules" / "dep" / "f", 1000)

    result = find(str(tmp_path))
    assert len(result.candidates) == 3
    assert result.total_bytes == 3000
    assert {Path(c.project).name for c in result.candidates} == {"one", "two", "three"}


def test_ranking_puts_the_biggest_first(tmp_path: Path):
    for name, size in (("small", 100), ("huge", 50_000), ("mid", 5_000)):
        write(tmp_path / name / "package.json", 10)
        write(tmp_path / name / "node_modules" / "f", size)

    ranked = find(str(tmp_path)).ranked()
    assert [Path(c.project).name for c in ranked] == ["huge", "mid", "small"]


def test_an_empty_tree_yields_nothing(tmp_path: Path):
    result = find(str(tmp_path))
    assert result.candidates == []
    assert result.total_bytes == 0
    assert result.directories_visited == 1
