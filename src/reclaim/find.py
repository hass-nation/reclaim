"""Locating reclaimable directories under a root."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field

from .fsutil import display, extended, is_link_dir
from .rules import Cost, Rule, classify
from .scan import DirStats, Scanner, ScanProblem, ScanResult


@dataclass(slots=True)
class Candidate:
    """A directory that a rule claims, with its measured size."""

    path: str
    rule: Rule
    stats: DirStats
    project: str
    """The directory holding the marker, so the report can group by project."""
    modified: float = 0.0
    """Last modification time of the directory itself. A build tree untouched
    for a year is a safer delete than one from this morning."""

    @property
    def bytes(self) -> int:
        return self.stats.disk_bytes or self.stats.apparent_bytes

    @property
    def age_days(self) -> float:
        if not self.modified:
            return 0.0
        return max(0.0, (time.time() - self.modified) / 86400.0)


@dataclass(slots=True)
class FindResult:
    """Everything a search turned up."""

    root: str
    candidates: list[Candidate] = field(default_factory=list)
    problems: list[ScanProblem] = field(default_factory=list)
    links_skipped: list[str] = field(default_factory=list)
    directories_visited: int = 0
    hardlinks_merged: int = 0
    elapsed: float = 0.0

    @property
    def total_bytes(self) -> int:
        return sum(c.bytes for c in self.candidates)

    def by_cost(self, cost: Cost) -> list[Candidate]:
        return [c for c in self.candidates if c.rule.cost is cost]

    def ranked(self) -> list[Candidate]:
        return sorted(self.candidates, key=lambda c: c.bytes, reverse=True)


def find(
    root: str,
    *,
    exact: bool = False,
    one_file_system: bool = False,
    min_age_days: float = 0.0,
    ecosystems: frozenset[str] | None = None,
    max_cost: Cost = Cost.DOWNLOAD,
) -> FindResult:
    """Search *root* for reclaimable directories.

    The walk descends until it finds a match, measures that match whole, and
    does not look inside it for further matches: the nested ``node_modules``
    and ``build`` directories within are already accounted for by the total,
    and listing them separately would count the same bytes repeatedly.
    """
    started = time.monotonic()
    root = os.path.abspath(root)
    scanner = Scanner(exact=exact, one_file_system=one_file_system)
    scanner.prime(root)
    sink = ScanResult(root=display(root), total=DirStats(path=display(root)))
    result = FindResult(root=display(root))

    pending = [root]
    while pending:
        current = pending.pop()
        result.directories_visited += 1
        try:
            with os.scandir(extended(current)) as it:
                entries = list(it)
        except OSError as exc:
            result.problems.append(ScanProblem(display(current), exc.strerror or str(exc)))
            continue

        names = [e.name for e in entries]
        for entry in entries:
            try:
                if not entry.is_dir(follow_symlinks=False):
                    continue
            except OSError as exc:
                result.problems.append(
                    ScanProblem(display(entry.path), exc.strerror or str(exc))
                )
                continue
            if is_link_dir(entry):
                result.links_skipped.append(display(entry.path))
                continue

            rule = classify(entry.name, names)
            if rule is None:
                pending.append(entry.path)
                continue
            if rule.cost.rank > max_cost.rank:
                # Filtered out by the caller's appetite, but still not searched
                # inside: whatever is in there belongs to this rule's tree.
                continue
            if ecosystems is not None and rule.ecosystem not in ecosystems:
                continue

            candidate = _measure(scanner, sink, entry, rule, current)
            if candidate.age_days < min_age_days:
                continue
            result.candidates.append(candidate)

    result.problems.extend(sink.problems)
    result.links_skipped.extend(sink.links_skipped)
    result.hardlinks_merged = sink.hardlinks_merged
    result.elapsed = time.monotonic() - started
    return result


def _measure(
    scanner: Scanner,
    sink: ScanResult,
    entry: os.DirEntry[str],
    rule: Rule,
    parent: str,
) -> Candidate:
    stats = scanner.measure(entry.path, sink)
    try:
        modified = entry.stat(follow_symlinks=False).st_mtime
    except OSError:
        modified = 0.0
    return Candidate(
        path=display(entry.path),
        rule=rule,
        stats=stats,
        project=display(parent),
        modified=modified,
    )
