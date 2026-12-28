"""Filesystem primitives that behave the same on every platform.

Everything here exists because the obvious call is wrong somewhere:
``os.path.islink`` misses Windows junctions, ``MAX_PATH`` truncates deep
``node_modules`` trees, and a file's size on disk is not its length.
"""

from __future__ import annotations

import os
import sys

WINDOWS = sys.platform == "win32"

FILE_ATTRIBUTE_REPARSE_POINT = 0x400

# Windows refuses most path operations past 260 characters unless the path is
# given in extended form. Node and Rust trees routinely go deeper than that, so
# every path handed to the OS goes through ``extended`` first.
_MAX_PATH_MARGIN = 240
_EXTENDED_PREFIX = "\\\\?\\"


def extended(path: str) -> str:
    """Return *path* in a form the OS will accept at any depth.

    On Windows a long path needs the ``\\\\?\\`` prefix, which also disables
    normalisation, so the path must already be absolute and backslashed.
    Short paths are left alone: the prefix changes how trailing dots and
    spaces are interpreted, and that difference is not wanted everywhere.
    """
    if not WINDOWS or len(path) < _MAX_PATH_MARGIN or path.startswith(_EXTENDED_PREFIX):
        return path
    absolute = os.path.abspath(path)
    if absolute.startswith("\\\\"):
        # UNC share: \\server\share -> \\?\UNC\server\share
        return _EXTENDED_PREFIX + "UNC" + absolute[1:]
    return _EXTENDED_PREFIX + absolute


def display(path: str) -> str:
    """Strip any extended-path prefix so a path can be shown to a human."""
    if path.startswith(_EXTENDED_PREFIX + "UNC\\"):
        return "\\" + path[len(_EXTENDED_PREFIX) + 3 :]
    if path.startswith(_EXTENDED_PREFIX):
        return path[len(_EXTENDED_PREFIX) :]
    return path


def is_reparse_point(st: os.stat_result) -> bool:
    """True if *st* describes a link rather than storage of its own.

    Covers Windows junctions, volume mount points, app-execution stubs and
    cloud placeholders in one test, because all of them set the reparse
    attribute. Checking the attribute rather than a table of reparse tags
    means a tag introduced after this was written still gets caught.
    """
    attributes = getattr(st, "st_file_attributes", 0)
    return bool(attributes & FILE_ATTRIBUTE_REPARSE_POINT)


def is_link_dir(entry: os.DirEntry[str]) -> bool:
    """True if *entry* is a directory that merely points elsewhere.

    Descending into one of these either counts the target's bytes a second
    time or, when the link points at an ancestor, never terminates.
    """
    try:
        if entry.is_symlink():
            return True
        if not entry.is_dir(follow_symlinks=False):
            return False
        if not WINDOWS:
            return False
        return is_reparse_point(entry.stat(follow_symlinks=False))
    except OSError:
        # A path that cannot be stat'd cannot be walked either; treating it as
        # a link stops the walk at exactly the right place.
        return True


if WINDOWS:
    import ctypes
    from ctypes import wintypes

    # ``use_last_error`` is required: without it ctypes does not capture the
    # thread's error code, and GetCompressedFileSizeW signals failure only by
    # returning INVALID_FILE_SIZE *and* setting an error, which is otherwise
    # indistinguishable from a genuine 4 GiB-minus-one size.
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _GetCompressedFileSize = _kernel32.GetCompressedFileSizeW
    _GetCompressedFileSize.argtypes = [wintypes.LPCWSTR, wintypes.LPDWORD]
    _GetCompressedFileSize.restype = wintypes.DWORD
    _INVALID_FILE_SIZE = 0xFFFFFFFF

    _GetDiskFreeSpace = _kernel32.GetDiskFreeSpaceW
    _GetDiskFreeSpace.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPDWORD,
        wintypes.LPDWORD,
        wintypes.LPDWORD,
        wintypes.LPDWORD,
    ]
    _GetDiskFreeSpace.restype = wintypes.BOOL

    _CLUSTERS: dict[str, int] = {}
    _DEFAULT_CLUSTER = 4096

    def _cluster_size(path: str) -> int:
        """Allocation unit of the volume holding *path*, cached per volume."""
        drive = os.path.splitdrive(os.path.abspath(path))[0]
        volume = (drive + "\\") if drive else ""
        if volume in _CLUSTERS:
            return _CLUSTERS[volume]
        sectors = wintypes.DWORD(0)
        sector_bytes = wintypes.DWORD(0)
        free = wintypes.DWORD(0)
        total = wintypes.DWORD(0)
        size = _DEFAULT_CLUSTER
        if _GetDiskFreeSpace(
            volume or None,
            ctypes.byref(sectors),
            ctypes.byref(sector_bytes),
            ctypes.byref(free),
            ctypes.byref(total),
        ):
            computed = sectors.value * sector_bytes.value
            if computed > 0:
                size = computed
        _CLUSTERS[volume] = size
        return size

    def allocated_size(path: str, st: os.stat_result) -> int:
        """Bytes *path* actually occupies on its volume.

        Two corrections to the file's length, in this order. First
        ``GetCompressedFileSizeW``, which is smaller than the length for a
        compressed or sparse file and equal to it otherwise -- it does *not*
        account for cluster slack, despite how its name reads. Then rounding up
        to the volume's allocation unit, which is where a directory of tiny
        files costs several times what its contents measure: a hundred 10-byte
        files occupy 400 KB on a 4 KB-cluster volume, not 1 KB.
        """
        high = wintypes.DWORD(0)
        ctypes.set_last_error(0)
        low = _GetCompressedFileSize(extended(path), ctypes.byref(high))
        if low == _INVALID_FILE_SIZE and ctypes.get_last_error() != 0:
            stored = st.st_size
        else:
            stored = (high.value << 32) + low
        if stored == 0:
            return 0
        cluster = _cluster_size(path)
        return ((stored + cluster - 1) // cluster) * cluster

else:

    def allocated_size(path: str, st: os.stat_result) -> int:
        """Bytes *path* actually occupies, from the block count."""
        blocks = getattr(st, "st_blocks", None)
        if blocks is None:
            return st.st_size
        return blocks * 512


def identity(st: os.stat_result) -> tuple[int, int] | None:
    """A key identifying the storage behind *st*, for spotting hard links.

    Returns ``None`` when the filesystem does not report usable inode numbers,
    which is how the caller knows it cannot deduplicate rather than silently
    treating every file as distinct.
    """
    if st.st_nlink <= 1:
        return None
    if st.st_ino == 0:
        return None
    return (st.st_dev, st.st_ino)
