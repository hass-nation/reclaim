"""reclaim: find and delete the build output and caches eating your disk."""

from __future__ import annotations

__version__ = "0.1.0"

from .find import Candidate, FindResult, find
from .remove import Method, Outcome, RefusedError, guard, remove, remove_all
from .report import human, render_find, render_plan, render_scan
from .rules import RULES, Cost, Rule, classify, ecosystems
from .scan import DirStats, Scanner, ScanProblem, ScanResult

__all__ = [
    "RULES",
    "Candidate",
    "Cost",
    "DirStats",
    "FindResult",
    "Method",
    "Outcome",
    "RefusedError",
    "Rule",
    "ScanProblem",
    "ScanResult",
    "Scanner",
    "__version__",
    "classify",
    "ecosystems",
    "find",
    "guard",
    "human",
    "remove",
    "remove_all",
    "render_find",
    "render_plan",
    "render_scan",
]
