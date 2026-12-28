"""Deleting directories, carefully.

Three things go wrong when a program deletes build output on Windows, and all
three are handled here: read-only files stop ``rmtree`` partway through, paths
deeper than 260 characters cannot be opened by name at all, and the Recycle Bin
silently refuses both of those. The caller always learns which happened.
"""

from __future__ import annotations

import os
import shutil
import stat
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum

from .fsutil import WINDOWS, display, extended


class Method(Enum):
    RECYCLE = "recycle"
    """Move to the Recycle Bin, so a mistake can be undone. Not always
    possible, and never free: the bytes are still on the disk afterwards."""
    PERMANENT = "permanent"
    """Unlink outright. The only option that always works and the only one
    that frees the space immediately."""


@dataclass(slots=True)
class Outcome:
    """What happened to one directory."""

    path: str
    removed: bool
    method: Method | None = None
    error: str = ""
    fell_back: bool = False
    """True when the Recycle Bin refused and the directory was deleted
    permanently instead. Worth surfacing: the user asked for undo and did not
    get it."""


class RefusedError(Exception):
    """Raised for a path the tool will not delete under any flag."""


def guard(path: str, root: str) -> None:
    """Refuse paths that no reclaim should ever touch.

    The checks are deliberately blunt. A tool that deletes directories by the
    gigabyte should fail loudly on anything surprising rather than make a
    judgement call.
    """
    absolute = os.path.abspath(path)
    root_absolute = os.path.abspath(root)

    if os.path.dirname(absolute) == absolute:
        raise RefusedError(f"{display(absolute)} is a filesystem root")
    if os.path.normcase(absolute) == os.path.normcase(root_absolute):
        raise RefusedError(f"{display(absolute)} is the directory being scanned")
    if not os.path.normcase(absolute + os.sep).startswith(
        os.path.normcase(root_absolute + os.sep)
    ):
        raise RefusedError(f"{display(absolute)} is outside {display(root_absolute)}")
    if not os.path.isdir(extended(absolute)):
        raise RefusedError(f"{display(absolute)} is not a directory")

    # A .git directory inside a candidate means the candidate is somebody's
    # checkout, not build output, whatever its name says.
    if os.path.isdir(extended(os.path.join(absolute, ".git"))):
        raise RefusedError(f"{display(absolute)} contains a git repository")


def _clear_readonly(func, path, _exc):  # type: ignore[no-untyped-def]
    """Retry hook for ``rmtree``: drop the read-only bit and try once more.

    npm and pip both leave read-only files behind, and on Windows read-only
    means undeletable, so without this a reclaim stops halfway through a tree
    it has already started dismantling.
    """
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError:
        raise


def _rmtree(path: str) -> None:
    target = extended(path)
    try:
        shutil.rmtree(target, onexc=_clear_readonly)
    except TypeError:
        # onexc landed in 3.12; onerror is the older spelling and takes the
        # same three arguments in the order this handler expects.
        shutil.rmtree(target, onerror=_clear_readonly)


if WINDOWS:
    import ctypes
    from ctypes import wintypes

    class _SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = (
            ("hwnd", wintypes.HWND),
            ("wFunc", wintypes.UINT),
            ("pFrom", wintypes.LPCWSTR),
            ("pTo", wintypes.LPCWSTR),
            ("fFlags", ctypes.c_uint16),
            ("fAnyOperationsAborted", wintypes.BOOL),
            ("hNameMappings", wintypes.LPVOID),
            ("lpszProgressTitle", wintypes.LPCWSTR),
        )

    _FO_DELETE = 0x0003
    _FOF_ALLOWUNDO = 0x0040
    _FOF_NOCONFIRMATION = 0x0010
    _FOF_NOERRORUI = 0x0400
    _FOF_SILENT = 0x0004
    _MAX_PATH = 260

    def _recycle(path: str) -> None:
        absolute = os.path.abspath(path)
        if len(absolute) >= _MAX_PATH:
            # The shell API takes no extended-path prefix, so a deep tree
            # cannot be recycled at all. Saying so lets the caller decide
            # rather than reporting a success that did not happen.
            raise OSError(f"path is {len(absolute)} characters, too long for the Recycle Bin")
        operation = _SHFILEOPSTRUCTW(
            hwnd=None,
            wFunc=_FO_DELETE,
            # pFrom is a list of paths terminated by a double null.
            pFrom=absolute + "\0\0",
            pTo=None,
            fFlags=_FOF_ALLOWUNDO | _FOF_NOCONFIRMATION | _FOF_NOERRORUI | _FOF_SILENT,
            fAnyOperationsAborted=False,
            hNameMappings=None,
            lpszProgressTitle=None,
        )
        code = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(operation))
        if code != 0:
            raise OSError(f"the shell refused the delete (code {code})")
        if operation.fAnyOperationsAborted:
            raise OSError("the delete was aborted")

else:

    def _recycle(path: str) -> None:
        raise OSError("a Recycle Bin is only available on Windows")


def remove(path: str, root: str, *, method: Method, allow_fallback: bool = False) -> Outcome:
    """Delete one directory, reporting what actually happened."""
    try:
        guard(path, root)
    except RefusedError as exc:
        return Outcome(display(path), removed=False, error=str(exc))

    if method is Method.RECYCLE:
        try:
            _recycle(path)
            return Outcome(display(path), removed=True, method=Method.RECYCLE)
        except OSError as exc:
            if not allow_fallback:
                return Outcome(display(path), removed=False, error=str(exc))

    try:
        _rmtree(path)
    except OSError as exc:
        return Outcome(display(path), removed=False, error=exc.strerror or str(exc))
    return Outcome(
        display(path),
        removed=True,
        method=Method.PERMANENT,
        fell_back=method is Method.RECYCLE,
    )


def remove_all(
    paths: Iterable[str], root: str, *, method: Method, allow_fallback: bool = False
) -> list[Outcome]:
    return [remove(p, root, method=method, allow_fallback=allow_fallback) for p in paths]
