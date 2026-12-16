# Releasing graphify-fast

Maintainer-facing release process. Contributors do not need this; see
[CONTRIBUTING.md](CONTRIBUTING.md) for how to propose changes.

`graphify-fast` publishes to PyPI from a **tag push** via
`.github/workflows/publish-pypi.yml`, authenticated with the `PYPI_TOKEN`
repository secret (Settings → Secrets and variables → Actions). One-time
setup:

```bash
gh secret set PYPI_TOKEN --repo ijit32/graphify-fast --body "<pypi-api-token>"
```

A token (not trusted publishing) because neither this workflow nor
`ijit32/graphify-fast` is registered as a PyPI trusted publisher — upstream's
OIDC workflow for the `graphifyy` package was removed for that reason.

## Steps

1. **Bump the version.** Edit `version` in `pyproject.toml`.
2. **Refresh the lock.** Run `uv lock`; CI installs with `uv sync --frozen`, so a
   stale local-project version fails the build before tests run.
3. **Sync the plugin manifests.**
   ```bash
   python scripts/sync_plugin_manifests.py
   ```
   `.claude-plugin/*`, `.codex-plugin/*` and `hooks/hooks.json` pin the package
   version; `tests/test_plugin_manifests.py` fails if they drift.
4. **Test.** Run the full suite (`uv run pytest -m "not serial"`, then the
   `serial` marker). `CHANGELOG.md` is upstream-owned and is not edited here.
5. **Commit to `perf/fast`, then mirror to `main`.**
   ```bash
   git switch perf/fast && git commit -am "release: vX.Y.Z"
   git push myfork perf/fast
   git switch main && git merge --ff-only perf/fast && git push myfork main
   ```
   `main` is a mirror of `perf/fast`; never commit to `main` alone or the weekly
   upstream job's fast-forward will fail.
6. **Tag and push.** The tag is the release trigger:
   ```bash
   git tag vX.Y.Z
   git push myfork vX.Y.Z
   ```
   The workflow refuses to publish unless the `pyproject.toml` version matches
   the tag, then builds sdist+wheel, runs `twine check`, and uploads.
7. **Watch and verify.**
   ```bash
   gh run watch --repo ijit32/graphify-fast
   uvx --refresh --from graphify-fast==X.Y.Z graphify-fast --version
   ```
   Confirm the files on <https://pypi.org/project/graphify-fast/#files>.

## Failed or duplicate uploads

PyPI rejects re-uploading an existing filename. If the upload partially
succeeded (for example the wheel landed but the sdist did not), do **not** re-tag
the same version: bump to the next patch version and repeat the steps. If the
run failed before any upload (build, metadata check, or a version/tag mismatch),
delete the tag and re-tag the same commit:

```bash
git tag -d vX.Y.Z && git push myfork --delete vX.Y.Z
```

## Version numbering

Keep public versions contiguous. If a number was bumped locally but never
published to PyPI, reuse that number for the next release rather than leaving a
gap.

## Supported versions

Security fixes target only the latest released `0.9.x`. See
[SECURITY.md](SECURITY.md).
