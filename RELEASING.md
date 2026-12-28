# Releasing

Publishing is automated, but it cannot start until PyPI is told to trust this
workflow. That part needs an account and can only be done by hand, once.

## One-time setup

PyPI calls this a **pending publisher**: permission granted to a workflow for a
project that does not exist yet, which is what lets the very first release be
automated too.

1. Sign in at <https://pypi.org/manage/account/publishing/>.
2. Add a pending publisher with exactly these values:

   | Field | Value |
   |---|---|
   | PyPI Project Name | `reclaim-space` |
   | Owner | `hass-nation` |
   | Repository name | `reclaim` |
   | Workflow name | `release.yml` |
   | Environment name | `pypi` |

3. Repeat at <https://test.pypi.org/manage/account/publishing/> with the
   environment name `testpypi`, if you want dry runs.
4. In this repository, create the environments under
   **Settings → Environments**: `pypi`, and `testpypi` if you set that up. They
   can be empty — the workflow references them by name, and an environment is
   also where you can require a manual approval before anything is published.

No API token is created, stored, or rotated. GitHub proves the workflow's
identity to PyPI with a short-lived OIDC token at publish time, so there is no
long-lived credential to leak.

## Why the distribution is not called `reclaim`

`reclaim` on PyPI is an event sourcing framework, and `reclaim-disk` is someone
else's disk cleaner. The distribution is therefore `reclaim-space`, while the
installed command stays `reclaim`:

```bash
pip install reclaim-space
reclaim --version
```

## Cutting a release

1. Bump `version` in `pyproject.toml` and `__version__` in
   `src/reclaim/__init__.py`. They must match: `tests/test_version.py` fails
   otherwise.
2. Commit and push.
3. Publish a GitHub release tagged `vX.Y.Z`.

The workflow then checks that the tag matches the packaged version, builds the
wheel and sdist, runs `twine check --strict`, installs the built wheel into a
clean virtualenv and actually runs the command, publishes to PyPI, and attaches
the artifacts to the release.

The tag check exists because a PyPI version number can never be reused. A
release tagged `v0.2.0` that ships `0.1.0` is not fixable after upload, only
yankable.

## Dry run

**Actions → release → Run workflow**, with target `testpypi`. It builds and
publishes to TestPyPI without touching the real index.

To install what it published:

```bash
pip install --index-url https://test.pypi.org/simple/ reclaim-space
```
