"""Command line interface."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence

from . import __version__
from .find import Candidate, FindResult, find
from .remove import Method, remove_all
from .report import human, render_find, render_plan, render_scan
from .rules import RULES, Cost, ecosystems
from .scan import Scanner

_COSTS = {cost.value: cost for cost in Cost}


def _parse_size(text: str) -> int:
    """Read a size like ``500MB`` or ``2g`` into bytes."""
    cleaned = text.strip().lower().replace(" ", "")
    if cleaned.endswith("b") and not cleaned.endswith(("kb", "mb", "gb", "tb")):
        cleaned = cleaned[:-1]
    multiplier = 1
    for suffix, factor in (("tb", 1 << 40), ("gb", 1 << 30), ("mb", 1 << 20), ("kb", 1 << 10)):
        if cleaned.endswith(suffix):
            multiplier = factor
            cleaned = cleaned[: -len(suffix)]
            break
    else:
        for suffix, factor in (("t", 1 << 40), ("g", 1 << 30), ("m", 1 << 20), ("k", 1 << 10)):
            if cleaned.endswith(suffix):
                multiplier = factor
                cleaned = cleaned[:-1]
                break
    try:
        return int(float(cleaned) * multiplier)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not a size: {text}") from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="reclaim",
        description="Find and delete the build output and caches eating your disk.",
    )
    parser.add_argument("--version", action="version", version=f"reclaim {__version__}")
    sub = parser.add_subparsers(dest="command")

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("path", nargs="?", default=".", help="where to look (default: here)")
        p.add_argument(
            "--exact",
            action="store_true",
            help="stat every file for size on disk and to count hard links once; slower",
        )
        p.add_argument(
            "--one-file-system",
            action="store_true",
            help="do not cross into another drive or mount",
        )
        p.add_argument("--json", action="store_true", help="machine-readable output")

    def add_filters(p: argparse.ArgumentParser) -> None:
        p.add_argument(
            "--min-size", type=_parse_size, default=0, metavar="SIZE", help="ignore smaller"
        )
        p.add_argument(
            "--min-age", type=float, default=0.0, metavar="DAYS", help="ignore more recent"
        )
        p.add_argument(
            "--cost",
            choices=sorted(_COSTS, key=lambda c: _COSTS[c].rank),
            default="download",
            help="the most expensive thing to consider; 'free' means caches only",
        )
        p.add_argument(
            "--ecosystem",
            action="append",
            choices=ecosystems(),
            help="restrict to one ecosystem; repeatable",
        )
        p.add_argument("--limit", type=int, default=25, help="rows to show (default: 25)")

    find_p = sub.add_parser("find", help="list what could be reclaimed (default)")
    add_common(find_p)
    add_filters(find_p)

    clean_p = sub.add_parser("clean", help="delete what could be reclaimed")
    add_common(clean_p)
    add_filters(clean_p)
    clean_p.add_argument(
        "--yes", action="store_true", help="actually delete; without it nothing is touched"
    )
    clean_p.add_argument(
        "--permanent",
        action="store_true",
        help="delete outright instead of moving to the Recycle Bin",
    )
    clean_p.add_argument(
        "--allow-fallback",
        action="store_true",
        help="delete permanently when the Recycle Bin refuses, instead of skipping",
    )

    scan_p = sub.add_parser("scan", help="show where the space went, whatever is using it")
    add_common(scan_p)
    scan_p.add_argument("--limit", type=int, default=20, help="rows to show (default: 20)")

    sub.add_parser("rules", help="list the rules and what each one requires")
    return parser


def _search(args: argparse.Namespace) -> FindResult:
    return find(
        args.path,
        exact=args.exact,
        one_file_system=args.one_file_system,
        min_age_days=args.min_age,
        ecosystems=frozenset(args.ecosystem) if args.ecosystem else None,
        max_cost=_COSTS[args.cost],
    )


def _filtered(result: FindResult, min_size: int) -> list[Candidate]:
    return [c for c in result.candidates if c.bytes >= min_size]


def _as_json(result: FindResult, candidates: Sequence[Candidate]) -> str:
    return json.dumps(
        {
            "root": result.root,
            "total_bytes": sum(c.bytes for c in candidates),
            "elapsed_seconds": round(result.elapsed, 3),
            "directories_visited": result.directories_visited,
            "hardlinks_merged": result.hardlinks_merged,
            "candidates": [
                {
                    "path": c.path,
                    "bytes": c.bytes,
                    "files": c.stats.files,
                    "rule": c.rule.name,
                    "cost": c.rule.cost.value,
                    "ecosystem": c.rule.ecosystem,
                    "recreate": c.rule.recreate,
                    "age_days": round(c.age_days, 1),
                    "project": c.project,
                }
                for c in sorted(candidates, key=lambda c: c.bytes, reverse=True)
            ],
            "problems": [{"path": p.path, "reason": p.reason} for p in result.problems],
        },
        indent=2,
    )


def _command_find(args: argparse.Namespace) -> int:
    result = _search(args)
    candidates = _filtered(result, args.min_size)
    if args.json:
        print(_as_json(result, candidates))
        return 0
    trimmed = FindResult(
        root=result.root,
        candidates=candidates,
        problems=result.problems,
        links_skipped=result.links_skipped,
        directories_visited=result.directories_visited,
        hardlinks_merged=result.hardlinks_merged,
        elapsed=result.elapsed,
    )
    print(render_find(trimmed, limit=args.limit, relative_to=os.path.abspath(args.path)))
    return 0


def _command_clean(args: argparse.Namespace) -> int:
    result = _search(args)
    candidates = _filtered(result, args.min_size)
    if not candidates:
        print(f"Nothing reclaimable under {result.root}")
        return 0

    root = os.path.abspath(args.path)
    if not args.yes:
        print(render_plan(candidates, relative_to=root))
        print()
        print("Nothing was deleted. Add --yes to go ahead.")
        return 0

    method = Method.PERMANENT if args.permanent else Method.RECYCLE
    outcomes = remove_all(
        [c.path for c in candidates],
        root,
        method=method,
        allow_fallback=args.allow_fallback,
    )
    sizes = {c.path: c.bytes for c in candidates}
    freed = sum(sizes[o.path] for o in outcomes if o.removed and o.path in sizes)
    failed = [o for o in outcomes if not o.removed]
    fell_back = [o for o in outcomes if o.fell_back]

    if args.json:
        print(
            json.dumps(
                {
                    "freed_bytes": freed,
                    "removed": [o.path for o in outcomes if o.removed],
                    "failed": [{"path": o.path, "error": o.error} for o in failed],
                    "fell_back_to_permanent": [o.path for o in fell_back],
                },
                indent=2,
            )
        )
        return 1 if failed else 0

    where = "permanently" if method is Method.PERMANENT else "to the Recycle Bin"
    print(f"Freed {human(freed)} from {len(outcomes) - len(failed)} directories, {where}.")
    if fell_back:
        print(
            f"{len(fell_back)} could not go to the Recycle Bin and were deleted permanently:"
        )
        for outcome in fell_back[:5]:
            print(f"  {outcome.path}")
    if failed:
        print(f"{len(failed)} could not be deleted:")
        for outcome in failed[:10]:
            print(f"  {outcome.path}: {outcome.error}")
        return 1
    return 0


def _command_scan(args: argparse.Namespace) -> int:
    scanner = Scanner(exact=args.exact, one_file_system=args.one_file_system)
    result = scanner.scan(args.path)
    if args.json:
        print(
            json.dumps(
                {
                    "root": result.root,
                    "files": result.total.files,
                    "directories": result.total.directories,
                    "apparent_bytes": result.total.apparent_bytes,
                    "disk_bytes": result.total.disk_bytes,
                    "deepest_path": result.total.deepest,
                    "children": {
                        path: {
                            "apparent_bytes": s.apparent_bytes,
                            "disk_bytes": s.disk_bytes,
                            "files": s.files,
                        }
                        for path, s in result.children.items()
                    },
                },
                indent=2,
            )
        )
        return 0
    print(render_scan(result, limit=args.limit))
    return 0


def _command_rules(_: argparse.Namespace) -> int:
    print(f"{'DIRECTORY':<18} {'COST':<9} {'ECOSYSTEM':<11} REQUIRES")
    for rule in RULES:
        requires = ", ".join(rule.markers) if rule.markers else "nothing"
        print(f"{rule.name:<18} {rule.cost.value:<9} {rule.ecosystem:<11} {requires}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    handlers = {
        "find": _command_find,
        "clean": _command_clean,
        "scan": _command_scan,
        "rules": _command_rules,
    }

    raw = list(sys.argv[1:] if argv is None else argv)
    # ``reclaim`` and ``reclaim ~/code --json`` both mean find. Inserting the
    # subcommand before parsing, rather than re-parsing afterwards, is what
    # keeps flags given without one from being dropped.
    if not raw or (raw[0] not in handlers and raw[0] not in {"-h", "--help", "--version"}):
        raw.insert(0, "find")

    parser = build_parser()
    args = parser.parse_args(raw)
    try:
        return handlers[args.command](args)
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
    except OSError as exc:
        print(f"reclaim: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
