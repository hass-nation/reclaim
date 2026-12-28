from __future__ import annotations

import json
from pathlib import Path

import pytest

from reclaim.cli import _parse_size, main
from reclaim.report import human, shorten


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("0", 0),
        ("512", 512),
        ("10k", 10 * 1024),
        ("1KB", 1024),
        ("500mb", 500 * 1024 * 1024),
        ("2G", 2 * 1024**3),
        ("1.5gb", int(1.5 * 1024**3)),
        ("1tb", 1024**4),
    ],
)
def test_size_parsing(text: str, expected: int):
    assert _parse_size(text) == expected


def test_size_parsing_rejects_nonsense():
    with pytest.raises(Exception, match="not a size"):
        _parse_size("plenty")


@pytest.mark.parametrize(
    ("size", "expected"),
    [(0, "0 B"), (999, "999 B"), (1024, "1.0 KB"), (1536, "1.5 KB"), (1024**3, "1.0 GB")],
)
def test_human_sizes(size: int, expected: str):
    assert human(size) == expected


def test_shorten_keeps_both_ends():
    path = "/a/very/long/path/to/somewhere/deep/node_modules"
    short = shorten(path, 24)
    assert len(short) == 24
    assert short.startswith("/a/v") and short.endswith("modules")


def test_find_lists_what_it_found(project: Path, capsys):
    assert main(["find", str(project)]) == 0
    out = capsys.readouterr().out
    assert "reclaimable" in out
    assert "node_modules" in out
    assert "npm install" not in out, "the recovery command belongs in the clean plan"


def test_find_json_is_machine_readable(project: Path, capsys):
    assert main(["find", str(project), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["total_bytes"] == 3500
    [candidate] = payload["candidates"]
    assert candidate["rule"] == "node_modules"
    assert candidate["cost"] == "download"
    assert candidate["recreate"] == "npm install"


def test_min_size_filters_the_listing(project: Path, capsys):
    assert main(["find", str(project), "--min-size", "1gb", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["candidates"] == []
    assert payload["total_bytes"] == 0


def test_clean_without_yes_changes_nothing(project: Path, capsys):
    assert main(["clean", str(project)]) == 0
    out = capsys.readouterr().out
    assert "Nothing was deleted" in out
    assert "npm install" in out, "the plan must say what it costs to undo"
    assert (project / "node_modules").exists()


def test_clean_with_yes_deletes(project: Path, capsys):
    assert main(["clean", str(project), "--yes", "--permanent"]) == 0
    out = capsys.readouterr().out
    assert "Freed" in out
    assert not (project / "node_modules").exists()
    assert (project / "src" / "index.js").exists(), "source must survive"
    assert (project / "package.json").exists()


def test_clean_reports_nothing_to_do(tmp_path: Path, capsys):
    assert main(["clean", str(tmp_path), "--yes", "--permanent"]) == 0
    assert "Nothing reclaimable" in capsys.readouterr().out


def test_scan_shows_the_breakdown(project: Path, capsys):
    assert main(["scan", str(project)]) == 0
    out = capsys.readouterr().out
    assert "node_modules" in out
    assert "files" in out


def test_scan_json(project: Path, capsys):
    assert main(["scan", str(project), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["apparent_bytes"] == 3640
    assert payload["files"] == 5


def test_rules_lists_the_markers(capsys):
    assert main(["rules"]) == 0
    out = capsys.readouterr().out
    assert "node_modules" in out and "package.json" in out
    assert "nothing" in out, "rules needing no marker must say so"


def test_bare_invocation_keeps_its_flags(project: Path, capsys):
    """``reclaim --json <path>`` has no subcommand; the flags must survive the
    re-parse rather than being silently dropped."""
    assert main(["--json", str(project)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["root"].endswith("app")
