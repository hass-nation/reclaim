"""Turning results into something readable."""

from __future__ import annotations

import contextlib
import os
import shutil
from collections import defaultdict

from .find import Candidate, FindResult
from .rules import Cost
from .scan import ScanResult

_UNITS = ("B", "KB", "MB", "GB", "TB", "PB")


def human(size: float) -> str:
    """Format a byte count the way a person reads one."""
    if size < 1000:
        return f"{int(size)} B"
    value = float(size)
    for unit in _UNITS[1:]:
        value /= 1024.0
        if value < 1000 or unit == _UNITS[-1]:
            precision = 0 if value >= 100 else 1
            return f"{value:.{precision}f} {unit}"
    return f"{value:.1f} PB"


def _width() -> int:
    return max(60, min(shutil.get_terminal_size((100, 24)).columns, 160))


def shorten(path: str, limit: int) -> str:
    """Trim the middle of a path, keeping the ends that identify it."""
    if len(path) <= limit:
        return path
    if limit <= 5:
        return path[:limit]
    keep = limit - 3
    head = keep // 3
    return path[:head] + "..." + path[-(keep - head) :]


_COST_NOTE = {
    Cost.FREE: "regenerates on its own",
    Cost.BUILD: "needs a rebuild",
    Cost.DOWNLOAD: "needs a download",
}


def render_find(result: FindResult, *, limit: int = 25, relative_to: str = "") -> str:
    """The main report: what is reclaimable, grouped by how costly it is."""
    lines: list[str] = []
    width = _width()

    if not result.candidates:
        lines.append(f"Nothing reclaimable under {result.root}")
        lines.append(_footer(result))
        return "\n".join(lines)

    by_cost: dict[Cost, list[Candidate]] = defaultdict(list)
    for candidate in result.candidates:
        by_cost[candidate.rule.cost].append(candidate)

    lines.append(f"{human(result.total_bytes)} reclaimable under {result.root}")
    lines.append("")

    for cost in (Cost.FREE, Cost.BUILD, Cost.DOWNLOAD):
        group = by_cost.get(cost)
        if not group:
            continue
        subtotal = sum(c.bytes for c in group)
        lines.append(f"  {cost.value.upper():<9} {human(subtotal):>9}   {_COST_NOTE[cost]}")
    lines.append("")

    ranked = result.ranked()
    shown = ranked[:limit]
    path_width = max(30, width - 34)

    lines.append(f"  {'SIZE':>9}  {'AGE':>6}  {'KIND':<14} PATH")
    for candidate in shown:
        path = candidate.path
        if relative_to:
            # relpath raises across drives on Windows; the absolute path is a
            # fine answer there.
            with contextlib.suppress(ValueError):
                path = os.path.relpath(path, relative_to)
        age = f"{candidate.age_days:.0f}d" if candidate.modified else "-"
        lines.append(
            f"  {human(candidate.bytes):>9}  {age:>6}  "
            f"{candidate.rule.name[:14]:<14} {shorten(path, path_width)}"
        )

    if len(ranked) > len(shown):
        rest = sum(c.bytes for c in ranked[len(shown) :])
        lines.append(
            f"  {human(rest):>9}  {'':>6}  {'':<14} "
            f"... and {len(ranked) - len(shown)} more"
        )

    lines.append("")
    lines.append(_footer(result))
    return "\n".join(lines)


def _footer(result: FindResult) -> str:
    parts = [
        f"{result.directories_visited} directories in {result.elapsed:.1f}s",
    ]
    if result.hardlinks_merged:
        parts.append(f"{result.hardlinks_merged} hard links counted once")
    if result.links_skipped:
        parts.append(f"{len(result.links_skipped)} links not followed")
    if result.problems:
        parts.append(f"{len(result.problems)} unreadable")
    return "  ".join(parts)


def render_scan(result: ScanResult, *, limit: int = 20) -> str:
    """A plain size breakdown, for when the question is just where it all went."""
    lines: list[str] = []
    measure = "on disk" if result.exact else "apparent"
    total = result.total.disk_bytes or result.total.apparent_bytes
    lines.append(f"{human(total)} {measure} in {result.root}")
    lines.append(f"  {result.total.files} files, {result.total.directories} directories")
    if result.total.deepest > 260:
        lines.append(
            f"  deepest path is {result.total.deepest} characters, "
            "past the limit many Windows programs still have"
        )
    lines.append("")

    ranked = sorted(
        result.children.items(),
        key=lambda item: item[1].disk_bytes or item[1].apparent_bytes,
        reverse=True,
    )
    path_width = max(30, _width() - 24)
    for path, stats in ranked[:limit]:
        size = stats.disk_bytes or stats.apparent_bytes
        if size == 0:
            continue
        share = (size / total * 100) if total else 0.0
        lines.append(
            f"  {human(size):>9}  {share:4.0f}%  {shorten(os.path.basename(path), path_width)}"
        )

    if result.problems:
        lines.append("")
        lines.append(f"  {len(result.problems)} paths could not be read")
    return "\n".join(lines)


def render_plan(candidates: list[Candidate], *, relative_to: str = "") -> str:
    """What a clean would do, written so it can be checked before it runs."""
    lines = [f"Would free {human(sum(c.bytes for c in candidates))} by deleting:"]
    width = max(30, _width() - 34)
    for candidate in sorted(candidates, key=lambda c: c.bytes, reverse=True):
        path = candidate.path
        if relative_to:
            # relpath raises across drives on Windows; the absolute path is a
            # fine answer there.
            with contextlib.suppress(ValueError):
                path = os.path.relpath(path, relative_to)
        lines.append(
            f"  {human(candidate.bytes):>9}  {shorten(path, width)}"
            f"\n              recover with: {candidate.rule.recreate}"
        )
    return "\n".join(lines)
