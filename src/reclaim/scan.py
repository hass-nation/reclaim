"""Directory tree measurement.

The walk is iterative and non-recursive so that a deep tree cannot exhaust the
stack, stops at links so that nothing is counted twice, and never raises on a
directory it cannot read: unreadable paths are collected and reported, because
silently reporting a smaller number is worse than admitting the gap.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import dataclass, field

from .fsutil import allocated_size, display, extended, identity, is_link_dir


@dataclass(slots=True)
class DirStats:
    """What one directory contains, counting everything beneath it."""

    path: str
    files: int = 0
    directories: int = 0
    apparent_bytes: int = 0
    """Total length of the files, which is what ``ls`` and Explorer show."""
    disk_bytes: int = 0
    """Bytes the files occupy, differing from ``apparent_bytes`` wherever the
    filesystem compresses, sparsifies, or pads to a block boundary."""
    deepest: int = 0
    """Longest path found, in characters. Above 260 the tree is already beyond
    what many Windows programs, including some uninstallers, can delete."""

    def __iadd__(self, other: DirStats) -> DirStats:
        self.files += other.files
        self.directories += other.directories
        self.apparent_bytes += other.apparent_bytes
        self.disk_bytes += other.disk_bytes
        self.deepest = max(self.deepest, other.deepest)
        return self


@dataclass(slots=True)
class ScanProblem:
    """A path the scan could not measure, and why."""

    path: str
    reason: str


@dataclass(slots=True)
class ScanResult:
    """Everything one scan learned."""

    root: str
    total: DirStats
    children: dict[str, DirStats] = field(default_factory=dict)
    """Per-immediate-child totals, keyed by absolute path."""
    problems: list[ScanProblem] = field(default_factory=list)
    links_skipped: list[str] = field(default_factory=list)
    hardlinks_merged: int = 0
    """Files whose bytes were already counted under another name. Without this
    a tree of hard links reports a multiple of the space it really uses."""

    @property
    def exact(self) -> bool:
        return self.total.disk_bytes > 0


class Scanner:
    """Measures directory trees.

    ``exact`` trades speed for truth. Off, the scan uses the directory entry
    the OS already returned, which is one syscall per directory and gives
    apparent sizes only. On, every file is stat'd individually, which costs an
    extra syscall per file but yields size on disk and lets hard links be
    counted once.
    """

    def __init__(self, *, exact: bool = False, one_file_system: bool = False) -> None:
        self.exact = exact
        self.one_file_system = one_file_system
        self._seen: set[tuple[int, int]] = set()
        self._root_device: int | None = None

    def prime(self, root: str) -> None:
        """Record which device *root* lives on, so a later walk can tell when
        it has crossed onto another one."""
        self._root_device = None
        if not self.one_file_system:
            return
        try:
            self._root_device = os.stat(extended(root)).st_dev
        except OSError:
            self._root_device = None

    def scan(self, root: str) -> ScanResult:
        root = os.path.abspath(root)
        self._seen.clear()
        self.prime(root)
        result = ScanResult(root=display(root), total=DirStats(path=display(root)))

        # Each immediate child of the root is measured separately so the report
        # can rank them, then folded into the root total.
        for entry in self._entries(root, result):
            if is_link_dir(entry):
                result.links_skipped.append(display(entry.path))
                continue
            if entry.is_dir(follow_symlinks=False):
                stats = self.measure(entry.path, result)
                result.children[display(entry.path)] = stats
                result.total += stats
                result.total.directories += 1
            else:
                self._add_file(entry, result.total, result)

        result.total.deepest = max(result.total.deepest, len(display(root)))
        return result

    def _entries(self, path: str, result: ScanResult) -> Iterator[os.DirEntry[str]]:
        try:
            with os.scandir(extended(path)) as it:
                yield from it
        except OSError as exc:
            result.problems.append(ScanProblem(display(path), exc.strerror or str(exc)))

    def measure(self, root: str, result: ScanResult) -> DirStats:
        stats = DirStats(path=display(root))
        pending = [root]
        while pending:
            current = pending.pop()
            stats.deepest = max(stats.deepest, len(display(current)))
            for entry in self._entries(current, result):
                if is_link_dir(entry):
                    result.links_skipped.append(display(entry.path))
                    continue
                try:
                    is_dir = entry.is_dir(follow_symlinks=False)
                except OSError as exc:
                    result.problems.append(
                        ScanProblem(display(entry.path), exc.strerror or str(exc))
                    )
                    continue
                if is_dir:
                    if self._crosses_device(entry.path):
                        continue
                    stats.directories += 1
                    pending.append(entry.path)
                else:
                    self._add_file(entry, stats, result)
        return stats

    def _crosses_device(self, path: str) -> bool:
        if self._root_device is None:
            return False
        try:
            return os.stat(extended(path)).st_dev != self._root_device
        except OSError:
            return False

    def _add_file(self, entry: os.DirEntry[str], stats: DirStats, result: ScanResult) -> None:
        try:
            # The cached entry is enough for a length, but size on disk and
            # link counts are not in it, so exact mode pays for a real stat.
            if self.exact:
                st = os.stat(extended(entry.path), follow_symlinks=False)
            else:
                st = entry.stat(follow_symlinks=False)
        except OSError as exc:
            result.problems.append(ScanProblem(display(entry.path), exc.strerror or str(exc)))
            return

        if self.exact:
            key = identity(st)
            if key is not None:
                if key in self._seen:
                    result.hardlinks_merged += 1
                    return
                self._seen.add(key)

        stats.files += 1
        stats.apparent_bytes += st.st_size
        stats.deepest = max(stats.deepest, len(display(entry.path)))
        if self.exact:
            stats.disk_bytes += allocated_size(entry.path, st)
