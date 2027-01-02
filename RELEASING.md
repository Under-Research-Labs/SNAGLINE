# Releasing SNAGLINE

This checklist is for maintainers cutting a release. Coordinate with the
maintainer team before tagging or publishing; the workflow publishes to PyPI
as soon as the tag is pushed.

The release workflow lives in
[`.github/workflows/release.yml`](.github/workflows/release.yml), and the
changelog fragment contract is documented in
[`changelog.d/README.md`](changelog.d/README.md).

## 1. Prepare the release commit

1. Confirm the working tree is clean and up to date with `master`.
2. Compile the pending changelog fragments:

   ```bash
   python .github/scripts/compile_changelog_fragments.py
   ```

   This inserts each fragment into the matching subsection of
   `## [Unreleased]`, sorted by issue number, and deletes the consumed
   fragment files. Only `changelog.d/README.md` (and `.gitkeep` if present)
   should remain.
3. Rename `## [Unreleased]` in `CHANGELOG.md` to the release heading, keeping
   an empty `## [Unreleased]` section above it:

   ```markdown
   ## [Unreleased]

   ## [0.3.0] - YYYY-MM-DD
   ```

   The version in the heading must match the tag exactly so
   `.github/scripts/extract_release_notes.py` can extract the release body.
4. Bump the version in both hand-maintained locations, keeping them equal:
   - `pyproject.toml` under `[project]` (`version = "..."`)
   - the `except` fallback literal in `src/snagline/__init__.py`
     (`__version__ = "..."`)

   `tests/test_packaging_invariants.py` fails if they drift.
5. Update README installation/status references only where the version is
   stated.
6. Add a changelog fragment only for release-process work itself if needed;
   fragment compilation must run against the final release state.
7. Commit the changelog, fragment deletions, version bumps, and docs together
   and open a PR against `master`. Do not tag or publish from the PR.

## 2. Run the full quality gates

Run the same gates CI runs, from the repository root with the dev extra
installed:

```bash
ruff check src tests && ruff format --check src tests
mypy src tests
python -m pytest tests/ -q
python .github/scripts/compile_changelog_fragments.py --check
python benchmarks/detection_accuracy.py --fixtures benchmarks/fixtures --format table
bash tests/real_world_test.sh
```

All of them must pass. Also verify the release notes extraction against the
new heading before tagging:

```bash
VERSION=0.3.0 python .github/scripts/extract_release_notes.py
rm -f RELEASE_NOTES.md
```

The command must exit 0 and write only the `## [0.3.0]` section to
`RELEASE_NOTES.md`.

## 3. Tag the release

After the release PR is merged and `master` is green:

```bash
git checkout master
git pull --ff-only
git tag -a v0.3.0 -m "Release v0.3.0"
git push origin v0.3.0
```

The tag must match `pyproject.toml` (`v0.3.0` -> `0.3.0`); the release
workflow fails closed on a mismatch. Pushing the tag starts the build and
publish jobs automatically. Maintainers can also run the **Release** workflow
manually via `workflow_dispatch` with an existing tag.

## 4. Publish to PyPI

Publishing is performed by `.github/workflows/release.yml`:

1. The `build` job builds the sdist and wheel, runs `twine check`, validates
   changelog fragments with `--check`, and extracts `RELEASE_NOTES.md`.
2. The `publish` job uploads to PyPI using trusted publishing (OIDC) when
   configured, falling back to the `PYPI_TOKEN` repository secret.
3. The same job creates the GitHub Release using `RELEASE_NOTES.md` as the
   body.

If the workflow stops before publishing, fix the issue and either re-run the
failed jobs or dispatch the workflow for the tag. Do not delete and recreate a
published tag; bump to a new patch version instead.

## 5. Verify the installed wheel

In a fresh virtual environment outside the checkout, install the published
version from PyPI and verify the version and basic CLI surface:

```bash
python -m venv /tmp/snagline-release-verify
. /tmp/snagline-release-verify/bin/activate
pip install --upgrade pip
pip install "snagline==0.3.0"
python -c "import snagline; assert snagline.__version__ == '0.3.0', snagline.__version__"
snagline --version
pip show snagline
```

Also install the built wheel from `dist/` if you want to verify the artifact
before the PyPI publish completes:

```bash
pip install dist/snagline-0.3.0-py3-none-any.whl
```

Confirm the release page shows the extracted notes and that the PyPI project
page reports the expected version and changelog link.
