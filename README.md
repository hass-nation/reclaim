# reclaim

[![ci](https://github.com/hass-nation/reclaim/actions/workflows/ci.yml/badge.svg)](https://github.com/hass-nation/reclaim/actions/workflows/ci.yml)
![python](https://img.shields.io/badge/python-3.10%2B-blue)
![license](https://img.shields.io/badge/license-MIT-green)

Find and delete the build output and caches eating your disk, without deleting
anything you can't get back.

```
$ reclaim ~/code
48.2 GB reclaimable under C:\Users\me\code

  FREE         1.4 GB   regenerates on its own
  BUILD       12.1 GB   needs a rebuild
  DOWNLOAD    34.7 GB   needs a download

       SIZE     AGE  KIND           PATH
     8.1 GB    241d  node_modules   abandoned-saas\node_modules
     4.9 GB    180d  target         rust-experiment\target
     2.2 GB     12d  node_modules   client\node_modules
     ...
```

No dependencies, Python 3.10+, one command.

## Why not just delete every node_modules

Because `build`, `dist`, `target`, `bin`, `obj` and `vendor` are ordinary
directory names. Somebody keeps photos in a directory called `target`, and a
tool that deletes it by name is a tool that eventually destroys real work.

Every rule here requires a **marker**: a file proving a build system owns the
directory. `target` counts only beside a `Cargo.toml`; `obj` only beside a
`.csproj`; `build` only beside a `CMakeLists.txt`, `pom.xml`, `Makefile`,
`build.gradle` or `meson.build`. Without the marker the directory is left
alone, and `reclaim rules` prints the full table.

Deletion is also guarded. It refuses a filesystem root, the directory being
scanned, anything outside it, and anything containing a `.git`: whatever it is
called, a directory with a checkout inside is not build output.

## What it costs to undo

Every candidate is grouped by what it takes to get back, because that is the
thing you actually want to know before deleting 30 GB:

| Group | Meaning |
|---|---|
| `free` | A cache. Recreated automatically next run; nothing to do. |
| `build` | Needs a rebuild: CPU time, no network. |
| `download` | Needs a dependency install, so it needs the network **and** a lockfile that still resolves. |

`--cost free` restricts the run to pure caches, which is the setting to use when
you might be offline later.

## Usage

```bash
reclaim                       # what could be freed here
reclaim ~/code --min-size 1gb # only the big ones
reclaim ~/code --min-age 90   # only trees untouched for 90 days
reclaim ~/code --cost free    # caches only; nothing that needs downloading
reclaim ~/code --ecosystem rust --ecosystem javascript

reclaim clean ~/code          # print a plan, delete nothing
reclaim clean ~/code --yes    # move it all to the Recycle Bin

reclaim scan ~/code           # where the space went, whatever is using it
reclaim rules                 # every rule and the marker it requires
```

`clean` never deletes without `--yes`. On Windows it moves directories to the
Recycle Bin by default, so a mistake is recoverable; `--permanent` skips the
bin and frees the space immediately.

`--json` on any command gives machine-readable output.

## The parts that are easy to get wrong

These are the reasons the code is longer than a `du | grep` one-liner.

**Junctions.** `os.path.islink()` returns `False` for a Windows directory
junction. A scanner that trusts it walks through the junction and counts the
target's bytes a second time, or, when the junction points at an ancestor,
never finishes. `reclaim` tests the reparse attribute instead, which catches
junctions, volume mount points, app-execution stubs and cloud placeholders in
one check, including reparse tags invented after this was written.

**Paths over 260 characters.** `node_modules` trees routinely go past
`MAX_PATH`, and the plain Windows API cannot open them at all. Every path is
converted to extended form first. This is not theoretical: `pathlib` cannot
even *create* such a tree, so the tests build their fixtures through the same
code path, and `Path.exists()` reports `False` for a long path whether or not
anything is there, which is its own trap.

**Hard links.** Package managers hard-link to a content-addressed store, so the
same bytes appear under many names. `--exact` stats each file and counts each
`(device, inode)` once; without it a pnpm store reports a multiple of the space
it really uses. It is off by default because it costs a syscall per file.

**Size on disk is not file length.** `--exact` reports what the volume actually
spends, which is two corrections to the length: `GetCompressedFileSizeW` for
compressed and sparse files, then rounding up to the volume's allocation unit.
That second step matters most for the trees this tool hunts: a `__pycache__`
full of small `.pyc` files costs several times what its contents measure. On
Linux and macOS `st_blocks` already covers both.

**The Recycle Bin can refuse.** The shell API takes no extended-path prefix, so
a deep tree cannot be recycled at all. `reclaim` reports that rather than
claiming a success that did not happen; `--allow-fallback` deletes those
permanently and says which ones.

**Read-only files.** npm and pip leave them behind, and on Windows read-only
means undeletable, which otherwise strands a half-dismantled tree.

**Unreadable directories** are collected and counted in the footer, never
swallowed. Reporting a smaller number is worse than admitting a gap.

## Accuracy

Totals were checked against an independent measurement of the same trees:

```
                      files        apparent        on disk
reclaim scan          87578      8401396201              -
PowerShell            87578      8401396201              -

reclaim scan --exact   1330        32273566       35508224
PowerShell             1330        32273566       35508224
```

The second pair is the one worth checking: 3.2 MB of that tree is cluster
slack, and a tool that reports only the first number is wrong by that much.

71 tests cover the symlink loop, the junction, the long path, hard-link
deduplication, cluster rounding, every marker rule, and each refusal in the
delete guard. CI runs them on Windows, Linux and macOS.

## Install

```bash
pip install reclaim-space
```

The distribution is `reclaim-space` because `reclaim` and `reclaim-disk` are
both taken on PyPI; the installed command is `reclaim`. From a checkout:

```bash
pip install -e ".[dev]"
```

Releasing is automated through PyPI Trusted Publishing. See
[RELEASING.md](RELEASING.md).

## Limitations

- Rules cover JavaScript, Rust, Python, .NET, JVM, Ruby, Elixir, Zig, Apple and
  CMake/Meson projects. Other ecosystems need a rule added to `rules.py`.
- It does not touch user-level caches (`~/.npm`, `~/.cargo`, pip's wheel cache).
  Those are shared across projects and deserve their own decision.
- `--exact` is roughly 3x slower, since it stats every file rather than reusing
  the directory entry.
- Age comes from the directory's own mtime, which some tools refresh on read.

## License

MIT
